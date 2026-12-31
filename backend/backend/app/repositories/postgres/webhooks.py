"""Repositories of the webhook feature (Postgres only, new in 4.2): a form's
webhooks, the workspace's destinations, the action log and the audit trail.
Queries use the spine columns of :mod:`backend.db.models`. A log row never holds
answer data."""

import datetime as dt
from typing import Callable, Dict, Iterable, List, Optional, Sequence

from sqlalchemy import cast, exists, false, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from backend.app.schemas.webhook import (
    ActionLogDocument,
    ActionType,
    FormWebhookDocument,
    LogStatus,
    WebhookAuditDocument,
    WebhookDestinationDocument,
)
from backend.db.models import (
    ActionLogRow,
    FormWebhookRow,
    WebhookAuditRow,
    WebhookDestinationRow,
    WorkspaceFormRow,
)
from common.records import is_record_id
from common.records.codec import decode, row_values
from common.records.repository import RecordRepository


def _id(value) -> str:
    return str(value)


class DestinationNameTaken(Exception):
    """The workspace already has a destination with this name."""


class TooManyDestinations(Exception):
    """The workspace has as many destinations as it may."""


class DestinationMissing(LookupError):
    """The workspace has no such destination (any more)."""


class _SecretsRepository(RecordRepository):
    """A table whose documents hold a signing secret and the ones it replaced
    (``previous_secrets``). A change is made to the stored document under its
    row lock, never to a copy read earlier: an edit cannot bring back a secret
    that was replaced or stopped meanwhile, nor a row that was deleted."""

    async def drop_expired_secrets(self, now: dt.datetime) -> int:
        """Remove the replaced secrets whose time is over; how many went. Each
        row is read again under its lock, so a change made meanwhile is kept.
        Once a day over a small table: the secrets are looked for in the doc, no
        column repeats them."""
        async with self._session() as session:
            ids = (
                (
                    await session.execute(
                        select(self.row.id)
                        # rows from before the field have no such key: not matched
                        .where(self.row.doc["previous_secrets"] != cast([], JSONB))
                        .order_by(self.row.id)
                    )
                )
                .scalars()
                .all()
            )
        dropped = 0
        for row_id in ids:
            async with self._session() as session, session.begin():
                stored = await self._locked(session, self.row.id == row_id)
                if stored is None:
                    continue
                valid = [s for s in stored.previous_secrets if s.until > now]
                if len(valid) == len(stored.previous_secrets):
                    continue
                dropped += len(stored.previous_secrets) - len(valid)
                stored.previous_secrets = valid
                # housekeeping, not an edit: ``updated_at`` stays as it is
                await session.execute(self._upsert_statement(row_values(stored)))
        return dropped


# A webhook whose form is (still) in the workspace. Deleting a form removes its
# webhooks last: a failure on the way, or a save at the same moment, can leave one
# behind that nobody can open any more, and that must not hold on to a destination.
_OF_A_FORM = exists().where(
    WorkspaceFormRow.workspace_id == FormWebhookRow.workspace_id,
    WorkspaceFormRow.form_id == FormWebhookRow.form_id,
)


class PostgresWebhookDestinationRepository(_SecretsRepository):
    """The addresses a workspace keeps for its forms' webhooks. Every read and
    write names the workspace: a destination of another one is never found."""

    row = WebhookDestinationRow
    document = WebhookDestinationDocument

    @staticmethod
    def _is(workspace_id, destination_id):
        # it comes from a request: Postgres refuses some characters even to compare
        if not is_record_id(destination_id):
            return (false(),)
        return (
            WebhookDestinationRow.id == _id(destination_id),
            WebhookDestinationRow.workspace_id == _id(workspace_id),
        )

    async def get(
        self, workspace_id, destination_id
    ) -> Optional[WebhookDestinationDocument]:
        return await self.one(*self._is(workspace_id, destination_id))

    async def get_many(
        self, workspace_id, destination_ids: Iterable
    ) -> Dict[str, WebhookDestinationDocument]:
        """id -> destination, for those of ``destination_ids`` that are this
        workspace's."""
        ids = [_id(i) for i in dict.fromkeys(destination_ids) if is_record_id(i)]
        if not ids:
            return {}
        found = await self.many(
            WebhookDestinationRow.workspace_id == _id(workspace_id),
            WebhookDestinationRow.id.in_(ids),
        )
        return {_id(document.id): document for document in found}

    async def list_for_workspace(self, workspace_id) -> List[WebhookDestinationDocument]:
        return await self.many(
            WebhookDestinationRow.workspace_id == _id(workspace_id),
            order_by=(WebhookDestinationRow.name_key, WebhookDestinationRow.id),
        )

    async def count_for_workspace(self, workspace_id) -> int:
        return await self.count(WebhookDestinationRow.workspace_id == _id(workspace_id))

    async def forms_using(self, workspace_id) -> Dict[str, List[str]]:
        """destination id -> the ids of the forms with a webhook that uses it."""
        async with self._session() as session:
            rows = await session.execute(
                select(FormWebhookRow.destination_id, FormWebhookRow.form_id)
                .where(
                    FormWebhookRow.workspace_id == _id(workspace_id),
                    FormWebhookRow.destination_id.is_not(None),
                    _OF_A_FORM,
                )
                .distinct()
                .order_by(FormWebhookRow.destination_id, FormWebhookRow.form_id)
            )
        using: Dict[str, List[str]] = {}
        for destination_id, form_id in rows.all():
            using.setdefault(destination_id, []).append(form_id)
        return using

    async def create(
        self, document: WebhookDestinationDocument, max_count: Optional[int] = None
    ) -> WebhookDestinationDocument:
        """Store a new one. With ``max_count`` the count and the insert are one
        step under a lock on the workspace, so two saves at once cannot both pass
        the limit."""
        self._check_collection(document, self.row)
        document.touch()
        in_workspace = WebhookDestinationRow.workspace_id == _id(document.workspace_id)
        try:
            async with self._session() as session, session.begin():
                if max_count is not None:
                    await session.execute(
                        text("select pg_advisory_xact_lock(hashtext(:key))"),
                        {"key": f"webhook_destinations:{document.workspace_id}"},
                    )
                    held = await session.execute(
                        select(func.count()).select_from(self.row).where(in_workspace)
                    )
                    if held.scalar_one() >= max_count:
                        raise TooManyDestinations()
                await session.execute(self._upsert_statement(row_values(document)))
        except IntegrityError as error:
            raise DestinationNameTaken() from error
        return document

    async def change(
        self,
        workspace_id,
        destination_id,
        apply: Callable[[WebhookDestinationDocument], None],
    ) -> Optional[WebhookDestinationDocument]:
        """Apply ``apply(stored)`` (a plain function; what it raises undoes the
        change) to the stored destination and write it. None when there is none."""
        async with self._session() as session, session.begin():
            stored = await self._locked(
                session, *self._is(workspace_id, destination_id)
            )
            if stored is None:
                return None
            apply(stored)
            stored.touch()
            try:
                await session.execute(self._upsert_statement(row_values(stored)))
            except IntegrityError as error:
                raise DestinationNameTaken() from error
        return stored

    async def delete_unused(self, workspace_id, destination_id) -> Optional[List[str]]:
        """Delete the destination unless a webhook uses it. The ids of the forms
        that do (nothing was deleted), an empty list once it is deleted, None
        when there is none. Its row is locked first, and saving a webhook locks
        it too, so no form can start using it in between. A webhook left behind
        by a deleted form goes with it."""
        async with self._session() as session, session.begin():
            found = (
                await session.execute(
                    select(WebhookDestinationRow.id)
                    .where(*self._is(workspace_id, destination_id))
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if found is None:
                return None
            uses = FormWebhookRow.destination_id == found
            forms = (
                (
                    await session.execute(
                        select(FormWebhookRow.form_id)
                        .where(uses, _OF_A_FORM)
                        .distinct()
                        .order_by(FormWebhookRow.form_id)
                    )
                )
                .scalars()
                .all()
            )
            if forms:
                return list(forms)
            await self._delete_recorded(session, FormWebhookRow, uses)
            await self._delete_recorded(
                session, self.row, WebhookDestinationRow.id == found
            )
        await self._prune_tombstones_if_due(self.row)
        return []

    async def delete_by_workspace_ids(self, workspace_ids: Sequence) -> int:
        return await self.delete_where(
            WebhookDestinationRow.workspace_id.in_([_id(w) for w in workspace_ids])
        )


class PostgresFormWebhookRepository(_SecretsRepository):
    row = FormWebhookRow
    document = FormWebhookDocument

    @staticmethod
    def _is(workspace_id, form_id, webhook_id):
        """Only a webhook of this form of this workspace."""
        # it comes from a request: Postgres refuses some characters even to compare
        if not is_record_id(webhook_id):
            return (false(),)
        return (
            FormWebhookRow.id == _id(webhook_id),
            FormWebhookRow.workspace_id == _id(workspace_id),
            FormWebhookRow.form_id == _id(form_id),
        )

    async def get(self, workspace_id, form_id, webhook_id) -> Optional[FormWebhookDocument]:
        return await self.one(*self._is(workspace_id, form_id, webhook_id))

    async def get_by_id(self, webhook_id) -> Optional[FormWebhookDocument]:
        return await self.one(FormWebhookRow.id == _id(webhook_id))

    async def list_for_form(self, workspace_id, form_id) -> List[FormWebhookDocument]:
        return await self.many(
            FormWebhookRow.workspace_id == _id(workspace_id),
            FormWebhookRow.form_id == _id(form_id),
            order_by=(FormWebhookRow.created_at, FormWebhookRow.id),
        )

    async def count_for_form(self, workspace_id, form_id) -> int:
        return await self.count(
            FormWebhookRow.workspace_id == _id(workspace_id),
            FormWebhookRow.form_id == _id(form_id),
        )

    @staticmethod
    async def _hold_destination(session, document: FormWebhookDocument) -> None:
        """A webhook starts to use a destination only while the workspace has it
        (``DestinationMissing`` otherwise): its row is locked until this commits,
        as ``delete_unused`` does, so a webhook never points at a deleted one."""
        found = await session.execute(
            select(WebhookDestinationRow.id)
            .where(
                WebhookDestinationRow.id == _id(document.destination_id),
                WebhookDestinationRow.workspace_id == _id(document.workspace_id),
            )
            .with_for_update(read=True)
        )
        if found.scalar_one_or_none() is None:
            raise DestinationMissing()

    @staticmethod
    async def _destination_held(
        session, document: FormWebhookDocument
    ) -> Optional[WebhookDestinationDocument]:
        """The destination ``document`` uses as it is stored now, its row locked
        for sharing until ``session`` ends. None when it uses none."""
        if not document.destination_id:
            return None
        doc = (
            await session.execute(
                select(WebhookDestinationRow.doc)
                .where(
                    WebhookDestinationRow.id == _id(document.destination_id),
                    WebhookDestinationRow.workspace_id == _id(document.workspace_id),
                )
                .with_for_update(read=True)
            )
        ).scalar_one_or_none()
        return None if doc is None else decode(WebhookDestinationDocument, doc)

    async def save(self, document: FormWebhookDocument) -> FormWebhookDocument:
        """Store a new webhook; ``change`` is for one that exists."""
        if not document.destination_id:
            return await self.save_document(document)
        self._check_collection(document, self.row)
        document.touch()
        async with self._session() as session, session.begin():
            await self._hold_destination(session, document)
            await session.execute(self._upsert_statement(row_values(document)))
        return document

    async def change(
        self,
        workspace_id,
        form_id,
        webhook_id,
        apply: Callable[..., None],
        with_destination: bool = False,
    ) -> Optional[FormWebhookDocument]:
        """Apply ``apply(stored)`` (a plain function; what it raises undoes the
        change) to the stored webhook and write it. None when there is none.

        ``with_destination``: ``apply(stored, destination)``, with the destination
        the webhook uses as it is stored now (None when it uses none), its row
        held until this commits: a rotation of its secret is either in it or
        waits, so a webhook that leaves it takes along the newest secrets."""
        async with self._session() as session, session.begin():
            stored = await self._locked(
                session, *self._is(workspace_id, form_id, webhook_id)
            )
            if stored is None:
                return None
            used = stored.destination_id
            if with_destination:
                apply(stored, await self._destination_held(session, stored))
            else:
                apply(stored)
            if stored.destination_id not in (None, used):
                await self._hold_destination(session, stored)
            stored.touch()
            await session.execute(self._upsert_statement(row_values(stored)))
        return stored

    async def delete(self, workspace_id, form_id, webhook_id) -> int:
        return await self.delete_where(*self._is(workspace_id, form_id, webhook_id))

    async def delete_for_form(self, workspace_id, form_id) -> int:
        return await self.delete_where(
            FormWebhookRow.workspace_id == _id(workspace_id),
            FormWebhookRow.form_id == _id(form_id),
        )

    async def delete_by_form_ids(self, form_ids: Sequence) -> int:
        if not form_ids:
            return 0
        return await self.delete_where(
            FormWebhookRow.form_id.in_([_id(f) for f in form_ids])
        )

    async def delete_by_workspace_ids(self, workspace_ids: Sequence) -> int:
        return await self.delete_where(
            FormWebhookRow.workspace_id.in_([_id(w) for w in workspace_ids])
        )


class PostgresActionLogRepository(RecordRepository):
    row = ActionLogRow
    document = ActionLogDocument

    async def create_if_absent(self, document: ActionLogDocument) -> Optional[ActionLogDocument]:
        """Insert unless this action already has a run for the response (the
        idempotency key): the document, or None when one exists."""
        document.ensure_id()
        values = row_values(document)
        names = self._column_names()
        async with self._session() as session, session.begin():
            result = await session.execute(
                pg_insert(self.row)
                .values({names[k]: v for k, v in values.items()})
                .on_conflict_do_nothing()
                .returning(self.row.id)
            )
            inserted = result.first() is not None
        return document if inserted else None

    async def create(self, document: ActionLogDocument) -> ActionLogDocument:
        return await self.upsert(document)

    async def get(self, log_id) -> Optional[ActionLogDocument]:
        return await self.one(ActionLogRow.id == _id(log_id))

    async def save_existing(self, document: ActionLogDocument) -> bool:
        """Store ``document`` only if its row still exists (an UPDATE by id,
        never an insert): a run deleted meanwhile (its form was deleted) is not
        brought back. False when the row is gone."""
        document.touch()
        values = row_values(document)
        names = self._column_names()
        async with self._session() as session, session.begin():
            table = self.row.__table__
            result = await session.execute(
                update(table)
                .where(table.c.id == _id(document.id))
                .values(
                    {
                        names[key]: values[key]
                        for key in ("doc", "updated_at", "bc_source", "bc_checksum")
                    }
                )
                .returning(table.c.id)
            )
            return result.first() is not None

    async def claim(
        self, log_id, allowed: Iterable[LogStatus], *, now: dt.datetime
    ) -> Optional[ActionLogDocument]:
        """Atomically move a run that is in one of ``allowed`` to
        ``in_progress`` (one attempt more); None when it is in another state,
        i.e. delivered, failed, or being handled by another job."""
        statuses = [s.value for s in allowed]
        async with self._session() as session, session.begin():
            doc = (
                await session.execute(
                    select(self.row.doc)
                    .where(ActionLogRow.id == _id(log_id), ActionLogRow.status.in_(statuses))
                    .with_for_update()
                )
            ).scalar_one_or_none()
            if doc is None:
                return None
            claimed = decode(self.document, doc)
            claimed.status = LogStatus.IN_PROGRESS
            claimed.attempts += 1
            claimed.last_attempt_at = now
            claimed.first_attempt_at = claimed.first_attempt_at or now
            claimed.touch()
            await session.execute(self._upsert_statement(row_values(claimed)))
        return claimed

    async def list_for_form(
        self,
        workspace_id,
        form_id,
        *,
        statuses: Optional[Sequence[str]] = None,
        limit: int = 50,
        offset: int = 0,
        action_type: ActionType = ActionType.WEBHOOK,
    ) -> List[ActionLogDocument]:
        where = self._form_where(workspace_id, form_id, statuses, action_type)
        async with self._session() as session:
            docs = (
                (
                    await session.execute(
                        select(self.row.doc)
                        .where(*where)
                        .order_by(ActionLogRow.created_at.desc(), ActionLogRow.id.desc())
                        .limit(limit)
                        .offset(offset)
                    )
                )
                .scalars()
                .all()
            )
        return [decode(self.document, d) for d in docs]

    async def count_for_form(
        self, workspace_id, form_id, statuses=None, action_type=ActionType.WEBHOOK
    ) -> int:
        return await self.count(
            *self._form_where(workspace_id, form_id, statuses, action_type)
        )

    @staticmethod
    def _of_type(action_type: ActionType):
        """Rows of one kind of action (a row without a type is a webhook's)."""
        if action_type is ActionType.WEBHOOK:
            return or_(
                ActionLogRow.action_type == ActionType.WEBHOOK.value,
                ActionLogRow.action_type.is_(None),
            )
        return ActionLogRow.action_type == action_type.value

    @classmethod
    def _form_where(cls, workspace_id, form_id, statuses, action_type=ActionType.WEBHOOK):
        where = [
            ActionLogRow.workspace_id == _id(workspace_id),
            ActionLogRow.form_id == _id(form_id),
            cls._of_type(action_type),
        ]
        if statuses:
            where.append(ActionLogRow.status.in_(list(statuses)))
        return where

    async def list_pending_before(
        self,
        created_before: dt.datetime,
        limit: int,
        action_type: ActionType = ActionType.WEBHOOK,
    ) -> List[ActionLogDocument]:
        return await self.many(
            ActionLogRow.status == LogStatus.PENDING.value,
            ActionLogRow.created_at < created_before,
            self._of_type(action_type),
            order_by=(ActionLogRow.created_at, ActionLogRow.id),
            limit=limit,
        )

    async def list_stuck(
        self,
        status: LogStatus,
        updated_before: dt.datetime,
        limit: int,
        action_type: ActionType = ActionType.WEBHOOK,
    ) -> List[ActionLogDocument]:
        """``in_progress`` or ``retrying`` rows that did not move for a while:
        the worker died, or the job of a retry is gone."""
        return await self.many(
            ActionLogRow.status == status.value,
            ActionLogRow.updated_at < updated_before,
            self._of_type(action_type),
            order_by=(ActionLogRow.updated_at, ActionLogRow.id),
            limit=limit,
        )

    async def purge_before(self, cutoff: dt.datetime) -> int:
        """Delete every row created before ``cutoff`` (the 30-day retention)."""
        return await self.delete_where(ActionLogRow.created_at < cutoff)

    async def delete_by_response_id(self, workspace_id, form_id, response_id) -> int:
        """The rows of one response of one form of one workspace (a response id
        alone is not scoped: a response is stored once per workspace)."""
        return await self.delete_where(
            ActionLogRow.workspace_id == _id(workspace_id),
            ActionLogRow.form_id == _id(form_id),
            ActionLogRow.response_id == _id(response_id),
        )

    async def delete_for_form(self, workspace_id, form_id) -> int:
        return await self.delete_where(
            ActionLogRow.workspace_id == _id(workspace_id),
            ActionLogRow.form_id == _id(form_id),
        )

    async def delete_by_form_ids(self, form_ids: Sequence) -> int:
        if not form_ids:
            return 0
        return await self.delete_where(ActionLogRow.form_id.in_([_id(f) for f in form_ids]))

    async def delete_by_action(self, action_id) -> int:
        return await self.delete_where(ActionLogRow.action_id == _id(action_id))

    async def delete_by_workspace_ids(self, workspace_ids: Sequence) -> int:
        return await self.delete_where(
            ActionLogRow.workspace_id.in_([_id(w) for w in workspace_ids])
        )


class PostgresWebhookAuditRepository(RecordRepository):
    row = WebhookAuditRow
    document = WebhookAuditDocument

    async def add(self, document: WebhookAuditDocument) -> WebhookAuditDocument:
        return await self.upsert(document)

    async def list_for_form(self, workspace_id, form_id, limit: int = 20) -> List[WebhookAuditDocument]:
        async with self._session() as session:
            docs = (
                (
                    await session.execute(
                        select(self.row.doc)
                        .where(
                            WebhookAuditRow.workspace_id == _id(workspace_id),
                            WebhookAuditRow.form_id == _id(form_id),
                        )
                        .order_by(WebhookAuditRow.created_at.desc(), WebhookAuditRow.id.desc())
                        .limit(limit)
                    )
                )
                .scalars()
                .all()
            )
        return [decode(self.document, d) for d in docs]

    async def delete_for_form(self, workspace_id, form_id) -> int:
        return await self.delete_where(
            WebhookAuditRow.workspace_id == _id(workspace_id),
            WebhookAuditRow.form_id == _id(form_id),
        )

    async def delete_by_form_ids(self, form_ids: Sequence) -> int:
        if not form_ids:
            return 0
        return await self.delete_where(WebhookAuditRow.form_id.in_([_id(f) for f in form_ids]))

    async def delete_by_workspace_ids(self, workspace_ids: Sequence) -> int:
        return await self.delete_where(
            WebhookAuditRow.workspace_id.in_([_id(w) for w in workspace_ids])
        )
