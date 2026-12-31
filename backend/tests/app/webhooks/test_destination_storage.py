"""The stored destinations: found in their own workspace only, one name per
workspace, changed under a lock (two changes at once both stay), and never
deleted under a webhook that uses one. Everything here is synthetic."""

import asyncio
import datetime as dt

import pytest
from common.clock import utcnow
from common.records import RecordId
from common.records.codec import row_values
from sqlalchemy import text

from backend.app.container import container
from backend.app.repositories.postgres.webhooks import (
    DestinationNameTaken,
    TooManyDestinations,
)
from backend.app.schemas.webhook import (
    FormWebhookDocument,
    PreviousSecret,
    WebhookDestinationDocument,
)
from tests.app.webhooks.helpers import meanwhile, put_in_workspace

pytestmark = pytest.mark.asyncio

WS = RecordId()
OTHER_WS = RecordId()


def destinations():
    return container.webhook_destination_repo()


def webhooks():
    return container.form_webhook_repo()


async def stored(name="ERP", workspace_id=WS, **values):
    return await destinations().create(
        WebhookDestinationDocument(
            workspace_id=workspace_id,
            name=name,
            name_key=name.lower(),
            url_sealed="sealed address",
            host="case.example.org",
            secret_sealed="sealed secret",
            **values,
        )
    )


def hook(destination_id=None, form_id="f1", workspace_id=WS, **values):
    return FormWebhookDocument(
        workspace_id=workspace_id,
        form_id=form_id,
        destination_id=str(destination_id) if destination_id else None,
        url_sealed="",
        host="",
        **values,
    )


async def test_a_destination_is_found_in_its_own_workspace_only():
    mine = await stored()
    theirs = await stored(workspace_id=OTHER_WS)  # the same name is fine there
    repo = destinations()
    assert (await repo.get(WS, mine.id)).name == "ERP"
    assert await repo.get(OTHER_WS, mine.id) is None
    found = await repo.get_many(WS, [str(mine.id), str(theirs.id), None])
    assert list(found) == [str(mine.id)]
    assert await repo.get_many(WS, []) == {}
    assert [d.id for d in await repo.list_for_workspace(WS)] == [mine.id]
    assert await repo.count_for_workspace(OTHER_WS) == 1


async def test_a_name_is_taken_once_per_workspace_on_create_and_on_change():
    await stored("ERP")
    other = await stored("CRM")
    with pytest.raises(DestinationNameTaken):
        await stored("ERP")

    def rename(document):
        document.name, document.name_key = "ERP", "erp"

    with pytest.raises(DestinationNameTaken):
        await destinations().change(WS, other.id, rename)
    assert (await destinations().get(WS, other.id)).name == "CRM"


async def test_two_changes_at_once_both_stay():
    """A rename that read the destination before a rotation would write the old
    secret back; the change is applied to the locked row instead."""
    document = await stored()

    def rename(stored_now):
        stored_now.name, stored_now.name_key = "Renamed", "renamed"

    def rotate(stored_now):
        stored_now.secret_sealed = "another sealed secret"

    await meanwhile(
        destinations(),
        document.id,
        rotate,
        lambda: destinations().change(WS, document.id, rename),
    )
    after = await destinations().get(WS, document.id)
    assert (after.name, after.secret_sealed) == ("Renamed", "another sealed secret")
    assert await destinations().change(OTHER_WS, document.id, rename) is None


async def test_two_saves_at_once_do_not_pass_the_limit_together():
    """The second waits until the first is there to be counted."""
    repo = destinations()
    first, second = (
        WebhookDestinationDocument(
            workspace_id=WS, name=n, name_key=n, url_sealed="x", host="case.example.org"
        )
        for n in ("first", "second")
    )
    first.ensure_id()
    async with repo._session() as session, session.begin():
        await session.execute(
            text("select pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"webhook_destinations:{WS}"},
        )
        await session.execute(repo._upsert_statement(row_values(first)))
        waiting = asyncio.create_task(repo.create(second, max_count=1))
        await asyncio.sleep(0.3)
        assert not waiting.done()
    with pytest.raises(TooManyDestinations):
        await asyncio.wait_for(waiting, 20)


async def test_a_destination_in_use_is_not_deleted_and_says_which_forms_use_it():
    document = await stored()
    await put_in_workspace(WS, "f1", "f2", "f3")
    await webhooks().save(hook(document.id, "f2"))
    await webhooks().save(hook(document.id, "f1"))
    await webhooks().save(hook(document.id, "f1"))  # twice on one form: named once
    await webhooks().save(hook(None, "f3"))
    assert await destinations().forms_using(WS) == {str(document.id): ["f1", "f2"]}
    assert await destinations().forms_using(OTHER_WS) == {}
    assert await destinations().delete_unused(WS, document.id) == ["f1", "f2"]
    assert await destinations().get(WS, document.id) is not None

    assert await destinations().delete_unused(OTHER_WS, document.id) is None
    await webhooks().delete_by_form_ids(["f1", "f2"])
    assert await destinations().delete_unused(WS, document.id) == []
    assert await destinations().get(WS, document.id) is None
    assert await destinations().delete_unused(WS, document.id) is None


async def test_a_webhook_left_behind_by_a_deleted_form_does_not_hold_a_destination():
    document = await stored()
    # the same form, still there in another workspace, is not this one's
    await put_in_workspace(OTHER_WS, "left")
    await put_in_workspace(WS, "there")
    await webhooks().save(hook(document.id, "left"))
    await webhooks().save(hook(None, "left"))  # has an address of its own
    in_use = await webhooks().save(hook(document.id, "there"))
    assert await destinations().forms_using(WS) == {str(document.id): ["there"]}
    assert await destinations().delete_unused(WS, document.id) == ["there"]
    assert await webhooks().count_for_form(WS, "left") == 2  # nothing was deleted

    await webhooks().delete(WS, "there", in_use.id)
    assert await destinations().forms_using(WS) == {}
    assert await destinations().delete_unused(WS, document.id) == []
    # it goes with its destination: a webhook never points at a deleted one
    (other,) = await webhooks().list_for_form(WS, "left")
    assert other.destination_id is None


async def test_a_webhook_cannot_be_saved_on_a_destination_that_is_not_there():
    theirs = await stored(workspace_id=OTHER_WS)
    for destination_id in (RecordId(), theirs.id):
        with pytest.raises(LookupError):
            await webhooks().save(hook(destination_id))
    assert await webhooks().count_for_form(WS, "f1") == 0


async def test_deleting_and_starting_to_use_a_destination_never_both_happen():
    """Whichever comes first wins: either the webhook is stored and the
    destination stays, or it is gone and the webhook is refused."""
    for _ in range(12):
        document = await stored(name=f"race {RecordId()}")
        form_id = str(RecordId())
        await put_in_workspace(WS, form_id)
        saved, left = await asyncio.gather(
            webhooks().save(hook(document.id, form_id)),
            destinations().delete_unused(WS, document.id),
            return_exceptions=True,
        )
        there = await destinations().get(WS, document.id) is not None
        used = await webhooks().count_for_form(WS, form_id) == 1
        assert there is used, (saved, left)
        assert isinstance(saved, LookupError) is (not there)
        assert left == ([form_id] if there else [])


async def test_replaced_secrets_survive_storage_and_the_expired_ones_are_dropped():
    now = utcnow()
    past, future = now - dt.timedelta(minutes=1), now + dt.timedelta(hours=1)
    both = [
        PreviousSecret(sealed="a", host="case.example.org", until=future),
        PreviousSecret(sealed="b", host="case.example.org", until=past),
    ]
    document = await stored(previous_secrets=both)
    untouched = await stored("CRM", previous_secrets=both[:1])
    own = await webhooks().save(hook(None, previous_secrets=both[1:]))
    await webhooks().save(hook(None, "f2"))  # none at all
    read = await destinations().get(WS, document.id)
    assert [p.sealed for p in read.previous_secrets] == ["a", "b"]
    # the time comes back with its zone (to the millisecond the document keeps)
    assert abs(read.previous_secrets[0].until - future) < dt.timedelta(milliseconds=1)

    assert await destinations().drop_expired_secrets(now) == 1
    after = await destinations().get(WS, document.id)
    assert [p.sealed for p in after.previous_secrets] == ["a"]
    assert after.updated_at == read.updated_at  # not an edit
    assert len((await destinations().get(WS, untouched.id)).previous_secrets) == 1
    assert await webhooks().drop_expired_secrets(now) == 1
    assert (await webhooks().get(WS, "f1", own.id)).previous_secrets == []
    assert await destinations().drop_expired_secrets(now) == 0
