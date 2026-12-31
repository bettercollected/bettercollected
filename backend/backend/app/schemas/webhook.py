"""Stored records of form webhooks (``services/webhooks``): a form's webhooks,
the destinations a workspace keeps for them, the log of every delivery (the
action log, shared with the email actions of ``services/email_actions``) and the
audit trail of changes to a form's webhooks. None of them holds an answer, a
response body or a secret in the clear: the secret is sealed, the log keeps ids,
a status and counters, the audit trail names the fields that changed.
"""

import datetime as dt
import enum
from typing import List, Literal, Optional

from common.models.standard_form import FieldLogicCondition
from common.records import Record, RecordId
from pydantic import BaseModel, field_validator


def _utc(value: Optional[dt.datetime]) -> Optional[dt.datetime]:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value


# What a webhook's body looks like (``services/webhooks/formats.py``): the signed
# envelope, or one of the bodies the built-in actions sent before they moved
# here (a bare list of questions and answers, a Slack or a Discord message).
WebhookFormat = Literal["envelope", "legacy_list", "slack", "discord"]


class WebhookField(BaseModel):
    """One question that may leave: ``source`` in the form's variables
    namespace, ``key`` the name used in the body."""

    source: str
    key: str


class ActionCondition(BaseModel):
    """When an action (a webhook or an email action) runs: the conditions of
    the form's logic (``FieldLogicCondition``), folded with ``operator``,
    evaluated by the server on the submitted answers when the submission is
    queued (``services/action_conditions.py``). No condition: always."""

    operator: Literal["AND", "OR"] = "AND"
    conditions: List[FieldLogicCondition] = []


class PreviousSecret(BaseModel):
    """A signing secret that was replaced. Until ``until``, a delivery that the
    receiver at ``host`` refuses is sent again signed with it
    (``services/webhooks/signing.py``). Sealed exactly like the secret in use."""

    sealed: str
    # the host it was used with: it signs for no other
    host: str
    until: dt.datetime

    _tz = field_validator("until")(_utc)


class WebhookDestinationDocument(Record):
    """An address and a signing secret a workspace keeps for the webhooks of its
    forms (``services/webhooks/destinations.py``). Sealed like a webhook's own,
    in envelopes that name the workspace and this destination. A webhook that
    uses it stores its id only, so a change here holds for every form."""

    workspace_id: RecordId
    name: str
    # the folded name: a name is unique per workspace (revision 0043)
    name_key: str
    url_sealed: str
    # its host, in clear, for the lists and the respondent's privacy panel
    host: str
    secret_sealed: Optional[str] = None
    secret_set_at: Optional[dt.datetime] = None
    previous_secrets: List[PreviousSecret] = []
    created_by: Optional[str] = None
    updated_by: Optional[str] = None

    _tz = field_validator("secret_set_at")(_utc)

    class Settings:
        name = "workspace_webhook_destinations"


class FormWebhookDocument(Record):
    """A destination a workspace's admins registered for one form.
    ``url_sealed`` is the sealed address and ``secret_sealed`` the sealed signing secret (``services/registration/
    secrets.py``'s envelope, naming the workspace and this webhook); it is
    never returned by the API nor logged."""

    workspace_id: RecordId
    form_id: str
    # the workspace's destination it sends to (``WebhookDestinationDocument``).
    # It then has no address and no secret of its own: ``url_sealed`` and
    # ``host`` are empty and ``secret_sealed`` is None. They are read from the
    # destination each time they are needed (``services/webhooks/targets.py``)
    destination_id: Optional[str] = None
    # the normalised address (https, ASCII host), sealed: it can hold a token
    # (``services/webhooks/sealing.py``); never returned by the list, logged or queued
    url_sealed: str
    # its host, in clear, for the list and the respondent's privacy panel
    host: str
    enabled: bool = False
    fields: List[WebhookField] = []
    # runs only when it holds on the submitted answers (None: every submission)
    condition: Optional[ActionCondition] = None
    secret_sealed: Optional[str] = None
    secret_set_at: Optional[dt.datetime] = None
    # secrets it signed with before that still count for a while, its own (also
    # after it moved to a destination) or those of a destination it left: the
    # receiver may not know the new one yet
    previous_secrets: List[PreviousSecret] = []
    created_by: Optional[str] = None
    updated_by: Optional[str] = None
    # the body's format. ``legacy_list``, ``slack`` and ``discord`` exist for
    # built-in actions that moved here: a creator cannot choose them, and can
    # only move a ``legacy_list`` webhook to ``envelope``. Those three send
    # every question (``fields`` is not used); ``slack`` and ``discord`` have no
    # signing secret (the address is the secret)
    format: WebhookFormat = "envelope"
    # ``envelope`` only: send every question the form has now (new ones
    # included), named after their own ids, instead of the ``fields`` list. Set
    # by the move of a built-in action, cleared when the creator picks questions
    all_questions: bool = False
    # ``envelope`` only: each delivery also names the workspace, the form and
    # the questions it holds (``context.py``). Off for a webhook saved before
    # the switch existed, so its receiver gets the body it was built for; on for
    # a new one unless its creator turns it off
    send_context: bool = False
    # how the webhook came to be and from what: ``migrated_builtin`` and the id
    # of the form action it replaced; None for one a person made
    created_via: Optional[str] = None
    source_action_id: Optional[str] = None

    _tz = field_validator("secret_set_at")(_utc)

    class Settings:
        name = "form_webhooks"


class LogStatus(str, enum.Enum):
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    RETRYING = "retrying"
    DELIVERED = "delivered"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ActionType(str, enum.Enum):
    WEBHOOK = "webhook"
    EMAIL = "email"
    SHEETS = "sheets"


class ActionLogDocument(Record):
    """One run of a form action (today: one delivery of a webhook), the
    "Deliveries" view and the 30-day action log: ids, the action type, a status,
    the HTTP status, the attempt count and timings. Never an answer, a request
    body, a response body, an address or a secret; an error is one of our codes.
    The row's id is the delivery id sent to the destination (the same on every
    attempt, so a receiver can drop a repeat)."""

    workspace_id: RecordId
    form_id: str
    action_type: ActionType = ActionType.WEBHOOK
    # the webhook (or other action) this run belongs to
    action_id: str
    # ``submission`` (a stored response) or ``test`` (sample data, no response)
    event: str = "submission"
    # email actions only: ``team`` (the staff addresses) or ``respondent`` (the
    # copy to the address the respondent gave); never an address
    channel: Optional[str] = None
    # respondent copies only: the **account** (an id, never an address) whose
    # verified email the copy goes to, resolved when it is sent; None for
    # anything else and for an anonymised submission
    account_id: Optional[str] = None
    # the host this delivery was queued for (the one the respondent was shown):
    # a run whose webhook points to another host by then is cancelled
    host: Optional[str] = None
    response_id: Optional[str] = None
    status: LogStatus = LogStatus.PENDING
    attempts: int = 0
    last_error_code: Optional[str] = None
    last_http_status: Optional[int] = None
    # how long one request took, in milliseconds: the one whose answer (or error)
    # this row shows, not the whole attempt when replaced secrets were tried too
    last_duration_ms: Optional[int] = None
    # webhooks only: the receiver refused the secret in use and took one it
    # replaced, so it has not been given the new one yet
    previous_secret_used: bool = False
    first_attempt_at: Optional[dt.datetime] = None
    last_attempt_at: Optional[dt.datetime] = None
    next_attempt_at: Optional[dt.datetime] = None
    finished_at: Optional[dt.datetime] = None
    # Google Sheets runs only: how many parts of the run are done (the row of
    # answers, then one per group tab), so a retry carries on after them and
    # does not append a part twice
    steps_done: int = 0

    _tz = field_validator(
        "first_attempt_at", "last_attempt_at", "next_attempt_at", "finished_at"
    )(_utc)

    class Settings:
        name = "action_logs"


class WebhookAuditDocument(Record):
    """Who changed a form's webhooks and when: the event, the webhook's id and
    the *names* of the fields that changed (never values, addresses or
    secrets)."""

    workspace_id: RecordId
    form_id: str
    webhook_id: str
    # created | updated | enabled | disabled | secret_rotated | deleted
    event: str
    actor_id: Optional[str] = None
    changed: List[str] = []
    host: Optional[str] = None

    class Settings:
        name = "webhook_audit_entries"
