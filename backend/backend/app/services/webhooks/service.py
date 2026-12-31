"""Self-service webhooks per form: configuration, the hook on submit, the
delivery job's logic, the action log and its purge, and the deletion hooks.
See ``docs/webhooks.md``.

Rules this module keeps:

- Nothing external is called on a respondent's request path: submitting writes
  one log row per enabled webhook and queues one job each (by log id) and
  returns.
- A webhook runs in the backend's jobs worker, on the ``webhooks`` queue, as the
  backend's role. No creator code is involved, and the actions executor's
  database role can neither see nor queue these jobs (``jobs/schema.py``).
- Answers are decrypted only inside :meth:`WebhookService.run_delivery`, reduced
  to the mapped questions, built into the body in memory and never stored,
  logged or queued.
- A log row holds ids, a status, counters, timings and one of our error codes:
  no answer, no body, no address, no secret and no text of the destination.
- Every object is loaded with its workspace and form in the query.
- Logs name ids, counts and our codes; never answers, bodies, addresses, secrets
  or the destination's text.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import re
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any, Awaitable, Callable, Dict, List, Literal, Optional, Tuple, Union

from common.clock import utcnow
from common.models.user import User
from common.records import RecordId
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from backend.app.models.enum.permission import Permission
from backend.app.repositories.postgres.webhooks import DestinationMissing
from backend.config import settings
from backend.app.schemas.webhook import (
    ActionCondition,
    ActionLogDocument,
    FormWebhookDocument,
    LogStatus,
    WebhookAuditDocument,
    WebhookDestinationDocument,
    WebhookField,
)
from backend.app.services import action_conditions
from backend.app.services.builtin_actions.mapping import all_questions_mapping
from backend.app.services.registration import body as body_builder
from backend.app.services.registration import client
from backend.app.services.registration.secrets import SecretUnreadable
from backend.app.services.webhooks import formats, guard, payload, sender, signing
from backend.app.services.webhooks.checks import checked_url
from backend.app.services.webhooks.checks import not_found as _not_found
from backend.app.services.webhooks.checks import rate_limit
from backend.app.services.webhooks.checks import refused as _refused
from backend.app.services.webhooks.context import WebhookContext
from backend.app.services.webhooks.sealing import seal_url
from backend.app.services.webhooks.mode import refuse_when_off, webhooks_enabled
from backend.app.services.webhooks.retry import (  # noqa: F401
    MAX_ATTEMPTS,
    WebhookRetry,
    backoff_seconds,
)
from backend.app.services.webhooks.targets import Target, WebhookTargets

# how long the log keeps a run (the daily purge deletes older rows)
LOG_RETENTION = dt.timedelta(days=30)
# a pending run without a queued job is queued again after this long
REDEFER_AFTER = dt.timedelta(minutes=2)
# an in-progress run that did not move for this long lost its worker
STUCK_AFTER = dt.timedelta(minutes=30)
SWEEP_BATCH = 200
MAX_WEBHOOKS_PER_FORM = 5
MAX_FIELDS = 100
# how often one attempt may send: with the secret in use, and after a refusal with
# those its destination and the webhook itself had before
MAX_REQUESTS = 1 + 2 * signing.MAX_PREVIOUS
# and how long it goes on after refusals: a receiver that takes its time to
# refuse must not hold one of the worker's few slots with every one of them
SEND_AGAIN_WITHIN = dt.timedelta(seconds=40)
TEST_SCOPE = "webhook_test"
TEST_PER_WINDOW = 5  # per webhook
TEST_WORKSPACE_PER_WINDOW = 20  # all webhooks of a workspace together
TEST_WINDOW_SECONDS = 60
_OPEN_STATES = (LogStatus.PENDING, LogStatus.RETRYING)


class _Unchanged(Exception):
    """Raised inside a change's ``apply`` when it writes nothing: the change is
    undone instead of touching the webhook."""


@dataclass(frozen=True)
class Outcome:
    status: str
    retry_after: Optional[int] = None
    retry: bool = False


class _CamelModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, alias_generator=to_camel)


class FieldDto(_CamelModel):
    source: str = Field(..., min_length=1, max_length=200)
    key: Optional[str] = Field(None, max_length=64)


class DestinationRefDto(_CamelModel):
    """The workspace destination a webhook uses."""

    id: str
    name: str


class WebhookDto(_CamelModel):
    """What the list shows: the host, never the address (it can hold a token)."""

    id: str
    host: str
    # the workspace destination the host and the secret come from (None: the
    # webhook has its own)
    destination: Optional[DestinationRefDto] = None
    enabled: bool
    fields: List[FieldDto] = Field(default_factory=list)
    # runs only when it holds on the submitted answers (None: every submission)
    condition: Optional[ActionCondition] = None
    # the body's format: ``envelope`` (signed, the mapped questions) or, for a
    # built-in action that moved here, ``legacy_list``, ``slack`` or ``discord``
    # (every question; ``fields`` is not used). ``all_questions``: an
    # ``envelope`` webhook that sends every question the form has
    format: str = "envelope"
    all_questions: bool = False
    # ``envelope`` only: each delivery also names the workspace, the form and
    # the questions it holds
    send_context: bool = False
    # the secret itself is returned once, by the answer that generated it
    has_secret: bool
    secret_set_at: Optional[dt.datetime] = None
    # until when a secret the webhook itself had before still counts
    previous_secret_until: Optional[dt.datetime] = None
    created_at: Optional[dt.datetime] = None
    updated_at: Optional[dt.datetime] = None


class WebhookDetailDto(WebhookDto):
    """The owner-facing view of one webhook (to edit it): the address, opened
    from its sealed form for ``workspace.manage`` only. None when it uses a
    destination: that one's own detail has it."""

    url: Optional[str] = None


class WebhookCreatedDto(WebhookDto):
    """The answer to a create, a change or a rotation that generated a secret:
    the only responses that carry one."""

    secret: str = Field(..., repr=False)


class _WhereDto(_CamelModel):
    """Where a webhook sends: an address of its own or one of the workspace's
    destinations, never both."""

    url: Optional[str] = Field(None, min_length=1, max_length=2048)
    destination_id: Optional[str] = Field(None, min_length=1, max_length=64)
    # to choose the signing secret of a webhook with its own address (empty: one
    # is generated, or the present one stays). Checked by the service, as an
    # error of this model would name the value; never returned
    secret: Optional[str] = Field(None, repr=False)


class WebhookCreateDto(_WhereDto):
    fields: List[FieldDto] = Field(default_factory=list)
    enabled: bool = True
    condition: Optional[ActionCondition] = None
    # a new receiver is set up for the body with the context
    send_context: bool = True


class WebhookUpdateDto(_WhereDto):
    fields: Optional[List[FieldDto]] = None
    enabled: Optional[bool] = None
    # an explicit null removes the condition (``model_fields_set`` tells)
    condition: Optional[ActionCondition] = None
    # the only change a creator can make to the format: from ``legacy_list`` to
    # the signed ``envelope`` (``Literal``: any other value is a 422)
    format: Optional[Literal["envelope"]] = None
    send_context: Optional[bool] = None


class VariableDto(_CamelModel):
    source: str
    label: str
    type: str
    supported: bool
    reason: Optional[str] = None


class DeliveryDto(_CamelModel):
    id: str
    action_type: str
    webhook_id: str
    host: Optional[str] = None
    event: str
    response_id: Optional[str] = None
    status: str
    attempts: int
    last_error_code: Optional[str] = None
    last_http_status: Optional[int] = None
    last_duration_ms: Optional[int] = None
    # delivered, but only signed with a secret that was replaced: the receiver
    # still has to be given the new one
    previous_secret_used: bool = False
    first_attempt_at: Optional[dt.datetime] = None
    last_attempt_at: Optional[dt.datetime] = None
    next_attempt_at: Optional[dt.datetime] = None
    finished_at: Optional[dt.datetime] = None
    created_at: Optional[dt.datetime] = None


class DeliveryPageDto(_CamelModel):
    items: List[DeliveryDto]
    total: int


class AuditDto(_CamelModel):
    id: str
    webhook_id: str
    event: str
    actor_id: Optional[str] = None
    changed: List[str] = Field(default_factory=list)
    host: Optional[str] = None
    created_at: Optional[dt.datetime] = None


class StatusDto(_CamelModel):
    enabled: bool


def _uses_destination() -> Exception:
    return _refused(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "uses_destination",
        "This webhook uses a destination of the workspace: change the secret there.",
    )


def _no_destination() -> Exception:
    """The same for a destination of another workspace and one that is gone."""
    return _refused(
        HTTPStatus.NOT_FOUND,
        "destination_not_found",
        "This webhook destination does not exist.",
    )


def _not_signed() -> Exception:
    return _refused(
        HTTPStatus.UNPROCESSABLE_ENTITY,
        "format_not_signed",
        "A Slack or Discord webhook has no signing secret.",
    )


def _webhook_dto(
    document: FormWebhookDocument, target: Optional[Target], now: dt.datetime
) -> WebhookDto:
    return WebhookDto(
        id=str(document.id),
        host=target.host if target else "",
        destination=(
            DestinationRefDto(id=target.destination_id, name=target.destination_name)
            if target and target.destination_id
            else None
        ),
        enabled=document.enabled,
        fields=[FieldDto(source=f.source, key=f.key) for f in document.fields],
        condition=document.condition,
        format=document.format,
        all_questions=document.all_questions,
        send_context=document.send_context,
        has_secret=bool(target and target.secret_sealed),
        secret_set_at=target.secret_set_at if target else None,
        previous_secret_until=(
            signing.valid_until(document, target.host, now) if target else None
        ),
        created_at=document.created_at,
        updated_at=document.updated_at,
    )


def _delivery_dto(
    document: ActionLogDocument, hosts: Dict[str, str]
) -> DeliveryDto:
    return DeliveryDto(
        id=str(document.id),
        action_type=document.action_type.value,
        webhook_id=document.action_id,
        host=document.host or hosts.get(document.action_id),
        event=document.event,
        response_id=document.response_id,
        status=document.status.value,
        attempts=document.attempts,
        last_error_code=document.last_error_code,
        last_http_status=document.last_http_status,
        last_duration_ms=document.last_duration_ms,
        previous_secret_used=document.previous_secret_used,
        first_attempt_at=document.first_attempt_at,
        last_attempt_at=document.last_attempt_at,
        next_attempt_at=document.next_attempt_at,
        finished_at=document.finished_at,
        created_at=document.created_at,
    )


def _content(hook: FormWebhookDocument) -> tuple:
    """What a webhook's body is built from, next to the submission."""
    return hook.format, hook.all_questions, hook.fields


# what a receiver answers to a signature it does not accept
_SIGNATURE_REFUSED = (401, 403)


def _refusal(failed: client.SendFailed) -> bool:
    """The receiver answered and does not want it (a 4xx, not 408 or 429)."""
    return failed.code == "http_4xx" and failed.permanent


def _signature_refused(failed: client.SendFailed) -> bool:
    """A refusal of the signature (401, 403): worth asking again with an old
    secret. Another 4xx (400, 404, 410, 413, 422) is about the request itself,
    and an old secret would only send the same body to the same address again."""
    return _refusal(failed) and failed.http_status in _SIGNATURE_REFUSED


async def _defer_job(log_id: str) -> None:
    """Queue ``deliver_webhook`` for a log row: the id is the only argument."""
    from procrastinate.exceptions import AlreadyEnqueued

    from backend.jobs import tasks

    try:
        await tasks.deliver_webhook.configure(
            # no ``lock`` (a hard-killed worker would leave one behind); one
            # send at a time is the atomic claim in ``run_delivery``
            queueing_lock=f"deliver_webhook:{log_id}",
        ).defer_async(log_id=log_id)
    except AlreadyEnqueued:
        pass


class WebhookService:
    def __init__(
        self,
        *,
        authorization_service,
        webhook_repo,
        destination_repo,
        log_repo,
        audit_repo,
        workspace_form_repo,
        form_repo,
        form_response_service,
        crypto,
        rate_limiter=None,
        defer: Optional[Callable[[str], Awaitable[None]]] = None,
        clock: Callable[[], dt.datetime] = utcnow,
        workspace_repo=None,
    ):
        self._authorization = authorization_service
        self._webhooks = webhook_repo
        self._destinations = destination_repo
        # the address and the secret of a webhook, its own or its destination's:
        # read them here, never from the stored webhook
        self._targets = WebhookTargets(destination_repo, crypto, lambda: self._clock())
        self._logs = log_repo
        self._audit = audit_repo
        self._workspace_forms = workspace_form_repo
        self._forms = form_repo
        self._responses = form_response_service
        self._crypto = crypto
        self._limiter = rate_limiter
        self._defer = defer or _defer_job
        self._clock = clock
        # the Slack and Discord messages name the workspace in their link
        self._workspaces = workspace_repo
        self._context = WebhookContext(workspace_repo, workspace_form_repo)

    # ------------------------------------------------------------ status

    @staticmethod
    def status() -> StatusDto:
        return StatusDto(enabled=webhooks_enabled())

    # ----------------------------------------------------- authorization

    async def _manage(self, user: User, workspace_id: RecordId, form_id: str) -> None:
        """Webhooks send answers to a third party: owners and admins
        (``workspace.manage``), for a form of this workspace."""
        await self._authorization.authorize(
            user, Permission.WORKSPACE_MANAGE, workspace_id, form_id=str(form_id)
        )

    async def _staff(self, user: User, workspace_id: RecordId, form_id: str) -> None:
        """The log holds ids and codes only: whoever edits the form or reads
        the audit log may look at it."""
        held = await self._authorization.delivery_log_permissions(
            user, workspace_id, form_id
        )
        for permission in (Permission.FORM_EDIT, Permission.AUDIT_READ):
            if permission in held:
                # 404 when the form is not this workspace's, as every other read
                return await self._authorization.authorize(
                    user, permission, workspace_id, form_id=str(form_id)
                )
        # neither: 403
        await self._authorization.authorize(
            user, Permission.FORM_EDIT, workspace_id, form_id=str(form_id)
        )

    # ------------------------------------------------------- configuration

    async def _form_for_variables(self, form_id):
        latest = await self._forms.get_latest_version_of_form(form_id)
        return latest or await self._forms.get_form_document_by_id(str(form_id))

    async def list_variables(
        self, workspace_id: RecordId, form_id: str, user: User
    ) -> List[VariableDto]:
        await self._manage(user, workspace_id, form_id)
        form = await self._form_for_variables(form_id)
        return [
            VariableDto(
                source=v.source,
                label=v.label,
                type=v.type,
                supported=v.supported and v.type != "file_upload",
                reason=(
                    "file_not_sent"
                    if v.type == "file_upload"
                    else v.reason
                ),
            )
            for v in body_builder.variables_of(form).values()
            if v.kind != "group_child"
        ]

    async def list_webhooks(
        self, workspace_id: RecordId, form_id: str, user: User
    ) -> List[WebhookDto]:
        await self._manage(user, workspace_id, form_id)
        documents = await self._webhooks.list_for_form(workspace_id, form_id)
        targets = await self._targets.of_all(documents)
        now = self._clock()
        return [_webhook_dto(d, targets.get(str(d.id)), now) for d in documents]

    def _open_url(self, target: Target) -> str:
        try:
            return self._targets.url(target)
        except SecretUnreadable:
            raise _refused(
                HTTPStatus.CONFLICT,
                "url_unreadable",
                "The address of this webhook could not be read. Enter it again.",
            )

    async def get_webhook(
        self, workspace_id: RecordId, form_id: str, webhook_id: str, user: User
    ) -> WebhookDetailDto:
        """The owner-facing view: the one place the address is opened for a
        person (to edit it)."""
        await self._manage(user, workspace_id, form_id)
        document = await self._webhook_of(workspace_id, form_id, webhook_id)
        return WebhookDetailDto(
            **(await self._dto(document)).model_dump(),
            url=(
                None
                if document.destination_id
                else self._open_url(await self._target_of(document))
            ),
        )

    async def _check_again(self, document: FormWebhookDocument, format_: str) -> None:
        """The address the webhook is about to send to, checked now and not
        trusted from when it was saved."""
        await checked_url(
            self._limiter,
            self._open_url(await self._target_of(document)),
            document.workspace_id,
            format_,
        )

    async def _checked_fields(self, form, items: List[FieldDto]) -> List[WebhookField]:
        if len(items) > MAX_FIELDS:
            raise _refused(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "too_many_fields",
                f"At most {MAX_FIELDS} questions.",
            )
        index = body_builder.variables_of(form)
        mapping: List[WebhookField] = []
        keys = set()
        sources = set()
        for item in items:
            variable = index.get(item.source)
            if variable is None or variable.kind == "group_child":
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "unknown_variable",
                    "This form has no such question.",
                )
            if variable.type == "file_upload":
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "file_not_sent",
                    "Files are not sent by webhooks.",
                )
            if not variable.supported:
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "variable_not_supported",
                    "This kind of question cannot be sent yet.",
                )
            key = item.key or re.sub(r"[^A-Za-z0-9_]", "_", item.source)
            if (
                not payload.KEY_PATTERN.match(key)
                or key in keys
                or item.source in sources
            ):
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "invalid_key",
                    "Names are unique and use letters, digits and _ only.",
                )
            keys.add(key)
            sources.add(item.source)
            mapping.append(WebhookField(source=item.source, key=key))
        return mapping

    async def _record(
        self,
        document: FormWebhookDocument,
        event: str,
        user: User,
        changed: Optional[List[str]] = None,
    ) -> None:
        """One audit entry (names of what changed, never values) and a log line
        with ids."""
        target = await self._targets.of(document)
        await self._audit.add(
            WebhookAuditDocument(
                workspace_id=document.workspace_id,
                form_id=document.form_id,
                webhook_id=str(document.id),
                event=event,
                actor_id=str(user.id),
                changed=changed or [],
                host=target.host if target else None,
            )
        )
        logger.info(
            "webhook {}: workspace={} form={} webhook={} by={} changed={}",
            event,
            document.workspace_id,
            document.form_id,
            document.id,
            user.id,
            changed or [],
        )

    async def create_webhook(
        self,
        workspace_id: RecordId,
        form_id: str,
        request: WebhookCreateDto,
        user: User,
    ) -> WebhookDto:
        """The secret is in the answer only when it was generated here."""
        await self._manage(user, workspace_id, form_id)
        refuse_when_off()
        if (request.url is None) == (request.destination_id is None):
            raise self._one_address()
        entered = signing.entered(request.secret)
        if entered and request.destination_id is not None:
            raise _uses_destination()
        if (
            await self._webhooks.count_for_form(workspace_id, form_id)
            >= MAX_WEBHOOKS_PER_FORM
        ):
            raise _refused(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "too_many_webhooks",
                f"At most {MAX_WEBHOOKS_PER_FORM} webhooks per form.",
            )
        document = FormWebhookDocument(
            workspace_id=workspace_id,
            form_id=str(form_id),
            destination_id=request.destination_id,
            url_sealed="",
            host="",
            enabled=request.enabled,
            send_context=request.send_context,
            created_by=str(user.id),
            updated_by=str(user.id),
        )
        document.ensure_id()
        generated: Optional[str] = None
        if request.url is None:
            await self._check_again(document, formats.ENVELOPE)
        else:
            url, host = await checked_url(self._limiter, request.url, workspace_id)
            if not entered:
                generated = signing.new_secret()
            signing.replace(
                document, self._crypto, entered or generated, self._clock()
            )
            document.url_sealed = seal_url(self._crypto, workspace_id, document.id, url)
            document.host = host
        form = await self._form_for_variables(form_id)
        document.fields = await self._checked_fields(form, request.fields)
        document.condition = action_conditions.checked_condition(
            form, request.condition
        )
        try:
            document = await self._webhooks.save(document)
        except DestinationMissing:
            raise _no_destination()
        await self._record(document, "created", user)
        return await self._answer(document, generated)

    @staticmethod
    def _one_address() -> Exception:
        return _refused(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "url_or_destination",
            "Give an address or a destination, one of the two.",
        )

    async def _dto(self, document: FormWebhookDocument) -> WebhookDto:
        return _webhook_dto(document, await self._targets.of(document), self._clock())

    async def _answer(
        self, document: FormWebhookDocument, generated: Optional[str]
    ) -> WebhookDto:
        shown = await self._dto(document)
        if generated is None:
            return shown
        return WebhookCreatedDto(**shown.model_dump(), secret=generated)

    async def _webhook_of(self, workspace_id, form_id, webhook_id) -> FormWebhookDocument:
        document = await self._webhooks.get(workspace_id, form_id, webhook_id)
        if document is None:
            raise _not_found()
        return document

    async def _target_of(self, document: FormWebhookDocument) -> Target:
        target = await self._targets.of(document)
        if target is None:
            raise _no_destination()
        return target

    async def _change(
        self,
        workspace_id: RecordId,
        form_id: str,
        webhook_id: str,
        apply: Callable[..., None],
        with_destination: bool = False,
    ) -> FormWebhookDocument:
        try:
            document = await self._webhooks.change(
                workspace_id, form_id, webhook_id, apply, with_destination
            )
        except DestinationMissing:
            raise _no_destination()
        if document is None:
            raise _not_found()
        return document

    async def update_webhook(
        self,
        workspace_id: RecordId,
        form_id: str,
        webhook_id: str,
        request: WebhookUpdateDto,
        user: User,
    ) -> WebhookDto:
        """The secret is in the answer only when one was generated: a webhook
        that has none of its own (it leaves a destination, or lost it) gets one
        with its address."""
        await self._manage(user, workspace_id, form_id)
        document = await self._webhook_of(workspace_id, form_id, webhook_id)
        if request.url is not None and request.destination_id is not None:
            raise self._one_address()
        secret = signing.entered(request.secret)
        enabling = request.enabled is True
        if enabling:
            refuse_when_off()
        # The values asked for are checked here, on the copy read above (the
        # checks look up names, forms and destinations, which is not done under
        # the row lock). Whether each one is a change is decided in ``apply``, on
        # the webhook as it is stored by then: a colleague's change made
        # meanwhile is neither kept by mistake nor reported as ours.
        format_ = document.format
        moving = request.format is not None and request.format != format_
        if moving:
            if format_ != formats.LEGACY_LIST:
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "format_locked",
                    "Only a legacy list webhook can be moved to the signed format.",
                )
            format_ = formats.ENVELOPE
        moves_to: Optional[str] = None  # a destination of the workspace
        address: Optional[Tuple[str, str]] = None  # its own: (url, host)
        if request.destination_id is not None:
            if format_ != formats.ENVELOPE:
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "format_has_no_destination",
                    "Only a webhook in the signed format can use a destination.",
                )
            moves_to = request.destination_id
            await self._check_again(
                document.model_copy(update={"destination_id": moves_to}), format_
            )
        elif request.url is not None:
            address = await checked_url(
                self._limiter, request.url, workspace_id, format_
            )
        elif enabling:
            # switched on: the address is checked again, not trusted from when
            # it was saved (also when this copy says it is on: a colleague may
            # have switched it off meanwhile)
            await self._check_again(document, format_)
        if secret is not None:
            if moves_to:
                raise _uses_destination()
            if format_ not in formats.SIGNED:
                raise _not_signed()
        # for a webhook that ends up with no secret of its own (it leaves a
        # destination, or lost its own): used only then
        spare = signing.new_secret()
        fields: Optional[List[Any]] = None
        if request.fields is not None:
            if format_ != formats.ENVELOPE:
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "format_has_no_fields",
                    "This format sends every question; there is nothing to pick.",
                )
            fields = await self._checked_fields(
                await self._form_for_variables(form_id), request.fields
            )
        setting_condition = "condition" in request.model_fields_set
        condition = None
        if setting_condition:
            condition = action_conditions.checked_condition(
                await self._form_for_variables(form_id), request.condition
            )
        if request.send_context and format_ != formats.ENVELOPE:
            raise _refused(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "format_has_no_context",
                "Only a webhook in the signed format can say where a delivery "
                "comes from.",
            )
        now = self._clock()
        changed: List[str] = []
        generated: List[str] = []
        unchanged: List[FormWebhookDocument] = []

        def apply(
            stored: FormWebhookDocument,
            used: Optional[WebhookDestinationDocument],
        ) -> None:
            """``used``: the destination the stored webhook uses, as it is
            stored now (held until this commits)."""
            changed.clear()
            generated.clear()
            if (
                moves_to or address or secret
            ) and stored.destination_id != document.destination_id:
                raise _refused(
                    HTTPStatus.CONFLICT,
                    "changed_meanwhile",
                    "Someone else changed this webhook. Reload it and try again.",
                )
            if secret is not None and stored.destination_id and address is None:
                raise _uses_destination()
            had_own_secret = bool(stored.secret_sealed)
            if moving and stored.format != formats.ENVELOPE:
                if stored.format != formats.LEGACY_LIST:
                    raise _refused(
                        HTTPStatus.UNPROCESSABLE_ENTITY,
                        "format_locked",
                        "Only a legacy list webhook can be moved to the signed format.",
                    )
                stored.format = formats.ENVELOPE
                # a legacy list sent every question: so does the envelope it
                # moves to, unless the creator picks questions in the same request
                stored.all_questions = fields is None
                changed.append("format")
            leaves = bool(stored.destination_id) and (
                (moves_to is not None and moves_to != stored.destination_id)
                or address is not None
            )
            if leaves and used is not None:
                # the secrets that still count, as they are stored now
                signing.leave(stored, used, self._crypto, now)
            if moves_to is not None and moves_to != stored.destination_id:
                signing.retire(stored, now)
                stored.destination_id = moves_to
                stored.url_sealed = stored.host = ""
                changed.append("destination")
            own_secret = secret
            new_address = False
            if address is not None:
                if stored.destination_id:
                    changed.extend(["destination", "url"])
                    new_address = True
                elif not self._targets.has_url(
                    self._targets.of_own(stored), address[0]
                ):
                    changed.append("url")
                    new_address = True
                if (
                    own_secret is None
                    and stored.format in formats.SIGNED
                    and not had_own_secret
                ):
                    # it signed with the secret of a destination until now, or
                    # lost its own (docs/webhooks.md, "Going back to an older
                    # release")
                    own_secret = spare
                    generated.append(spare)
            # before the address: the secret it replaces stays bound to the host
            # it was used with
            if own_secret is not None:
                if stored.format not in formats.SIGNED:
                    raise _not_signed()
                same = (
                    not generated
                    and not stored.destination_id
                    and self._targets.has_secret(
                        self._targets.of_own(stored), own_secret
                    )
                )
                if not same:
                    signing.replace(stored, self._crypto, own_secret, now)
                    changed.append("secret")
            if new_address:
                url, host = address
                stored.destination_id = None
                stored.url_sealed = seal_url(self._crypto, workspace_id, stored.id, url)
                stored.host = host
            if fields is not None:
                if stored.format != formats.ENVELOPE:
                    raise _refused(
                        HTTPStatus.UNPROCESSABLE_ENTITY,
                        "format_has_no_fields",
                        "This format sends every question; there is nothing to pick.",
                    )
                if fields != stored.fields:
                    stored.fields = fields
                    changed.append("fields")
                if stored.all_questions:
                    # the creator picked the questions: not every one any more
                    stored.all_questions = False
                    changed.append("all_questions")
            if setting_condition and condition != stored.condition:
                stored.condition = condition
                changed.append("condition")
            if request.enabled is not None and request.enabled != stored.enabled:
                stored.enabled = request.enabled
                changed.append("enabled")
            if (
                request.send_context is not None
                and request.send_context != stored.send_context
            ):
                if request.send_context and stored.format != formats.ENVELOPE:
                    raise _refused(
                        HTTPStatus.UNPROCESSABLE_ENTITY,
                        "format_has_no_context",
                        "Only a webhook in the signed format can say where a "
                        "delivery comes from.",
                    )
                stored.send_context = request.send_context
                changed.append("send_context")
            if not changed:
                # nothing to write: answer with the webhook as it is stored
                unchanged.append(stored.model_copy(deep=True))
                raise _Unchanged()
            stored.updated_by = str(user.id)

        try:
            document = await self._change(
                workspace_id, form_id, webhook_id, apply, with_destination=True
            )
        except _Unchanged:
            return await self._dto(unchanged[0])
        if changed == ["enabled"]:
            await self._record(
                document, "enabled" if document.enabled else "disabled", user
            )
        else:
            await self._record(document, "updated", user, changed)
        return await self._answer(document, generated[0] if generated else None)

    async def rotate_secret(
        self, workspace_id: RecordId, form_id: str, webhook_id: str, user: User
    ) -> WebhookCreatedDto:
        """A new secret, shown once. The one before still counts for a while
        (``signing.OVERLAP``); ``stop_old_secrets`` ends that."""
        await self._manage(user, workspace_id, form_id)
        secret, now = signing.new_secret(), self._clock()

        def apply(stored: FormWebhookDocument) -> None:
            if stored.destination_id:
                raise _uses_destination()
            if stored.format not in formats.SIGNED:
                raise _not_signed()
            signing.replace(stored, self._crypto, secret, now)
            stored.updated_by = str(user.id)

        document = await self._change(workspace_id, form_id, webhook_id, apply)
        await self._record(document, "secret_rotated", user)
        return await self._answer(document, secret)

    async def stop_old_secrets(
        self, workspace_id: RecordId, form_id: str, webhook_id: str, user: User
    ) -> WebhookDto:
        """From now on only the secret in use counts, whatever the webhook had
        before. A destination's own are stopped in the workspace."""
        await self._manage(user, workspace_id, form_id)
        stopped: List[bool] = []

        def apply(stored: FormWebhookDocument) -> None:
            # decided on the locked row: a secret replaced a moment ago (say,
            # by a colleague) is stopped too, not kept for its 24 hours
            if not stored.previous_secrets:
                raise _Unchanged()
            stored.previous_secrets = []
            stored.updated_by = str(user.id)
            stopped.append(True)

        try:
            document = await self._change(workspace_id, form_id, webhook_id, apply)
        except _Unchanged:
            document = await self._webhook_of(workspace_id, form_id, webhook_id)
        if stopped:
            await self._record(document, "updated", user, ["previous_secrets"])
        return await self._dto(document)

    async def delete_webhook(
        self, workspace_id: RecordId, form_id: str, webhook_id: str, user: User
    ) -> None:
        await self._manage(user, workspace_id, form_id)
        document = await self._webhook_of(workspace_id, form_id, webhook_id)
        await self._webhooks.delete(workspace_id, form_id, webhook_id)
        # its pending runs are cancelled by the job (the webhook is gone); the
        # log rows stay until their 30 days are over
        await self._record(document, "deleted", user)

    # -------------------------------------------------------------- the log

    async def list_deliveries(
        self,
        workspace_id: RecordId,
        form_id: str,
        user: User,
        *,
        statuses: Optional[List[str]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> DeliveryPageDto:
        await self._staff(user, workspace_id, form_id)
        limit = max(1, min(limit, 200))
        wanted = [s for s in (statuses or []) if s in {x.value for x in LogStatus}]
        if statuses and not wanted:
            return DeliveryPageDto(items=[], total=0)
        items = await self._logs.list_for_form(
            workspace_id, form_id, statuses=wanted, limit=limit, offset=max(0, offset)
        )
        total = await self._logs.count_for_form(workspace_id, form_id, wanted)
        targets = await self._targets.of_all(
            await self._webhooks.list_for_form(workspace_id, form_id)
        )
        hosts = {webhook_id: target.host for webhook_id, target in targets.items()}
        return DeliveryPageDto(
            items=[_delivery_dto(d, hosts) for d in items], total=total
        )

    async def list_audit(
        self, workspace_id: RecordId, form_id: str, user: User
    ) -> List[AuditDto]:
        await self._staff(user, workspace_id, form_id)
        return [
            AuditDto(
                id=str(a.id),
                webhook_id=a.webhook_id,
                event=a.event,
                actor_id=a.actor_id,
                changed=a.changed,
                host=a.host,
                created_at=a.created_at,
            )
            for a in await self._audit.list_for_form(workspace_id, form_id)
        ]

    async def purge_expired(self) -> int:
        """The daily purge: runs older than the retention are deleted (how many
        is returned), and replaced secrets whose time is over."""
        now = self._clock()
        deleted = await self._logs.purge_before(now - LOG_RETENTION)
        dropped = await self._webhooks.drop_expired_secrets(now)
        dropped += await self._destinations.drop_expired_secrets(now)
        if dropped:
            logger.info("replaced webhook secrets dropped: {}", dropped)
        return deleted

    # ------------------------------------------------------- privacy panel

    async def destination_for(
        self, workspace_id: RecordId, form_id: str
    ) -> Optional[Dict[str, List[str]]]:
        """What the respondent's privacy panel names: the hosts answers are
        also sent to, or None (switch off, nothing enabled). Derived from stored
        configuration, never from a request. ``form_id`` may be the form's
        custom address."""
        if not webhooks_enabled():
            return None
        association = (
            await self._workspace_forms.get_workspace_form_with_custom_slug_form_id(
                workspace_id=workspace_id, custom_url=form_id
            )
        )
        if association is None:
            return None
        enabled = [
            hook
            for hook in await self._webhooks.list_for_form(
                workspace_id, association.form_id
            )
            if hook.enabled
        ]
        targets = await self._targets.of_all(enabled)
        # each host once, in the order of the webhooks
        hosts = list(dict.fromkeys(target.host for target in targets.values()))
        return {"hosts": hosts} if hosts else None

    # ------------------------------------------------------------ test event

    async def send_test(
        self, workspace_id: RecordId, form_id: str, webhook_id: str, user: User
    ) -> DeliveryDto:
        """A real, signed delivery of made-up data for the mapped questions, so
        an admin can see the receiver work. Rate limited per workspace."""
        await self._manage(user, workspace_id, form_id)
        refuse_when_off()
        document = await self._webhook_of(workspace_id, form_id, webhook_id)
        # one webhook cannot use up the workspace's budget, nor can one workspace
        # send without bound through many webhooks
        await rate_limit(
            self._limiter,
            TEST_SCOPE,
            f"{workspace_id}:{document.id}",
            TEST_PER_WINDOW,
            TEST_WINDOW_SECONDS,
            "Too many test events; try again later.",
        )
        await rate_limit(
            self._limiter,
            TEST_SCOPE,
            workspace_id,
            TEST_WORKSPACE_PER_WINDOW,
            TEST_WINDOW_SECONDS,
            "Too many test events; try again later.",
        )
        target = await self._target_of(document)
        log = await self._logs.create(
            ActionLogDocument(
                workspace_id=workspace_id,
                form_id=str(form_id),
                action_id=str(document.id),
                event=payload.EVENT_TEST,
                host=target.host,
            )
        )
        await self._queue(log)
        return _delivery_dto(log, {})

    # -------------------------------------------------------- on submission

    async def _queue(self, log: ActionLogDocument) -> bool:
        try:
            await self._defer(str(log.id))
            return True
        except Exception as error:  # noqa: BLE001 - never fail a request over the queue
            logger.error(
                "could not queue webhook delivery {} ({})",
                log.id,
                type(error).__name__,
            )
            return False

    async def queue_for_submission(
        self,
        workspace_id: RecordId,
        form_id: str,
        response_id: str,
        *,
        form: Any = None,
        answers: Optional[Dict[str, Any]] = None,
        executor_handled: Any = (),
    ) -> List[str]:
        """Called after a response is stored. ``executor_handled``: the ids of the
        form actions the executor was given a run for in this submission's own
        snapshot (``marks.executor_sources``): a webhook that replaced one of
        them (``source_action_id``) is skipped for this submission, which would
        otherwise be delivered twice if the move of the action landed in between.
        Writes one log row per enabled
        webhook whose condition holds on ``answers`` (the submitted answers,
        read in memory and not kept) and queues a job for each; a condition
        that does not hold writes a ``cancelled`` row with its code and no job.
        Calls nothing external and never raises (the respondent's submission
        does not depend on it). Returns the log ids."""
        queued: List[str] = []
        try:
            if not webhooks_enabled():
                return queued
            hooks = await self._webhooks.list_for_form(workspace_id, form_id)
            targets = await self._targets.of_all(hooks)
            for hook in hooks:
                if not hook.enabled:
                    continue
                if hook.created_via and hook.source_action_id in executor_handled:
                    continue
                # without a target the row says so once it runs (``_attempt``)
                target = targets.get(str(hook.id))
                host = target.host if target else None
                runs, code = action_conditions.conditions_hold(
                    hook.condition, form, answers or {}
                )
                if not runs:
                    await self._logs.create_if_absent(
                        ActionLogDocument(
                            workspace_id=workspace_id,
                            form_id=str(form_id),
                            action_id=str(hook.id),
                            event=payload.EVENT_SUBMISSION,
                            response_id=str(response_id),
                            host=host,
                            status=LogStatus.CANCELLED,
                            last_error_code=code,
                            finished_at=self._clock(),
                        )
                    )
                    continue
                log = await self._logs.create_if_absent(
                    ActionLogDocument(
                        workspace_id=workspace_id,
                        form_id=str(form_id),
                        action_id=str(hook.id),
                        event=payload.EVENT_SUBMISSION,
                        response_id=str(response_id),
                        host=host,
                    )
                )
                if log is None:
                    continue
                await self._queue(log)
                queued.append(str(log.id))
        except Exception as error:  # noqa: BLE001
            logger.error(
                "webhooks not queued: workspace={} form={} response={} ({})",
                workspace_id,
                form_id,
                response_id,
                type(error).__name__,
            )
        return queued

    # ------------------------------------------------------------- the job

    async def run_delivery(self, log_id: str, *, job_attempt: int = 0) -> Outcome:
        """One attempt at one delivery (the ``deliver_webhook`` job). The
        attempt number is the log row's own count (``job_attempt``, how many
        attempts the job had, is only a hint and is not trusted); the
        ``MAX_ATTEMPTS``-th fails the delivery instead of retrying."""
        if not webhooks_enabled():
            # nothing leaves while the switch is off; a delivery that was
            # waiting for a retry goes back to pending (attempts kept), so the
            # sweep queues it once the switch is on again
            parked = await self._logs.get(log_id)
            if parked is not None and parked.status is LogStatus.RETRYING:
                parked.status = LogStatus.PENDING
                parked.next_attempt_at = None
                await self._logs.save_existing(parked)
            return Outcome("skipped")
        log = await self._logs.claim(log_id, _OPEN_STATES, now=self._clock())
        if log is None:
            return Outcome("skipped")
        # the row, not the job, counts attempts: a job queued afresh after the
        # switch was turned off, or by the sweep, starts at 0 and must not give
        # a delivery more than MAX_ATTEMPTS
        job_attempt = log.attempts - 1
        final = log.attempts >= MAX_ATTEMPTS
        try:
            return await self._attempt(log, job_attempt)
        except client.SendFailed as failed:
            return await self._settle(
                log,
                failed.code,
                failed.http_status,
                sender.duration_of(failed),
                job_attempt,
                final,
                failed.retry_after,
                permanent=failed.permanent,
            )
        except Exception as error:  # noqa: BLE001 - record, then retry or give up
            logger.error(
                "webhook attempt crashed: delivery={} ({})",
                log.id,
                type(error).__name__,
            )
            return await self._settle(
                log, "internal_error", None, None, job_attempt, final, None
            )

    async def _settle(
        self,
        log: ActionLogDocument,
        code: str,
        http_status: Optional[int],
        duration_ms: Optional[int],
        job_attempt: int,
        final: bool,
        retry_after: Optional[int],
        permanent: bool = False,
    ) -> Outcome:
        log.last_error_code = code
        log.last_http_status = http_status
        log.last_duration_ms = duration_ms
        if permanent or final:
            log.status = LogStatus.FAILED
            log.next_attempt_at = None
            log.finished_at = self._clock()
            await self._logs.save_existing(log)
            logger.warning(
                "webhook failed: delivery={} code={} http={} attempts={}",
                log.id,
                code,
                http_status,
                log.attempts,
            )
            return Outcome("failed")
        wait = max(backoff_seconds(job_attempt), retry_after or 0)
        log.status = LogStatus.RETRYING
        log.next_attempt_at = self._clock() + dt.timedelta(seconds=wait)
        await self._logs.save_existing(log)
        logger.info(
            "webhook will retry: delivery={} code={} http={} attempt={} in={}s",
            log.id,
            code,
            http_status,
            log.attempts,
            wait,
        )
        return Outcome("retrying", retry_after=retry_after, retry=True)

    async def _cancel(self, log: ActionLogDocument, code: str) -> Outcome:
        log.status = LogStatus.CANCELLED
        log.last_error_code = code
        log.next_attempt_at = None
        log.finished_at = self._clock()
        await self._logs.save_existing(log)
        logger.info("webhook cancelled: delivery={} code={}", log.id, code)
        return Outcome("cancelled")

    async def _hook_for(self, log: ActionLogDocument) -> Optional[FormWebhookDocument]:
        hook = await self._webhooks.get(log.workspace_id, log.form_id, log.action_id)
        if hook is None:
            return None
        # a test goes to a webhook that is still switched off; a submission
        # does not
        if not hook.enabled and log.event != payload.EVENT_TEST:
            return None
        return hook

    async def _attempt(self, log: ActionLogDocument, job_attempt: int) -> Outcome:
        hook = await self._hook_for(log)
        if hook is None:
            return await self._cancel(log, "disabled")
        target = await self._targets.of(hook)
        if target is None or target.host != log.host:
            return await self._cancel(log, "destination_changed")
        # what cannot be sent at all fails before any answer is opened
        self._opened(target, hook.format)
        response_id: Optional[str] = None
        submitted_at: Optional[str] = None
        source: Optional[str] = None
        if log.event == payload.EVENT_TEST:
            form = await self._forms.get_latest_version_of_form(
                RecordId(str(log.form_id))
            ) or await self._forms.get_form_document_by_id(str(log.form_id))
            version = getattr(form, "version", None)
            answers, hidden_fields = {}, None
        else:
            response = await self._responses.workspace_response(
                log.workspace_id, str(log.response_id)
            )
            if response is None or str(response.form_id) != str(log.form_id):
                # erasure wins over a late send: the submission is gone, so is
                # the row
                await self._logs.delete_by_response_id(
                    log.workspace_id, log.form_id, str(log.response_id)
                )
                logger.info("webhook dropped, response gone: delivery={}", log.id)
                return Outcome("gone")
            form = await self._form_of_response(response)
            # the version of the form loaded, which is the latest one when the
            # version the response was given on is gone: the context names the
            # questions of that form, so it names its version too
            version = getattr(form, "version", None)
            # the only place answers are decrypted: in memory, for this attempt
            answers, hidden_fields = self._open_answers(log.workspace_id, response)
            response_id = str(response.response_id)
            # a response an API key made says so; the key itself never leaves
            source = "api" if getattr(response, "submission_source", None) else None
            created = getattr(response, "created_at", None)
            submitted_at = (
                created.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                if created
                else None
            )
        if hook.format == formats.ENVELOPE:
            mapping = (
                all_questions_mapping(form)
                if hook.all_questions
                else [(f.source, f.key) for f in hook.fields]
            )
            if log.event == payload.EVENT_TEST:
                data = payload.sample_data(form, mapping)
            else:
                loop = asyncio.get_running_loop()
                data = await loop.run_in_executor(
                    None,
                    lambda: payload.build_data(form, mapping, answers, hidden_fields),
                )
            body = payload.serialize(
                event=log.event,
                delivery_id=str(log.id),
                form_id=str(log.form_id),
                response_id=response_id,
                submitted_at=submitted_at,
                data=data,
                source=source,
                # only for a webhook whose receiver asked for it: a body with
                # more fields could be refused by one that checks a strict schema
                context=(
                    await self._context.of(hook, form, version, mapping)
                    if hook.send_context
                    else None
                ),
            )
            del data
        else:
            workspace_name = await self._workspace_name(hook)
            loop = asyncio.get_running_loop()
            body = await loop.run_in_executor(
                None,
                lambda: formats.build(
                    hook.format,
                    formats.form_view(form),
                    formats.response_view(response_id, answers),
                    workspace_name=workspace_name,
                    client_url=settings.api_settings.CLIENT_URL,
                ),
            )
        del answers, hidden_fields
        sent = await self._send(log, hook, body)
        if isinstance(sent, Outcome):
            return sent
        log.status = LogStatus.DELIVERED
        log.finished_at = self._clock()
        log.last_error_code = None
        log.last_http_status = sent.http_status
        log.last_duration_ms = sent.duration_ms
        log.next_attempt_at = None
        await self._logs.save_existing(log)
        logger.info(
            "webhook delivered: delivery={} http={} ms={} attempts={}",
            log.id,
            sent.http_status,
            sent.duration_ms,
            log.attempts,
        )
        return Outcome("delivered")

    async def _post(
        self, log: ActionLogDocument, url: str, secret: Optional[str], body: bytes
    ) -> sender.Sent:
        return await sender.post(
            url,
            secret,
            body,
            delivery_id=str(log.id),
            event=log.event,
            timestamp=int(self._clock().timestamp()),
        )

    def _opened(self, target: Target, format_: str) -> Tuple[str, Optional[str]]:
        """The address and the secret in use (None: the format has no
        signature), or the failure that ends a delivery it cannot be sent to."""
        secret: Optional[str] = None
        if format_ in formats.SIGNED:
            try:
                secret = self._targets.secret(target)
            except SecretUnreadable:
                secret = None
            if not secret:
                raise client.SendFailed("secret_unreadable", permanent=True)
        try:
            url = self._targets.url(target)
        except SecretUnreadable:
            raise client.SendFailed("url_unreadable", permanent=True)
        try:
            # the message shape of Slack and Discord goes to their own hosts
            # only, whatever was stored
            guard.check_chat_destination(format_, url)
        except guard.DestinationRefused as refused:
            raise client.SendFailed(refused.code, permanent=True)
        return url, secret

    async def _send(
        self, log: ActionLogDocument, hook: FormWebhookDocument, body: bytes
    ) -> Union[sender.Sent, Outcome]:
        """Send the delivery, signed with the secret in use. A receiver that
        refuses the signature (401, 403) perhaps does not know that one yet: the
        same delivery (id and body) is sent again signed with each secret that
        was replaced lately, newest first, until one is accepted. After any
        refusal, an address saved meanwhile is still asked. The first refusal
        stands when none is.

        Where to and with which secret is looked up right before each request:
        while the body was built, or the receiver took its time to answer, the
        submission may have been erased, the webhook (``hook``, as the body was
        built for it) switched off or changed, or a secret replaced or stopped."""
        refusal: Optional[client.SendFailed] = None
        old_secrets = False  # the last refusal was of the signature
        tried = set()
        started = self._clock()
        for _ in range(MAX_REQUESTS):
            if refusal and self._clock() - started > SEND_AGAIN_WITHIN:
                break
            target = await self._still_wanted(log, hook, refusal)
            if isinstance(target, Outcome):
                return target
            url, in_use = self._opened(target, hook.format)
            secret = in_use
            if (url, secret) in tried:
                if not old_secrets:
                    # refused for another reason: only an address saved
                    # meanwhile is asked, not this one again
                    break
                replaced = self._targets.previous_secrets(target)
                left = [s for s in replaced if (url, s) not in tried]
                if not left:
                    break
                secret = left[0]
            tried.add((url, secret))
            try:
                sent = await self._post(log, url, secret, body)
            except client.SendFailed as failed:
                # no answer, a 5xx: tried again later, as after any attempt
                if not _refusal(failed):
                    raise
                refusal = refusal or failed
                old_secrets = _signature_refused(failed)
                continue
            if secret != in_use:
                log.previous_secret_used = True
                logger.info(
                    "webhook accepted with a replaced secret: delivery={}", log.id
                )
            return sent
        raise refusal

    async def _workspace_name(self, hook: FormWebhookDocument) -> str:
        """The workspace's name, for the link of a Slack or a Discord message."""
        workspace = (
            await self._workspaces.find_by_id(hook.workspace_id)
            if self._workspaces is not None
            else None
        )
        if workspace is None:
            raise client.SendFailed("config_invalid", permanent=True)
        return workspace.workspace_name

    async def _still_wanted(
        self,
        log: ActionLogDocument,
        built_for: FormWebhookDocument,
        refusal: Optional[client.SendFailed],
    ) -> Union[Target, Outcome]:
        """Right before a send: where it goes when it may go on, else the
        outcome that stops it: the row, the submission (a deletion during the
        attempt stops the send) and the webhook (still there, still on for a
        submission) all exist. A delivery that was sent already and met a
        ``refusal`` is not cancelled: the refusal stands. When the webhook sends
        something else by now than the body holds, the next attempt builds
        another: its address may never have been meant to get this one."""
        if await self._logs.get(log.id) is None:
            return Outcome("gone")
        if log.event != payload.EVENT_TEST:
            response = await self._responses.workspace_response(
                log.workspace_id, str(log.response_id)
            )
            if response is None or str(response.form_id) != str(log.form_id):
                await self._logs.delete_by_response_id(
                    log.workspace_id, log.form_id, str(log.response_id)
                )
                return Outcome("gone")
        hook = await self._hook_for(log)
        target = None if hook is None else await self._targets.of(hook)
        if target is None or target.host != log.host:
            if refusal is not None:
                raise refusal
            return await self._cancel(
                log, "disabled" if hook is None else "destination_changed"
            )
        if _content(hook) != _content(built_for):
            raise client.SendFailed("webhook_changed", permanent=False)
        return target

    @staticmethod
    def _open_answers(workspace_id, response):
        """``(answers, hidden fields)`` decrypted with the key the answers were
        stored under. A value that does not decrypt is a permanent failure
        (``answers_unreadable``), never an empty body sent on."""
        import json

        from common.services.crypto_service import UnreadableCiphertext, crypto_service

        def open_value(value):
            if value is None:
                return None
            if isinstance(value, (bytes, str)):
                try:
                    return json.loads(
                        crypto_service.decrypt(
                            workspace_id=workspace_id,
                            form_id=response.form_id,
                            data=value,
                        )
                    )
                except (UnreadableCiphertext, ValueError):
                    raise client.SendFailed("answers_unreadable", permanent=True)
            return value

        answers = open_value(response.answers)
        hidden = open_value(response.hidden_fields)
        return (
            answers if isinstance(answers, dict) else {},
            hidden if isinstance(hidden, dict) else None,
        )

    async def _form_of_response(self, response):
        version = getattr(response, "form_version", None)
        form = None
        if version:
            form = await self._forms.get_form_by_by_version(response.form_id, version)
        return (
            form
            or await self._forms.get_latest_version_of_form(response.form_id)
            or await self._forms.get_form_document_by_id(str(response.form_id))
        )

    # ---------------------------------------------------------------- sweeps

    async def redefer_pending(self) -> Dict[str, int]:
        """Queue again the runs whose job never got queued (a crash or queue
        trouble between the row and the job) and rescue ones whose worker died
        mid-attempt. Does nothing while the switch is off."""
        if not webhooks_enabled():
            return {"queued": 0, "rescued": 0}
        now = self._clock()
        queued = 0
        for log in await self._logs.list_pending_before(now - REDEFER_AFTER, SWEEP_BATCH):
            queued += 1 if await self._queue(log) else 0
        rescued = 0
        stuck = (
            (LogStatus.IN_PROGRESS, now - STUCK_AFTER),
            # a retry whose job vanished: well past its time and never picked up
            (
                LogStatus.RETRYING,
                now - STUCK_AFTER - dt.timedelta(seconds=backoff_seconds(MAX_ATTEMPTS)),
            ),
        )
        for status, before in stuck:
            for log in await self._logs.list_stuck(status, before, SWEEP_BATCH):
                log.status = LogStatus.PENDING
                if await self._logs.save_existing(log):
                    rescued += 1 if await self._queue(log) else 0
        return {"queued": queued, "rescued": rescued}

    # --------------------------------------------------------- deletion hooks

    async def delete_for_form(self, workspace_id: RecordId, form_id: str) -> None:
        await self._webhooks.delete_for_form(workspace_id, form_id)
        await self._logs.delete_for_form(workspace_id, form_id)
        await self._audit.delete_for_form(workspace_id, form_id)

    async def delete_for_forms(self, form_ids: List[str]) -> None:
        await self._webhooks.delete_by_form_ids(form_ids)
        await self._logs.delete_by_form_ids(form_ids)
        await self._audit.delete_by_form_ids(form_ids)

    async def delete_for_workspaces(self, workspace_ids: List[RecordId]) -> None:
        await self._webhooks.delete_by_workspace_ids(workspace_ids)
        await self._destinations.delete_by_workspace_ids(workspace_ids)
        await self._logs.delete_by_workspace_ids(workspace_ids)
        await self._audit.delete_by_workspace_ids(workspace_ids)
