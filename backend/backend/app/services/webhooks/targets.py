"""Where a webhook sends and what signs it: the one place that opens a webhook's
stored address and secret."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from common.records import RecordId

from backend.app.schemas.webhook import FormWebhookDocument
from backend.app.services.registration.secrets import SecretUnreadable, unseal
from backend.app.services.webhooks.sealing import unseal_url


@dataclass(frozen=True)
class Target:
    """The address and the secret stay sealed until they are opened to send (or
    to edit); ``owner_id`` is the id their envelopes name."""

    workspace_id: RecordId
    owner_id: str
    url_sealed: str
    secret_sealed: Optional[str]


class WebhookTargets:
    def __init__(self, crypto):
        self._crypto = crypto

    def of(self, hook: FormWebhookDocument) -> Target:
        return Target(
            workspace_id=hook.workspace_id,
            owner_id=str(hook.id),
            url_sealed=hook.url_sealed,
            secret_sealed=hook.secret_sealed,
        )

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
