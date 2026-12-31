"""The webhook destinations of a workspace: addresses its forms' webhooks can
share, each with one signing secret. See ``docs/webhooks.md``.

Rules this module keeps:

- Owners and admins only (``workspace.manage``), on every call, and every
  destination is loaded with its workspace in the query.
- An address is checked like a webhook's own: when it is saved, when a webhook
  starts to use it and at every connection.
- Only the detail read returns an address, and only the answer that generated a
  secret returns that secret. Neither is logged or written to the audit log.
- A destination that a form uses is not deleted: the refusal names the forms.
"""

from __future__ import annotations

import datetime as dt
from http import HTTPStatus
from typing import Callable, Dict, List, Optional, Tuple

from common.clock import utcnow
from common.models.user import User
from common.records import RecordId
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from backend.app.models.enum.permission import Permission
from backend.app.repositories.postgres.webhooks import (
    DestinationNameTaken,
    TooManyDestinations,
)
from backend.app.schemas.webhook import WebhookDestinationDocument
from backend.app.schemas.workspace_audit_event import (
    WEBHOOK_DESTINATION_CREATED,
    WEBHOOK_DESTINATION_DELETED,
    WEBHOOK_DESTINATION_UPDATED,
)
from backend.app.services.form_access import audit
from backend.app.services.option_sources import text
from backend.app.services.registration.secrets import SecretUnreadable
from backend.app.services.webhooks import signing
from backend.app.services.webhooks.checks import checked_url, not_found, refused
from backend.app.services.webhooks.mode import refuse_when_off
from backend.app.services.webhooks.sealing import seal_url
from backend.app.services.webhooks.targets import WebhookTargets

MAX_DESTINATIONS = 50


class _Unchanged(Exception):
    """Raised inside a change when the stored destination already is as asked:
    nothing is written."""


class _MovesUnrecorded(Exception):
    """Raised inside a change that would give the destination another address
    without that being recorded first: the change is undone, recorded, and
    made again."""

    def __init__(self, changed: List[str]):
        super().__init__("url")
        self.changed = changed


class _CamelModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, alias_generator=to_camel)


class DestinationFormDto(_CamelModel):
    form_id: str
    title: Optional[str] = None


class DestinationDto(_CamelModel):
    """What the list shows: the host, never the address (it can hold a token)."""

    id: str
    name: str
    host: str
    # the forms with a webhook that uses it
    forms: List[DestinationFormDto] = Field(default_factory=list)
    secret_set_at: Optional[dt.datetime] = None
    # until when a secret it had before still counts
    previous_secret_until: Optional[dt.datetime] = None
    created_at: Optional[dt.datetime] = None
    updated_at: Optional[dt.datetime] = None


class DestinationDetailDto(DestinationDto):
    url: str


class DestinationCreatedDto(DestinationDto):
    """The answer to a create or a rotation that generated a secret: the only
    responses that carry one."""

    secret: str = Field(..., repr=False)


class DestinationCreateDto(_CamelModel):
    # the name and the secret are checked by the service: an error of this model
    # would name the secret
    name: str
    url: str = Field(..., min_length=1, max_length=2048)
    # empty: one is generated
    secret: Optional[str] = Field(None, repr=False)


class DestinationUpdateDto(_CamelModel):
    name: Optional[str] = None
    url: Optional[str] = Field(None, min_length=1, max_length=2048)
    # empty: the present one stays
    secret: Optional[str] = Field(None, repr=False)


def _name(value: str) -> Tuple[str, str]:
    cleaned = text.clean(value, text.NAME_MAX)
    if cleaned is None:
        raise refused(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "invalid_name",
            f"A destination needs a name of 1 to {text.NAME_MAX} characters, "
            "without hidden characters.",
        )
    return cleaned, text.fold(cleaned)


class WebhookDestinationService:
    def __init__(
        self,
        *,
        authorization_service,
        destination_repo,
        workspace_form_repo,
        crypto,
        rate_limiter=None,
        audit_repo=None,
        clock: Callable[[], dt.datetime] = utcnow,
    ):
        self._authorization = authorization_service
        self._destinations = destination_repo
        self._forms = workspace_form_repo
        self._crypto = crypto
        self._limiter = rate_limiter
        self._audit = audit_repo
        self._clock = clock
        self._targets = WebhookTargets(destination_repo, crypto, lambda: self._clock())

    async def _manage(self, user: User, workspace_id: RecordId) -> None:
        await self._authorization.authorize(
            user, Permission.WORKSPACE_MANAGE, workspace_id
        )

    async def _destination_of(
        self, workspace_id, destination_id
    ) -> WebhookDestinationDocument:
        document = await self._destinations.get(workspace_id, destination_id)
        if document is None:
            raise not_found()
        return document

    async def _form_dtos(
        self, workspace_id, form_ids: List[str]
    ) -> Dict[str, DestinationFormDto]:
        titles = await self._forms.titles_in_workspace(workspace_id, form_ids)
        return {
            form_id: DestinationFormDto(form_id=form_id, title=titles.get(form_id))
            for form_id in form_ids
        }

    async def _shown(
        self, workspace_id, documents: List[WebhookDestinationDocument]
    ) -> List[DestinationDto]:
        using = await self._destinations.forms_using(workspace_id)
        forms = await self._form_dtos(
            workspace_id,
            list({f for d in documents for f in using.get(str(d.id), [])}),
        )
        now = self._clock()
        return [
            DestinationDto(
                id=str(d.id),
                name=d.name,
                host=d.host,
                forms=[forms[f] for f in using.get(str(d.id), [])],
                secret_set_at=d.secret_set_at,
                previous_secret_until=signing.valid_until(d, d.host, now),
                created_at=d.created_at,
                updated_at=d.updated_at,
            )
            for d in documents
        ]

    async def _one(self, document: WebhookDestinationDocument) -> DestinationDto:
        (shown,) = await self._shown(document.workspace_id, [document])
        return shown

    @staticmethod
    def _log(event: str, workspace_id, destination_id, user: User, changed=()) -> None:
        logger.info(
            "webhook destination {}: workspace={} destination={} by={} changed={}",
            event,
            workspace_id,
            destination_id,
            user.id,
            list(changed),
        )

    # ------------------------------------------------------------------ reads

    async def list_destinations(
        self, workspace_id: RecordId, user: User
    ) -> List[DestinationDto]:
        await self._manage(user, workspace_id)
        return await self._shown(
            workspace_id, await self._destinations.list_for_workspace(workspace_id)
        )

    async def get_destination(
        self, workspace_id: RecordId, destination_id: str, user: User
    ) -> DestinationDetailDto:
        """The one place its address is opened for a person (to edit it)."""
        await self._manage(user, workspace_id)
        document = await self._destination_of(workspace_id, destination_id)
        try:
            url = self._targets.url(self._targets.of_destination(document))
        except SecretUnreadable:
            raise refused(
                HTTPStatus.CONFLICT,
                "url_unreadable",
                "The address of this destination could not be read. Enter it again.",
            )
        return DestinationDetailDto(**(await self._one(document)).model_dump(), url=url)

    # ----------------------------------------------------------------- writes

    async def create_destination(
        self, workspace_id: RecordId, request: DestinationCreateDto, user: User
    ) -> DestinationDto:
        """The secret is in the answer only when it was generated here."""
        await self._manage(user, workspace_id)
        refuse_when_off()
        name, name_key = _name(request.name)
        entered = signing.entered(request.secret)
        if (
            await self._destinations.count_for_workspace(workspace_id)
            >= MAX_DESTINATIONS
        ):
            raise self._too_many()
        url, host = await checked_url(self._limiter, request.url, workspace_id)
        document = WebhookDestinationDocument(
            workspace_id=workspace_id,
            name=name,
            name_key=name_key,
            url_sealed="",
            host=host,
            created_by=str(user.id),
            updated_by=str(user.id),
        )
        document.ensure_id()
        document.url_sealed = seal_url(self._crypto, workspace_id, document.id, url)
        generated = None if entered else signing.new_secret()
        signing.replace(document, self._crypto, entered or generated, self._clock())
        try:
            document = await self._destinations.create(document, MAX_DESTINATIONS)
        except DestinationNameTaken:
            raise self._name_taken()
        except TooManyDestinations:
            raise self._too_many()
        # nothing is sent to it until a form uses it: best effort
        await audit.record(
            self._audit,
            WEBHOOK_DESTINATION_CREATED,
            workspace_id,
            user,
            destination_id=str(document.id),
        )
        self._log("created", workspace_id, document.id, user)
        shown = await self._one(document)
        if generated is None:
            return shown
        return DestinationCreatedDto(**shown.model_dump(), secret=generated)

    @staticmethod
    def _name_taken() -> Exception:
        return refused(
            HTTPStatus.CONFLICT, "name_taken", "A destination with this name exists."
        )

    @staticmethod
    def _too_many() -> Exception:
        return refused(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "too_many_destinations",
            f"At most {MAX_DESTINATIONS} webhook destinations per workspace.",
        )

    async def _change(
        self,
        workspace_id: RecordId,
        destination_id: str,
        user: User,
        changed: List[str],
        apply: Callable[[WebhookDestinationDocument], None],
    ) -> DestinationDto:
        """Make the change on what is stored and record it. A new address sends
        the answers of its forms somewhere else: recorded first, or refused. The
        rest is best effort, after: the audit store never stands in the way of
        replacing or stopping a secret that leaked."""
        entry = dict(destination_id=str(destination_id), changed=changed)
        moves = "url" in changed
        if moves:
            await audit.record_or_refuse(
                self._audit, WEBHOOK_DESTINATION_UPDATED, workspace_id, user, **entry
            )

        def apply_and_sign(stored: WebhookDestinationDocument) -> None:
            apply(stored)
            stored.updated_by = str(user.id)

        try:
            document = await self._destinations.change(
                workspace_id, destination_id, apply_and_sign
            )
        except DestinationNameTaken:
            raise self._name_taken()
        if document is None:
            raise not_found()
        if not moves:
            await audit.record(
                self._audit, WEBHOOK_DESTINATION_UPDATED, workspace_id, user, **entry
            )
        self._log("updated", workspace_id, destination_id, user, changed)
        return await self._one(document)

    async def _edit(
        self,
        workspace_id: RecordId,
        destination_id: str,
        user: User,
        read: WebhookDestinationDocument,
        changes: Callable[[WebhookDestinationDocument], List[str]],
        apply: Callable[[WebhookDestinationDocument, List[str]], None],
    ) -> DestinationDto:
        """Like ``_change``, but what changes (``changes(stored)``) is decided on
        the locked row, not on ``read``, the copy read before: two admins editing
        at once do not lose an edit that looked like "no change" on that copy.

        A new address is still recorded before it is written, or refused. That
        is done ahead when ``read`` already shows the move; a move that only the
        locked row shows (a colleague changed the address meanwhile) undoes the
        change, is recorded, and the change is made again."""
        recorded: List[List[str]] = []  # the entry recorded ahead, if any
        ahead = changes(read)
        if "url" in ahead:
            await audit.record_or_refuse(
                self._audit,
                WEBHOOK_DESTINATION_UPDATED,
                workspace_id,
                user,
                destination_id=str(destination_id),
                changed=ahead,
            )
            recorded.append(ahead)
        made: List[str] = []
        unchanged: List[WebhookDestinationDocument] = []

        def apply_and_sign(stored: WebhookDestinationDocument) -> None:
            made.clear()
            parts = changes(stored)
            if "url" in parts and not recorded:
                raise _MovesUnrecorded(parts)
            if not parts:
                unchanged.append(stored.model_copy(deep=True))
                raise _Unchanged()
            apply(stored, parts)
            stored.updated_by = str(user.id)
            made.extend(parts)

        while True:
            try:
                document = await self._destinations.change(
                    workspace_id, destination_id, apply_and_sign
                )
            except _MovesUnrecorded as moving:
                # at most once: the second time it is recorded
                await audit.record_or_refuse(
                    self._audit,
                    WEBHOOK_DESTINATION_UPDATED,
                    workspace_id,
                    user,
                    destination_id=str(destination_id),
                    changed=moving.changed,
                )
                recorded.append(moving.changed)
                continue
            except _Unchanged:
                return await self._one(unchanged[0])
            except DestinationNameTaken:
                raise self._name_taken()
            break
        if document is None:
            raise not_found()
        if not recorded:
            await audit.record(
                self._audit,
                WEBHOOK_DESTINATION_UPDATED,
                workspace_id,
                user,
                destination_id=str(destination_id),
                changed=list(made),
            )
        self._log("updated", workspace_id, destination_id, user, list(made))
        return await self._one(document)

    async def update_destination(
        self,
        workspace_id: RecordId,
        destination_id: str,
        request: DestinationUpdateDto,
        user: User,
    ) -> DestinationDto:
        """Holds for every form that uses it. A delivery that still waits to go
        to another host is cancelled when its time comes."""
        await self._manage(user, workspace_id)
        document = await self._destination_of(workspace_id, destination_id)
        name = _name(request.name) if request.name is not None else None
        secret = signing.entered(request.secret)
        address: Optional[Tuple[str, str]] = None
        if request.url is not None:
            address = await checked_url(self._limiter, request.url, workspace_id)
        now = self._clock()

        def changes(stored: WebhookDestinationDocument) -> List[str]:
            target = self._targets.of_destination(stored)
            parts = []
            if name is not None and name[0] != stored.name:
                parts.append("name")
            if address is not None and not self._targets.has_url(target, address[0]):
                parts.append("url")
            if secret is not None and not self._targets.has_secret(target, secret):
                parts.append("secret")
            return parts

        def apply(stored: WebhookDestinationDocument, parts: List[str]) -> None:
            if "name" in parts:
                stored.name, stored.name_key = name
            # before the address: the secret it replaces stays bound to the host
            # it was used with
            if "secret" in parts:
                signing.replace(stored, self._crypto, secret, now)
            if "url" in parts:
                url, stored.host = address
                stored.url_sealed = seal_url(self._crypto, workspace_id, stored.id, url)

        return await self._edit(
            workspace_id, destination_id, user, document, changes, apply
        )

    async def rotate_secret(
        self, workspace_id: RecordId, destination_id: str, user: User
    ) -> DestinationCreatedDto:
        """A new secret, shown once. The one before still counts for a while
        (``signing.OVERLAP``); ``stop_old_secrets`` ends that."""
        await self._manage(user, workspace_id)
        secret, now = signing.new_secret(), self._clock()
        shown = await self._change(
            workspace_id,
            destination_id,
            user,
            ["secret"],
            lambda stored: signing.replace(stored, self._crypto, secret, now),
        )
        return DestinationCreatedDto(**shown.model_dump(), secret=secret)

    async def stop_old_secrets(
        self, workspace_id: RecordId, destination_id: str, user: User
    ) -> DestinationDto:
        """From now on only the secret in use counts."""
        await self._manage(user, workspace_id)
        document = await self._destination_of(workspace_id, destination_id)

        def apply(stored: WebhookDestinationDocument, _parts: List[str]) -> None:
            stored.previous_secrets = []

        # decided on the locked row: a secret replaced a moment ago (say, by a
        # colleague) is stopped too, not kept for its 24 hours
        return await self._edit(
            workspace_id,
            destination_id,
            user,
            document,
            lambda stored: ["previous_secrets"] if stored.previous_secrets else [],
            apply,
        )

    async def delete_destination(
        self, workspace_id: RecordId, destination_id: str, user: User
    ) -> None:
        await self._manage(user, workspace_id)
        using = await self._destinations.delete_unused(workspace_id, destination_id)
        if using is None:
            raise not_found()
        if using:
            named = await self._form_dtos(workspace_id, using)
            raise refused(
                HTTPStatus.CONFLICT,
                "destination_in_use",
                "Forms still use this destination. Change their webhooks first.",
                forms=[form.model_dump(by_alias=True) for form in named.values()],
            )
        # no form used it, so nothing was sent to it any more: best effort
        await audit.record(
            self._audit,
            WEBHOOK_DESTINATION_DELETED,
            workspace_id,
            user,
            destination_id=str(destination_id),
        )
        self._log("deleted", workspace_id, destination_id, user)
