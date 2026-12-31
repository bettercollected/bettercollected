"""Where a webhook sends and what signs it: the one place that opens the stored
address and secrets of a webhook or of a workspace destination."""

from __future__ import annotations

import datetime as dt
import hmac
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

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
    to edit); ``owner_id`` is the id their envelopes name."""

    workspace_id: RecordId
    owner_id: str
    url_sealed: str
    secret_sealed: Optional[str]
    # the replaced secrets that still count for its host, newest first, sealed
    previous: Tuple[str, ...]


class WebhookTargets:
    def __init__(self, crypto, clock: Callable[[], dt.datetime] = utcnow):
        self._crypto = crypto
        self._clock = clock

    def _target(self, holder: signing.Holder) -> Target:
        return Target(
            workspace_id=holder.workspace_id,
            owner_id=str(holder.id),
            url_sealed=holder.url_sealed,
            secret_sealed=holder.secret_sealed,
            previous=tuple(
                replaced.sealed
                for replaced in signing.still_valid(holder, holder.host, self._clock())
            ),
        )

    def of(self, hook: FormWebhookDocument) -> Target:
        return self._target(hook)

    def of_destination(self, destination: WebhookDestinationDocument) -> Target:
        return self._target(destination)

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
        for sealed in target.previous:
            try:
                secret = unseal(
                    self._crypto, target.workspace_id, target.owner_id, sealed
                )
            except SecretUnreadable:
                logger.warning(
                    "a replaced webhook secret is unreadable: {}", target.owner_id
                )
                continue
            if secret:
                opened.append(secret)
        return opened
