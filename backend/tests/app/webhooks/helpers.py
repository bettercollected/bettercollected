"""Builders shared by the webhook tests. Everything here is synthetic."""

import asyncio

import pytest
from common.records.codec import row_values
from sqlalchemy import delete

from backend.app.container import container
from backend.app.exceptions import HTTPException
from backend.app.models.workspace import WorkspaceFormSettings
from backend.app.schemas.webhook import FormWebhookDocument
from backend.app.services.webhooks import payload
from backend.app.services.webhooks.destinations import DestinationCreateDto
from backend.app.services.webhooks.service import FieldDto, WebhookCreateDto
from tests.app.controllers.data import testUser

URL = "https://case.example.org/hooks/intake"
# the fields of the signed body, in their order: a new one goes to the end
ENVELOPE = [
    "event", "delivery_id", "form_id", "response_id", "submitted_at", "data",
    "workspace", "form", "questions",
]


async def make_webhook(workspace, form, fields=("name", "age"), user=testUser, **overrides):
    values = dict(
        url=URL,
        fields=[FieldDto(source=f) if isinstance(f, str) else f for f in fields],
        enabled=True,
    )
    values.update(overrides)
    return await container.webhook_service().create_webhook(
        workspace.id, form.form_id, WebhookCreateDto(**values), user
    )


async def make_destination(workspace, name="Case system", user=testUser, **overrides):
    values = dict(name=name, url=URL)
    values.update(overrides)
    return await container.webhook_destination_service().create_destination(
        workspace.id, DestinationCreateDto(**values), user
    )


async def store_on_destination(workspace_id, form_id, destination_id):
    """A webhook of the form that uses the destination, stored as it is."""
    return await container.form_webhook_repo().save(
        FormWebhookDocument(
            workspace_id=workspace_id,
            form_id=str(form_id),
            destination_id=str(destination_id),
            url_sealed="",
            host="",
        )
    )


async def put_in_workspace(workspace_id, *form_ids):
    """Forms the workspace has, as far as a webhook on them is concerned."""
    for form_id in form_ids:
        await container.workspace_form_repo().save_workspace_form(
            workspace_id=workspace_id,
            form_id=form_id,
            user_id="u1",
            workspace_form_settings=WorkspaceFormSettings(custom_url=form_id),
        )


async def meanwhile(repo, row_id, change, other):
    """``other()`` while ``change(stored)`` is made to a row (None: the row is
    deleted) and not committed yet. It has to wait for that: with the row as it
    was it would undo the change."""
    row = repo.row
    async with repo._session() as session, session.begin():
        stored = await repo._locked(session, row.id == str(row_id))
        if change is None:
            await session.execute(delete(row).where(row.id == str(row_id)))
        else:
            change(stored)
            await session.execute(repo._upsert_statement(row_values(stored)))
        waiting = asyncio.create_task(other())
        await asyncio.sleep(0.3)
        assert not waiting.done()
    return await asyncio.wait_for(waiting, 20)


async def refused(awaitable) -> HTTPException:
    with pytest.raises(HTTPException) as raised:
        await awaitable
    return raised.value


def code_of(error: HTTPException) -> str:
    return (
        error.content["code"] if isinstance(error.content, dict) else str(error.content)
    )


def signed_with(request, *secrets) -> bool:
    """Whether one of ``secrets`` made the signature of a request received."""
    stamp = int(request.headers["x-bettercollected-timestamp"])
    signature = request.headers["x-bettercollected-signature"]
    return any(payload.verify(s, stamp, request.body, signature) for s in secrets)


def knows(*secrets):
    """A receiver (``tls.handler``) that takes only what one of ``secrets``
    signed."""

    def answer(request):
        return (200, {}, b"ok") if signed_with(request, *secrets) else (401, {}, b"no")

    return answer


async def logs_of(form=None):
    rows = await container.action_log_repo().many()
    return [r for r in rows if form is None or r.form_id == form.form_id]


def hostnames(lines) -> set:
    """The host names that appear in log lines, parsed (not substring matched):
    every whitespace-separated token, as an address or as a bare name, lower
    case, with the punctuation a sentence puts around it removed."""
    from urllib.parse import urlsplit

    found = set()
    for line in lines:
        for token in line.split():
            token = token.strip(",.;:()[]{}'\"=").lower()
            host = urlsplit(token).hostname if "://" in token else token
            if host:
                found.add(host.rstrip("."))
    return found
