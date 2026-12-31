"""Where a webhook sends and what signs it: its own address and secret, or those
of the workspace destination it uses (``services/webhooks/destinations.py``).

This is the one place that decides which of the two it is. A webhook that uses a
destination stores the destination's id and nothing else of it, so a change of
the destination's address or secret holds for every form at once: their lists,
the respondents' privacy panels and every delivery that is still to be sent.
(One that leaves a destination takes its secrets along for 24 hours, as
secrets it had before: ``signing.leave``.)

A destination is looked up by workspace **and** id, so a webhook can never use
one of another workspace. One that is not there gives no target: nothing is
sent to it and no host is named for it.
"""

from __future__ import annotations

import datetime as dt
import hmac
from dataclasses import dataclass, replace
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from common.clock import utcnow
from common.records import RecordId
from loguru import logger

from backend.app.schemas.webhook import (
    FormWebhookDocument,
    WebhookDestinationDocument,
)
from backend.app.services.registration.secrets import SecretUnreadable, unseal
from backend.app.services.webhooks import signing
from backend.app.services.webhooks.sealing import unseal_url


@dataclass(frozen=True)
class Target:
    """The address and the secrets stay sealed until they are opened to send (or
    to edit); ``owner_id`` is the id their envelopes name: the destination's, or
    the webhook's own."""

    workspace_id: RecordId
    owner_id: str
    host: str
    url_sealed: str
    secret_sealed: Optional[str]
    secret_set_at: Optional[dt.datetime]
    # the replaced secrets that still count for this host, the destination's
    # before the webhook's own, each newest first: (owner id, sealed)
    previous: Tuple[Tuple[str, str], ...]
    # set when it comes from a workspace destination
    destination_id: Optional[str] = None
    destination_name: Optional[str] = None


def _previous(holder: signing.Holder, host: str, now: dt.datetime):
    return tuple(
        (str(holder.id), replaced.sealed)
        for replaced in signing.still_valid(holder, host, now)
    )


def _of_webhook(hook: FormWebhookDocument, now: dt.datetime) -> Target:
    return Target(
        workspace_id=hook.workspace_id,
        owner_id=str(hook.id),
        host=hook.host,
        url_sealed=hook.url_sealed,
        secret_sealed=hook.secret_sealed,
        secret_set_at=hook.secret_set_at,
        previous=_previous(hook, hook.host, now),
    )


def _of_destination(
    destination: WebhookDestinationDocument, now: dt.datetime
) -> Target:
    return Target(
        workspace_id=destination.workspace_id,
        owner_id=str(destination.id),
        host=destination.host,
        url_sealed=destination.url_sealed,
        secret_sealed=destination.secret_sealed,
        secret_set_at=destination.secret_set_at,
        previous=_previous(destination, destination.host, now),
        destination_id=str(destination.id),
        destination_name=destination.name,
    )


class WebhookTargets:
    def __init__(
        self, destination_repo, crypto, clock: Callable[[], dt.datetime] = utcnow
    ):
        self._destinations = destination_repo
        self._crypto = crypto
        self._clock = clock

    def of_destination(self, destination: WebhookDestinationDocument) -> Target:
        return _of_destination(destination, self._clock())

    def of_own(self, hook: FormWebhookDocument) -> Target:
        """The webhook's own address and secret, not a destination's: for a
        change under the webhook's row lock, which looks up nothing else."""
        return _of_webhook(hook, self._clock())

    async def of(self, hook: FormWebhookDocument) -> Optional[Target]:
        """The webhook's target, or None when its destination is not there."""
        return (await self.of_all([hook])).get(str(hook.id))

    async def of_all(self, hooks: Iterable[FormWebhookDocument]) -> Dict[str, Target]:
        """webhook id -> target, for webhooks of one workspace (one query at
        most); one whose destination is not there is left out."""
        hooks = list(hooks)
        wanted = {hook.destination_id for hook in hooks if hook.destination_id}
        found = (
            await self._destinations.get_many(hooks[0].workspace_id, wanted)
            if wanted
            else {}
        )
        now = self._clock()
        targets: Dict[str, Target] = {}
        for hook in hooks:
            if not hook.destination_id:
                targets[str(hook.id)] = _of_webhook(hook, now)
            elif hook.destination_id in found:
                target = _of_destination(found[hook.destination_id], now)
                # a webhook that moved here lately: the receiver may still know
                # it by the secret it had of its own
                own = _previous(hook, target.host, now)
                targets[str(hook.id)] = replace(target, previous=target.previous + own)
        return targets

    # ------------------------------------------------- opening what is sealed

    def url(self, target: Target) -> str:
        """The address (raises ``SecretUnreadable``)."""
        return unseal_url(
            self._crypto, target.workspace_id, target.owner_id, target.url_sealed
        )

    def secret(self, target: Target) -> Optional[str]:
        """The secret in use, None when there is none (raises
        ``SecretUnreadable``)."""
        return unseal(
            self._crypto, target.workspace_id, target.owner_id, target.secret_sealed
        )

    def has_url(self, target: Target, url: str) -> bool:
        """Whether that is its address already (not when it cannot be read)."""
        try:
            return self.url(target) == url
        except SecretUnreadable:
            return False

    def has_secret(self, target: Target, secret: str) -> bool:
        """Whether that is the secret in use (not when it cannot be read)."""
        try:
            in_use = self.secret(target)
        except SecretUnreadable:
            return False
        # compared in constant time, as secrets are
        return in_use is not None and hmac.compare_digest(
            in_use.encode(), secret.encode()
        )

    def previous_secrets(self, target: Target) -> List[str]:
        """The replaced secrets that still count, in the order to try them. One
        that cannot be read is skipped: the next may be the receiver's."""
        opened: List[str] = []
        for owner_id, sealed in target.previous:
            try:
                secret = unseal(self._crypto, target.workspace_id, owner_id, sealed)
            except SecretUnreadable:
                logger.warning("a replaced webhook secret is unreadable: {}", owner_id)
                continue
            if secret:
                opened.append(secret)
        return opened
