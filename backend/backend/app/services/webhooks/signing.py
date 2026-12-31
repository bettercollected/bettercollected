"""The signing secret of a webhook or of a workspace destination: generated or
entered, and replaced without cutting off its receiver.

For 24 hours after a change both secrets count. A delivery is signed with the
new one; when the receiver refuses it, the job sends it again signed with the
one before (``WebhookService._send``), so nothing is lost while the receiver
is being given the new secret. A secret that leaked is stopped at once by
emptying ``previous_secrets``.

A replaced secret signs for the host it was used with and for no other: a
receiver somewhere else never had it.
"""

from __future__ import annotations

import datetime as dt
import re
import secrets as token
from http import HTTPStatus
from typing import Dict, List, Optional, Tuple, Union

from backend.app.schemas.webhook import (
    FormWebhookDocument,
    PreviousSecret,
    WebhookDestinationDocument,
)
from backend.app.services.registration.secrets import SecretUnreadable, seal, unseal
from backend.app.services.webhooks.checks import refused

SECRET_PREFIX = "whsec_"
# how long a replaced secret still counts
OVERLAP = dt.timedelta(hours=24)
# how many are kept: more than one, so replacing a secret that was lost before
# the receiver had it does not cut the receiver off
MAX_PREVIOUS = 3
# an entered secret is visible ASCII: both sides then sign with the same bytes
_ENTERED = re.compile(r"[\x21-\x7e]{24,256}")
# and not trivially guessable: with one captured delivery and its signature, a
# secret such as "aaaa..." or "passwordpassword..." is found offline and lets
# anyone sign deliveries. Random keys (hex, base64, a generated one) pass easily.
_MIN_DISTINCT = 8


def _weak(secret: str) -> bool:
    """Too few different characters, or one shorter piece repeated."""
    if len(set(secret)) < _MIN_DISTINCT:
        return True
    # a piece at most half as long, said over and over (the last time perhaps
    # cut short): "passwordpasswordpassw" has period 8
    return any(
        secret[period:] == secret[:-period] for period in range(1, len(secret) // 2 + 1)
    )

Holder = Union[FormWebhookDocument, WebhookDestinationDocument]


def new_secret() -> str:
    return SECRET_PREFIX + token.token_urlsafe(32)


def entered(secret: Optional[str]) -> Optional[str]:
    """The secret a person typed, None when they left it empty. Checked here and
    not by the request model, whose error would name the value."""
    if not secret:
        return None
    if not _ENTERED.fullmatch(secret) or _weak(secret):
        raise refused(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            "invalid_secret",
            "A secret has 24 to 256 letters, digits or symbols, without spaces, "
            "with at least 8 different characters and no part repeated over and over.",
        )
    return secret


def retire(holder: Holder, now: dt.datetime) -> None:
    """Take the secret in use out of use: it still counts for ``OVERLAP``."""
    kept = [p for p in holder.previous_secrets if p.until > now]
    if holder.secret_sealed:
        kept.insert(
            0,
            PreviousSecret(
                sealed=holder.secret_sealed, host=holder.host, until=now + OVERLAP
            ),
        )
    holder.previous_secrets = kept[:MAX_PREVIOUS]
    holder.secret_sealed = None
    holder.secret_set_at = None


def replace(holder: Holder, crypto, secret: str, now: dt.datetime) -> None:
    """Give it ``secret``; the one it had still counts for ``OVERLAP``. When the
    address changes too, call this first: the old secret belongs to the old one."""
    retire(holder, now)
    holder.secret_sealed = seal(crypto, holder.workspace_id, holder.id, secret)
    holder.secret_set_at = now


def leave(
    holder: FormWebhookDocument,
    destination: WebhookDestinationDocument,
    crypto,
    now: dt.datetime,
) -> None:
    """``holder`` stops using ``destination``. Its receiver knows no other secret
    yet, so what signs there now still counts for ``OVERLAP`` here too, and what
    was replaced there lately for as long as it does there. They join the ones the
    webhook itself had before: the last ``MAX_PREVIOUS`` of all are kept, one that
    was in use twice only once. Each is sealed again, for the webhook (an envelope
    names whose it is); one that cannot be read stays behind. Call this before the
    webhook gets a secret of its own."""
    left = destination.model_copy()
    retire(left, now)
    replaced = [(left, p) for p in left.previous_secrets]
    replaced += [(holder, p) for p in holder.previous_secrets if p.until > now]
    replaced.sort(key=lambda owned: owned[1].until, reverse=True)
    kept: Dict[Tuple[Optional[str], str], PreviousSecret] = {}
    for owner, previous in replaced:
        try:
            secret = unseal(crypto, owner.workspace_id, owner.id, previous.sealed)
        except SecretUnreadable:
            continue
        if (secret, previous.host) not in kept:
            sealed = seal(crypto, holder.workspace_id, holder.id, secret)
            kept[secret, previous.host] = previous.model_copy(update={"sealed": sealed})
    holder.previous_secrets = list(kept.values())[:MAX_PREVIOUS]


def still_valid(holder: Holder, host: str, now: dt.datetime) -> List[PreviousSecret]:
    """Its replaced secrets that still sign for ``host``, newest first."""
    return [p for p in holder.previous_secrets if p.until > now and p.host == host]


def valid_until(holder: Holder, host: str, now: dt.datetime) -> Optional[dt.datetime]:
    """Until when a replaced secret still counts, None when only the one in use
    does."""
    return max((p.until for p in still_valid(holder, host, now)), default=None)
