from http import HTTPStatus
from typing import List, Optional, Union

from classy_fastapi import Routable, delete, get, patch, post
from common.ids import RecordId
from common.models.user import User
from fastapi import Depends, Query, Response

from backend.app.container import container
from backend.app.router import router
from backend.app.services.user_service import get_full_user
from backend.app.services.webhooks.destinations import (
    DestinationCreatedDto,
    DestinationCreateDto,
    DestinationDetailDto,
    DestinationDto,
    DestinationUpdateDto,
)
from backend.app.services.webhooks.service import (
    AuditDto,
    DeliveryDto,
    DeliveryPageDto,
    StatusDto,
    VariableDto,
    WebhookCreatedDto,
    WebhookCreateDto,
    WebhookDetailDto,
    WebhookDto,
    WebhookUpdateDto,
)


@router(
    prefix="/workspaces",
    tags=["Webhooks"],
    responses={
        401: {"description": "Authorization token is missing."},
        403: {"description": "The caller lacks the permission."},
    },
)
class WebhooksRouter(Routable):
    """Sending a form's submissions to an https address of the workspace's own
    (docs/webhooks.md). Owners and admins configure; whoever edits the form or
    reads the audit log sees the delivery log. A webhook has an address of its
    own or uses a destination of the workspace. A signing secret is shown once,
    by the answer that generated it: no other response carries one."""

    @get("/{workspace_id}/webhooks/status")
    async def webhooks_status(
        self, workspace_id: RecordId, user: User = Depends(get_full_user)
    ) -> StatusDto:
        from backend.app.models.enum.permission import Permission

        await container.authorization_service().authorize(
            user, Permission.FORM_READ, workspace_id
        )
        return container.webhook_service().status()

    # ------------------------------------------- the workspace's destinations

    @get("/{workspace_id}/webhooks/destinations")
    async def list_destinations(
        self, workspace_id: RecordId, user: User = Depends(get_full_user)
    ) -> List[DestinationDto]:
        """The addresses the workspace keeps for its forms' webhooks, with the
        forms that use each."""
        return await container.webhook_destination_service().list_destinations(
            workspace_id, user
        )

    @post(
        "/{workspace_id}/webhooks/destinations",
        status_code=HTTPStatus.CREATED,
        responses={
            409: {"description": "Another destination has this name (name_taken)."},
            422: {
                "description": "webhooks_off, invalid_name, invalid_url, not_https, "
                "not_allowed, unreachable, invalid_secret, too_many_destinations"
            },
        },
    )
    async def create_destination(
        self,
        workspace_id: RecordId,
        request: DestinationCreateDto,
        user: User = Depends(get_full_user),
    ) -> Union[DestinationCreatedDto, DestinationDto]:
        """The answer has the secret only when it was generated here."""
        return await container.webhook_destination_service().create_destination(
            workspace_id, request, user
        )

    @get("/{workspace_id}/webhooks/destinations/{destination_id}")
    async def get_destination(
        self,
        workspace_id: RecordId,
        destination_id: str,
        user: User = Depends(get_full_user),
    ) -> DestinationDetailDto:
        """One destination with its address (to edit it)."""
        return await container.webhook_destination_service().get_destination(
            workspace_id, destination_id, user
        )

    @patch(
        "/{workspace_id}/webhooks/destinations/{destination_id}",
        responses={
            409: {"description": "Another destination has this name (name_taken)."},
            503: {"description": "The change could not be recorded (audit_unavailable)."},
        },
    )
    async def update_destination(
        self,
        workspace_id: RecordId,
        destination_id: str,
        request: DestinationUpdateDto,
        user: User = Depends(get_full_user),
    ) -> DestinationDto:
        """A new address or secret holds for every form that uses it."""
        return await container.webhook_destination_service().update_destination(
            workspace_id, destination_id, request, user
        )

    @post("/{workspace_id}/webhooks/destinations/{destination_id}/rotate-secret")
    async def rotate_destination_secret(
        self,
        workspace_id: RecordId,
        destination_id: str,
        user: User = Depends(get_full_user),
    ) -> DestinationCreatedDto:
        """A new secret, shown once. The one before still counts for 24 hours."""
        return await container.webhook_destination_service().rotate_secret(
            workspace_id, destination_id, user
        )

    @post("/{workspace_id}/webhooks/destinations/{destination_id}/stop-old-secrets")
    async def stop_old_destination_secrets(
        self,
        workspace_id: RecordId,
        destination_id: str,
        user: User = Depends(get_full_user),
    ) -> DestinationDto:
        """From now on only the secret in use counts."""
        return await container.webhook_destination_service().stop_old_secrets(
            workspace_id, destination_id, user
        )

    @delete(
        "/{workspace_id}/webhooks/destinations/{destination_id}",
        status_code=HTTPStatus.NO_CONTENT,
        responses={
            409: {
                "description": "Forms still use it (destination_in_use); ``forms`` "
                "names them."
            }
        },
    )
    async def delete_destination(
        self,
        workspace_id: RecordId,
        destination_id: str,
        user: User = Depends(get_full_user),
    ) -> Response:
        await container.webhook_destination_service().delete_destination(
            workspace_id, destination_id, user
        )
        return Response(status_code=HTTPStatus.NO_CONTENT)

    # ------------------------------------------------------ a form's webhooks

    @get("/{workspace_id}/forms/{form_id}/webhooks")
    async def list_webhooks(
        self,
        workspace_id: RecordId,
        form_id: str,
        user: User = Depends(get_full_user),
    ) -> List[WebhookDto]:
        return await container.webhook_service().list_webhooks(
            workspace_id, form_id, user
        )

    @get("/{workspace_id}/forms/{form_id}/webhooks/variables")
    async def list_variables(
        self,
        workspace_id: RecordId,
        form_id: str,
        user: User = Depends(get_full_user),
    ) -> List[VariableDto]:
        return await container.webhook_service().list_variables(
            workspace_id, form_id, user
        )

    @post(
        "/{workspace_id}/forms/{form_id}/webhooks",
        status_code=HTTPStatus.CREATED,
        responses={
            422: {
                "description": "webhooks_off, url_or_destination, invalid_url, "
                "not_https, not_allowed, unreachable, invalid_secret, invalid_key, "
                "too_many_webhooks, ..."
            },
        },
    )
    async def create_webhook(
        self,
        workspace_id: RecordId,
        form_id: str,
        request: WebhookCreateDto,
        user: User = Depends(get_full_user),
    ) -> Union[WebhookCreatedDto, WebhookDto]:
        """With ``url``: an address and a secret of its own. With
        ``destinationId``: those of a destination of the workspace. The answer
        has the secret only when it was generated here."""
        return await container.webhook_service().create_webhook(
            workspace_id, form_id, request, user
        )

    @patch("/{workspace_id}/forms/{form_id}/webhooks/{webhook_id}")
    async def update_webhook(
        self,
        workspace_id: RecordId,
        form_id: str,
        webhook_id: str,
        request: WebhookUpdateDto,
        user: User = Depends(get_full_user),
    ) -> Union[WebhookCreatedDto, WebhookDto]:
        """The answer has a secret only when one was generated: for a webhook
        without one of its own (it leaves a destination, or lost it) that is
        given an address."""
        return await container.webhook_service().update_webhook(
            workspace_id, form_id, webhook_id, request, user
        )

    @delete(
        "/{workspace_id}/forms/{form_id}/webhooks/{webhook_id}",
        status_code=HTTPStatus.NO_CONTENT,
    )
    async def delete_webhook(
        self,
        workspace_id: RecordId,
        form_id: str,
        webhook_id: str,
        user: User = Depends(get_full_user),
    ) -> Response:
        await container.webhook_service().delete_webhook(
            workspace_id, form_id, webhook_id, user
        )
        return Response(status_code=HTTPStatus.NO_CONTENT)

    @post("/{workspace_id}/forms/{form_id}/webhooks/{webhook_id}/rotate-secret")
    async def rotate_secret(
        self,
        workspace_id: RecordId,
        form_id: str,
        webhook_id: str,
        user: User = Depends(get_full_user),
    ) -> WebhookCreatedDto:
        return await container.webhook_service().rotate_secret(
            workspace_id, form_id, webhook_id, user
        )

    @post("/{workspace_id}/forms/{form_id}/webhooks/{webhook_id}/stop-old-secrets")
    async def stop_old_secrets(
        self,
        workspace_id: RecordId,
        form_id: str,
        webhook_id: str,
        user: User = Depends(get_full_user),
    ) -> WebhookDto:
        """After a rotation the secret before it still counts for 24 hours: end
        that now."""
        return await container.webhook_service().stop_old_secrets(
            workspace_id, form_id, webhook_id, user
        )

    @post(
        "/{workspace_id}/forms/{form_id}/webhooks/{webhook_id}/test",
        responses={429: {"description": "Too many test events (rate_limited)."}},
    )
    async def send_test(
        self,
        workspace_id: RecordId,
        form_id: str,
        webhook_id: str,
        user: User = Depends(get_full_user),
    ) -> DeliveryDto:
        """Queue a real, signed delivery of made-up data for the mapped
        questions; its outcome shows in the deliveries."""
        return await container.webhook_service().send_test(
            workspace_id, form_id, webhook_id, user
        )

    @get("/{workspace_id}/forms/{form_id}/webhooks/deliveries")
    async def list_deliveries(
        self,
        workspace_id: RecordId,
        form_id: str,
        status: Optional[List[str]] = Query(None),
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        user: User = Depends(get_full_user),
    ) -> DeliveryPageDto:
        return await container.webhook_service().list_deliveries(
            workspace_id, form_id, user, statuses=status, limit=limit, offset=offset
        )

    @get("/{workspace_id}/forms/{form_id}/webhooks/audit")
    async def list_audit(
        self,
        workspace_id: RecordId,
        form_id: str,
        user: User = Depends(get_full_user),
    ) -> List[AuditDto]:
        return await container.webhook_service().list_audit(
            workspace_id, form_id, user
        )

    @get("/{workspace_id}/forms/{form_id}/webhooks/{webhook_id}/detail")
    async def get_webhook(
        self,
        workspace_id: RecordId,
        form_id: str,
        webhook_id: str,
        user: User = Depends(get_full_user),
    ) -> WebhookDetailDto:
        """The owner-facing view of one webhook, with its address (to edit it)."""
        return await container.webhook_service().get_webhook(
            workspace_id, form_id, webhook_id, user
        )
