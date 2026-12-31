"""The signing secret of a form's webhook, when it is replaced while someone else
edits or deletes the webhook."""

from types import SimpleNamespace

import pytest

from backend.app.container import container
from backend.app.services.webhooks.service import WebhookUpdateDto
from tests.app.controllers.data import testUser
from tests.app.registration.helpers import publish
from tests.app.webhooks.helpers import make_webhook, meanwhile, refused

pytestmark = pytest.mark.asyncio


@pytest.fixture()
async def world(workspace, public_dns, webhooks_on):
    form = await publish(workspace)
    hook = await make_webhook(workspace, form, ["name"])
    return SimpleNamespace(workspace=workspace, form=form, hook=hook)


def service():
    return container.webhook_service()


async def rotate(world) -> str:
    rotated = await service().rotate_secret(
        world.workspace.id, world.form.form_id, world.hook.id, testUser
    )
    return rotated.secret


async def update(world, **values):
    return await service().update_webhook(
        world.workspace.id,
        world.form.form_id,
        world.hook.id,
        WebhookUpdateDto(**values),
        testUser,
    )


async def stored(world):
    return await container.form_webhook_repo().get(
        world.workspace.id, world.form.form_id, world.hook.id
    )


async def test_an_edit_saved_during_a_rotation_does_not_bring_the_old_secret_back(
    world, monkeypatch
):
    """The edit read the webhook first and is written last."""
    checked = service()._checked_fields
    made = []

    async def rotated_meanwhile(*args):
        made.append(await rotate(world))
        return await checked(*args)

    monkeypatch.setattr(service(), "_checked_fields", rotated_meanwhile)
    await update(world, fields=[{"source": "age"}])
    row = await stored(world)
    assert [f.key for f in row.fields] == ["age"]
    assert service()._targets.secret(service()._targets.of(row)) == made[0]


async def test_an_edit_waits_for_a_rotation_that_is_being_written(world):
    def rotated(document):
        document.secret_sealed = "another sealed secret"

    await meanwhile(
        container.form_webhook_repo(),
        world.hook.id,
        rotated,
        lambda: update(world, enabled=False),
    )
    row = await stored(world)
    assert (row.enabled, row.secret_sealed) == (False, "another sealed secret")


async def test_an_edit_does_not_bring_a_deleted_webhook_back(world, monkeypatch):
    checked = service()._checked_fields

    async def deleted_meanwhile(*args):
        await service().delete_webhook(
            world.workspace.id, world.form.form_id, world.hook.id, testUser
        )
        return await checked(*args)

    monkeypatch.setattr(service(), "_checked_fields", deleted_meanwhile)
    error = await refused(update(world, fields=[{"source": "age"}]))
    assert error.status_code == 404
    assert await stored(world) is None
