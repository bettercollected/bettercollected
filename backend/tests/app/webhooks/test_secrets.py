"""The signing secret of a form's webhook, when it is replaced while someone else
edits or deletes the webhook."""

from types import SimpleNamespace

import pytest

from backend.app.container import container
from backend.app.services.webhooks.service import WebhookUpdateDto
from tests.app.controllers.data import testUser
from tests.app.registration.helpers import publish
from tests.app.webhooks.helpers import URL, make_webhook, meanwhile, refused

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


# ------------------------------------------- what counts as a change, and when


def changed_after_reading(monkeypatch, colleague):
    """``colleague()`` runs right after the edit has read the webhook, before
    the edit checks its values and writes."""
    read = service()._webhook_of
    pending = [colleague]

    async def read_then_colleague(*args):
        document = await read(*args)
        if pending:
            await pending.pop()()  # the colleague's own edit reads normally
        return document

    monkeypatch.setattr(service(), "_webhook_of", read_then_colleague)


async def test_switching_off_counts_even_when_the_copy_read_was_off(world, monkeypatch):
    """B read the webhook while it was off and sends "off"; meanwhile C switched
    it on. B's "off" is what is stored, and what B is told."""
    await update(world, enabled=False)
    changed_after_reading(monkeypatch, lambda: update(world, enabled=True))
    answer = await update(world, enabled=False)
    assert answer.enabled is False
    assert (await stored(world)).enabled is False


async def test_putting_the_address_back_counts_after_a_colleague_changed_it(
    world, monkeypatch
):
    other = "https://other.example.org/hooks/intake"
    changed_after_reading(monkeypatch, lambda: update(world, url=other))
    await update(world, url=URL)
    row = await stored(world)
    assert service()._targets.url(service()._targets.of(row)) == URL


async def test_picking_the_questions_a_colleague_changed_counts(world, monkeypatch):
    changed_after_reading(
        monkeypatch, lambda: update(world, fields=[{"source": "age"}])
    )
    await update(world, fields=[{"source": "name"}])
    assert [f.key for f in (await stored(world)).fields] == ["name"]


async def test_an_edit_that_changes_nothing_writes_nothing(world, monkeypatch):
    """Nothing to change on the stored webhook: it is not written, and the
    answer is the webhook as it is stored, a colleague's change included."""
    seen = {}

    async def colleague():
        await update(world, fields=[{"source": "age"}])
        seen["edited"] = (await stored(world)).updated_at

    changed_after_reading(monkeypatch, colleague)
    answer = await update(world, enabled=True)
    assert (await stored(world)).updated_at == seen["edited"]
    assert [f.source for f in answer.fields] == ["age"]
