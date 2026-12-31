"""A form's webhook on a destination of its workspace: every form that uses one
sends to its address and signs with its secret, so one change holds for all of
them, and a webhook that moves to one or leaves one does not cut off its
receiver. The destinations themselves: ``test_destinations.py``."""

import datetime as dt
import json
from types import SimpleNamespace

import pytest
from common.clock import utcnow
from common.records import RecordId
from httpx import AsyncClient
from loguru import logger

from backend.app.container import container
from backend.app.schemas.webhook import LogStatus
from backend.app.services.webhooks import signing
from backend.app.services.webhooks.destinations import DestinationUpdateDto
from backend.app.services.webhooks.sealing import seal_url
from backend.app.services.webhooks.service import FieldDto, WebhookUpdateDto
from tests.app.controllers.data import testUser, testUser1
from tests.app.controllers.test_permission_matrix import _cookies
from tests.app.registration.helpers import publish, submit
from tests.app.webhooks.helpers import (
    URL,
    code_of,
    hostnames,
    knows,
    logs_of,
    make_destination,
    make_webhook,
    meanwhile,
    refused,
    signed_with,
)

pytestmark = pytest.mark.asyncio

ELSEWHERE = "https://elsewhere.example.net/hooks"
OWN = "chosen-by-the-receiver-0123456789"


@pytest.fixture()
def lines():
    seen = []
    handler = logger.add(lambda message: seen.append(str(message)), level="DEBUG")
    yield seen
    logger.remove(handler)


@pytest.fixture()
async def world(workspace, webhooks_on, memory_jobs, tls):
    """Two forms on one destination, each with a question of its own choice."""
    one, two = await publish(workspace), await publish(workspace)
    shared = await make_destination(workspace)
    on = dict(url=None, destination_id=shared.id)
    return SimpleNamespace(
        workspace=workspace,
        shared=shared,
        one=one,
        two=two,
        hook_one=await make_webhook(workspace, one, ["name"], **on),
        hook_two=await make_webhook(workspace, two, ["age", "colours"], **on),
        tls=tls,
    )


def service():
    return container.webhook_service()


def destinations():
    return container.webhook_destination_service()


async def change(world, **values):
    return await destinations().update_destination(
        world.workspace.id, world.shared.id, DestinationUpdateDto(**values), testUser
    )


async def update(world, form, hook, **values):
    return await service().update_webhook(
        world.workspace.id, form.form_id, hook.id, WebhookUpdateDto(**values), testUser
    )


async def queued(world, form):
    response = await submit(world.workspace, form)
    (row,) = [r for r in await logs_of(form) if r.response_id == response.response_id]
    return row


async def run(log):
    outcome = await service().run_delivery(str(log.id))
    return outcome, await container.action_log_repo().get(log.id)


async def hosts(world):
    """What the respondents' privacy panels of the two forms name."""
    return [
        (await service().destination_for(world.workspace.id, f.form_id) or {}).get(
            "hosts"
        )
        for f in (world.one, world.two)
    ]


# ---------------------------------------------------------- what it was made for


async def test_two_forms_on_one_destination_send_their_own_questions_with_one_secret(
    world, lines
):
    for form in (world.one, world.two):
        outcome, _row = await run(await queued(world, form))
        assert outcome.status == "delivered"
    first, second = world.tls.requests
    assert signed_with(first, world.shared.secret) and signed_with(
        second, world.shared.secret
    )
    assert first.target == second.target == "/hooks/intake"
    assert json.loads(first.body)["data"] == {"name": "Ada Example"}
    assert json.loads(second.body)["data"] == {"age": 36, "colours": ["Red", "Blue"]}
    assert not any(world.shared.secret in line for line in lines)
    assert "case.example.org" not in hostnames(lines)


async def test_one_change_of_the_address_holds_for_both_forms_and_both_panels(world):
    assert await hosts(world) == [["case.example.org"]] * 2
    changed = await change(world, url=ELSEWHERE)
    assert changed.host == "elsewhere.example.net"
    assert await hosts(world) == [["elsewhere.example.net"]] * 2
    for form in (world.one, world.two):
        (hook,) = await service().list_webhooks(
            world.workspace.id, form.form_id, testUser
        )
        assert hook.host == "elsewhere.example.net"
        assert hook.destination.name == "Case system"
        assert (await queued(world, form)).host == "elsewhere.example.net"


async def test_a_webhook_cannot_use_a_destination_of_another_workspace(
    world, workspace_1
):
    """The answer says which of the two is not there, and the same for another
    workspace's as for one that never was."""
    theirs = await make_destination(workspace_1, user=testUser1)
    form = world.one
    for attempt in (
        make_webhook(world.workspace, form, url=None, destination_id=theirs.id),
        make_webhook(world.workspace, form, url=None, destination_id=str(RecordId())),
        make_webhook(world.workspace, form, url=None, destination_id="no-such-id"),
        update(world, form, world.hook_one, destination_id=theirs.id),
    ):
        error = await refused(attempt)
        assert (error.status_code, error.content["code"]) == (
            404,
            "destination_not_found",
        )


async def test_webhooks_with_an_address_of_their_own_stay_as_they_are(world):
    own = await make_webhook(world.workspace, world.one, ["name"])
    await change(world, url=ELSEWHERE, secret=OWN)
    detail = await service().get_webhook(
        world.workspace.id, world.one.form_id, own.id, testUser
    )
    assert (detail.url, detail.destination) == (URL, None)
    row = await container.form_webhook_repo().get_by_id(own.id)
    assert service()._targets.has_secret(await service()._targets.of(row), own.secret)
    # and one that uses a destination keeps nothing of it
    row = await container.form_webhook_repo().get_by_id(world.hook_one.id)
    assert (row.url_sealed, row.host, row.secret_sealed) == ("", "", None)


async def test_a_webhook_tells_neither_the_address_nor_the_secret_of_its_destination(
    world, lines
):
    answer = await service().get_webhook(
        world.workspace.id, world.one.form_id, world.hook_one.id, testUser
    )
    assert answer.url is None and answer.has_secret
    for told in (world.shared.secret, "/hooks/intake"):
        assert told not in answer.model_dump_json()
        assert not any(told in line for line in lines)


async def test_a_secret_entered_for_a_destination_signs_what_its_forms_send(
    world, lines
):
    ours = await make_destination(world.workspace, "With ours", secret=OWN)
    await update(world, world.one, world.hook_one, destination_id=ours.id)
    world.tls.handler = knows(OWN)
    outcome, _row = await run(await queued(world, world.one))
    assert outcome.status == "delivered" and len(world.tls.requests) == 1
    assert not any(OWN in line for line in lines)


async def test_the_address_is_checked_again_when_a_webhook_starts_to_send_there(
    world, monkeypatch
):
    from backend.app.services.registration import client

    await update(world, world.one, world.hook_one, enabled=False)

    async def inward(host, port=443):
        return ["10.1.2.3"]

    monkeypatch.setattr(client, "resolve", inward)
    free = await publish(world.workspace)
    for attempt in (
        make_webhook(world.workspace, free, url=None, destination_id=world.shared.id),
        update(world, world.one, world.hook_one, enabled=True),
    ):
        assert code_of(await refused(attempt)) == "not_allowed"


async def test_it_can_be_deleted_once_no_form_uses_it_any_more(world):
    """One form moves on, the other is deleted."""
    ws, shared = world.workspace.id, world.shared.id
    error = await refused(destinations().delete_destination(ws, shared, testUser))
    assert (error.status_code, code_of(error)) == (409, "destination_in_use")
    await update(world, world.one, world.hook_one, url=URL)
    await container.workspace_form_service().delete_form_from_workspace(
        ws, world.two.form_id, testUser
    )
    await destinations().delete_destination(ws, shared, testUser)
    assert await destinations().list_destinations(ws, testUser) == []


async def test_a_form_whose_deletion_broke_off_does_not_hold_its_destination(
    client: AsyncClient, world, monkeypatch
):
    """The form is out of the workspace, its webhook was not reached: nobody can
    open it any more, so it must not keep the destination from being deleted."""
    ws = world.workspace.id
    with monkeypatch.context() as broken:

        async def fails(*_args):
            raise RuntimeError("the database went away")

        broken.setattr(service(), "delete_for_form", fails)
        with pytest.raises(RuntimeError):
            await container.workspace_form_service().delete_form_from_workspace(
                ws, world.one.form_id, testUser
            )
    base = f"/api/v1/workspaces/{ws}/webhooks/destinations"
    (listed,) = (await client.get(base, cookies=_cookies(testUser))).json()
    assert [f["formId"] for f in listed["forms"]] == [world.two.form_id]

    await service().delete_webhook(ws, world.two.form_id, world.hook_two.id, testUser)
    answer = await client.delete(
        f"{base}/{world.shared.id}", cookies=_cookies(testUser)
    )
    assert answer.status_code == 204, answer.text
    assert await container.form_webhook_repo().get_by_id(world.hook_one.id) is None


# ---------------------------------------------------------------- the old secret


async def test_after_a_rotation_both_forms_keep_delivering_with_the_old_secret(world):
    ws, shared = world.workspace.id, world.shared
    rotated = await destinations().rotate_secret(ws, shared.id, testUser)
    assert rotated.secret != shared.secret
    world.tls.handler = knows(shared.secret)
    for form in (world.one, world.two):
        outcome, row = await run(await queued(world, form))
        assert outcome.status == "delivered" and row.previous_secret_used
    # the button for it is with the destination, not with each form
    (hook,) = await service().list_webhooks(ws, world.one.form_id, testUser)
    assert hook.previous_secret_until is None

    stopped = await destinations().stop_old_secrets(ws, shared.id, testUser)
    assert stopped.previous_secret_until is None
    for form in (world.one, world.two):
        outcome, _row = await run(await queued(world, form))
        assert outcome.status == "failed"


async def test_a_new_address_with_a_new_secret_never_signs_with_the_old_one(world):
    """The old one belongs to the receiver at the old address."""
    changed = await change(world, url=ELSEWHERE, secret=OWN)
    assert changed.previous_secret_until is None
    row = await container.form_webhook_repo().get_by_id(world.hook_one.id)
    target = await service()._targets.of(row)
    assert target.host == "elsewhere.example.net" and target.previous == ()
    assert service()._targets.has_secret(target, OWN)


# ------------------------------------------------- to a destination and back again


async def test_a_webhook_that_moves_to_a_destination_keeps_its_old_secret_for_a_day(
    world,
):
    form = await publish(world.workspace)
    own = await make_webhook(world.workspace, form, ["name"])
    moved = await update(world, form, own, destination_id=world.shared.id)
    assert moved.destination.id == world.shared.id and moved.previous_secret_until
    assert not hasattr(moved, "secret")
    # the receiver has not been given the secret of the destination yet
    world.tls.handler = knows(own.secret)
    outcome, row = await run(await queued(world, form))
    assert outcome.status == "delivered" and row.previous_secret_used
    assert signed_with(world.tls.requests[0], world.shared.secret)
    await service().stop_old_secrets(world.workspace.id, form.form_id, own.id, testUser)
    outcome, _row = await run(await queued(world, form))
    assert outcome.status == "failed"
    last, moved_entry, _created = await service().list_audit(
        world.workspace.id, form.form_id, testUser
    )
    assert (moved_entry.event, moved_entry.changed) == ("updated", ["destination"])
    assert last.changed == ["previous_secrets"]


async def test_its_old_secret_stays_behind_when_the_destination_is_another_host(world):
    form = await publish(world.workspace)
    own = await make_webhook(world.workspace, form, ["name"], url=ELSEWHERE)
    moved = await update(world, form, own, destination_id=world.shared.id)
    assert moved.previous_secret_until is None
    world.tls.handler = knows()
    await run(await queued(world, form))
    assert len(world.tls.requests) == 1 and not signed_with(
        world.tls.requests[0], own.secret
    )


async def test_a_webhook_that_leaves_gets_an_address_and_a_secret_of_its_own(world):
    left = await update(world, world.one, world.hook_one, url=URL)
    assert left.destination is None and left.secret.startswith("whsec_")
    assert left.secret != world.shared.secret
    outcome, row = await run(await queued(world, world.one))
    assert outcome.status == "delivered" and not row.previous_secret_used
    assert signed_with(world.tls.requests[0], left.secret)
    # with a secret of your own nothing is generated, so nothing is shown
    entered = await update(world, world.two, world.hook_two, url=URL, secret=OWN)
    assert not hasattr(entered, "secret")
    last, *_rest = await service().list_audit(
        world.workspace.id, world.two.form_id, testUser
    )
    assert last.changed == ["destination", "url", "secret"]


@pytest.mark.parametrize("to", ["another destination", "generated", "entered"])
async def test_a_webhook_that_leaves_still_counts_with_the_secret_of_its_destination(
    world, to
):
    """The receiver has not been given another one yet, and nobody could have
    given it a generated one before the move."""
    before = await queued(world, world.one)
    where = dict(url=URL, secret=OWN if to == "entered" else None)
    if to == "another destination":
        where = dict(destination_id=(await make_destination(world.workspace, "CRM")).id)
    left = await update(world, world.one, world.hook_one, **where)
    until = left.previous_secret_until - utcnow()
    assert dt.timedelta(hours=23, minutes=59) < until <= dt.timedelta(hours=24)

    world.tls.handler = knows(world.shared.secret)
    for log in (before, await queued(world, world.one)):
        world.tls.requests.clear()
        outcome, row = await run(log)
        assert outcome.status == "delivered" and row.previous_secret_used
        first, second = world.tls.requests
        assert not signed_with(first, world.shared.secret)
        assert signed_with(second, world.shared.secret)
        name = "x-bettercollected-delivery"
        assert first.headers[name] == second.headers[name] == str(row.id)

    # its own copy: stopping it there is up to this form
    await destinations().stop_old_secrets(world.workspace.id, world.shared.id, testUser)
    assert (await run(await queued(world, world.one)))[0].status == "delivered"
    await service().stop_old_secrets(
        world.workspace.id, world.one.form_id, world.hook_one.id, testUser
    )
    outcome, _row = await run(await queued(world, world.one))
    assert outcome.status == "failed"


@pytest.mark.parametrize("address", [URL, ELSEWHERE])
@pytest.mark.parametrize("rotated_there, rotated_here", [(2, 0), (1, 1)])
async def test_a_webhook_that_comes_back_still_counts_with_the_secret_it_had_before(
    world, address, rotated_there, rotated_here
):
    """However often the one of the destination was replaced that day: the
    receiver knows neither of those, only the webhook's own first one."""
    ws, form = world.workspace, await publish(world.workspace)
    own = await make_webhook(ws, form, ["name"])
    there = await make_destination(ws, "CRM", url=address)
    for _ in range(rotated_there):
        await destinations().rotate_secret(ws.id, there.id, testUser)
    await update(world, form, own, destination_id=there.id)
    back = await update(world, form, own, url=URL)
    for _ in range(rotated_here):
        await service().rotate_secret(ws.id, form.form_id, own.id, testUser)
    assert back.previous_secret_until
    world.tls.handler = knows(own.secret)
    outcome, row = await run(await queued(world, form))
    assert outcome.status == "delivered" and row.previous_secret_used


async def test_the_secret_of_a_destination_is_kept_once_however_often_it_is_left(world):
    form = await publish(world.workspace)
    own = await make_webhook(world.workspace, form, ["name"])
    for _ in range(2):
        await update(world, form, own, destination_id=world.shared.id)
        await update(world, form, own, url=URL)
    row = await container.form_webhook_repo().get_by_id(own.id)
    assert len(row.previous_secrets) == signing.MAX_PREVIOUS
    for secret in (own.secret, world.shared.secret):
        world.tls.handler = knows(secret)
        outcome, _row = await run(await queued(world, form))
        assert outcome.status == "delivered"


async def test_what_a_webhook_keeps_of_a_destination_ends_when_it_would_there(
    world, monkeypatch
):
    ws, shared = world.workspace.id, world.shared
    clock = SimpleNamespace(ahead=dt.timedelta())
    for one in (service(), destinations()):
        monkeypatch.setattr(one, "_clock", lambda: utcnow() + clock.ahead)
    await destinations().rotate_secret(ws, shared.id, testUser)
    clock.ahead = dt.timedelta(hours=20)
    await update(world, world.one, world.hook_one, url=URL)
    # the one replaced before the move counts for the rest of its own day only
    world.tls.handler = knows(shared.secret)
    assert (await run(await queued(world, world.one)))[0].status == "delivered"
    clock.ahead = dt.timedelta(hours=25)
    outcome, _row = await run(await queued(world, world.one))
    assert outcome.status == "failed"
    (hook,) = await service().list_webhooks(ws, world.one.form_id, testUser)
    assert hook.previous_secret_until is not None  # the one in use at the move
    clock.ahead = dt.timedelta(hours=45)
    (hook,) = await service().list_webhooks(ws, world.one.form_id, testUser)
    assert hook.previous_secret_until is None


async def test_the_secret_of_a_destination_never_signs_for_another_host(world):
    form = await publish(world.workspace)
    far = await make_destination(world.workspace, "Elsewhere", url=ELSEWHERE)
    hook = await make_webhook(
        world.workspace, form, ["name"], url=None, destination_id=far.id
    )
    left = await update(world, form, hook, url=URL)
    assert left.previous_secret_until is None
    world.tls.handler = knows()
    await run(await queued(world, form))
    (request,) = world.tls.requests
    assert signed_with(request, left.secret) and not signed_with(request, far.secret)


async def test_a_webhook_can_leave_a_destination_whose_secret_cannot_be_read(world):
    def broken(document):
        document.secret_sealed = "not a sealed value"

    await container.webhook_destination_repo().change(
        world.workspace.id, world.shared.id, broken
    )
    left = await update(world, world.one, world.hook_one, url=URL)
    assert left.destination is None and left.previous_secret_until is None
    outcome, _row = await run(await queued(world, world.one))
    assert outcome.status == "delivered"


@pytest.mark.parametrize("address_entered_there", [False, True])
async def test_a_webhook_that_has_no_secret_gets_one_with_its_address(
    world, address_entered_there
):
    """After a rollback: a release from before destinations forgets the one of a
    webhook that is changed there, so no secret is left, and no address either
    until one is entered there again."""

    def forget(stored):
        stored.destination_id = None
        if address_entered_there:
            stored.host = "case.example.org"
            stored.url_sealed = seal_url(
                container.crypto(), world.workspace.id, stored.id, URL
            )

    await container.form_webhook_repo().change(
        world.workspace.id, world.one.form_id, world.hook_one.id, forget
    )
    outcome, row = await run(await queued(world, world.one))
    assert (outcome.status, row.last_error_code) == ("failed", "secret_unreadable")

    repaired = await update(world, world.one, world.hook_one, url=URL)
    assert repaired.has_secret and repaired.host == "case.example.org"
    outcome, _row = await run(await queued(world, world.one))
    assert outcome.status == "delivered"
    assert signed_with(world.tls.requests[-1], repaired.secret)
    # it has one now: the same address again changes nothing
    again = await update(world, world.one, world.hook_one, url=URL)
    assert not hasattr(again, "secret")


async def test_the_secret_of_a_destination_is_changed_with_the_destination_only(world):
    ws, form, hook = world.workspace.id, world.one, world.hook_one
    for attempt in (
        service().rotate_secret(ws, form.form_id, hook.id, testUser),
        update(world, form, hook, secret=OWN),
        make_webhook(
            world.workspace, form, url=None, destination_id=world.shared.id, secret=OWN
        ),
    ):
        error = await refused(attempt)
        assert (error.status_code, code_of(error)) == (422, "uses_destination")


async def test_an_address_or_a_destination_never_both_and_never_none(world):
    both = dict(url=URL, destination_id=world.shared.id)
    for attempt in (
        make_webhook(world.workspace, world.one, **both),
        make_webhook(world.workspace, world.one, url=None),
        update(world, world.one, world.hook_one, **both),
    ):
        error = await refused(attempt)
        assert (error.status_code, code_of(error)) == (422, "url_or_destination")


@pytest.mark.parametrize("format_", ["legacy_list", "slack", "discord"])
async def test_only_the_signed_envelope_can_use_a_destination(world, format_):
    form = await publish(world.workspace)
    hook = await make_webhook(world.workspace, form, ["name"])

    def old_format(document):
        document.format = format_

    await container.form_webhook_repo().change(
        world.workspace.id, form.form_id, hook.id, old_format
    )
    error = await refused(update(world, form, hook, destination_id=world.shared.id))
    assert (error.status_code, code_of(error)) == (422, "format_has_no_destination")
    if format_ == "legacy_list":  # it can move to the envelope in the same change
        moved = await update(
            world, form, hook, destination_id=world.shared.id, format="envelope"
        )
        assert moved.format == "envelope" and moved.all_questions


async def test_a_change_made_while_someone_else_moved_the_webhook_is_refused(
    world, monkeypatch
):
    """Its new secret would land on a webhook that has another address by now."""
    form = await publish(world.workspace)
    hook = await make_webhook(world.workspace, form, ["name"])
    checked = service()._checked_fields

    def move(document):
        document.destination_id = world.shared.id
        document.url_sealed = document.host = ""
        document.secret_sealed = None

    async def moved_meanwhile(*args):
        await container.form_webhook_repo().change(
            world.workspace.id, form.form_id, hook.id, move
        )
        return await checked(*args)

    monkeypatch.setattr(service(), "_checked_fields", moved_meanwhile)
    error = await refused(
        update(world, form, hook, secret=OWN, fields=[FieldDto(source="age")])
    )
    assert (error.status_code, code_of(error)) == (409, "changed_meanwhile")
    row = await container.form_webhook_repo().get_by_id(hook.id)
    assert row.destination_id == world.shared.id and row.secret_sealed is None
    assert [f.key for f in row.fields] == ["name"]


async def test_over_http_an_id_that_no_database_takes_is_refused(
    client: AsyncClient, world
):
    base = f"/api/v1/workspaces/{world.workspace.id}/forms/{world.one.form_id}/webhooks"
    for method, path in (("POST", base), ("PATCH", f"{base}/{world.hook_one.id}")):
        answer = await client.request(
            method, path, json={"destinationId": "\x00"}, cookies=_cookies(testUser)
        )
        assert answer.status_code == 404, (method, answer.text)


# ------------------------------------------------------------ waiting deliveries


async def test_a_new_host_cancels_what_waited_for_the_old_one(world):
    log = await queued(world, world.one)
    await change(world, url=ELSEWHERE)
    outcome, row = await run(log)
    assert outcome.status == "cancelled"
    assert (row.status, row.last_error_code) == (
        LogStatus.CANCELLED,
        "destination_changed",
    )
    assert world.tls.requests == []


async def test_a_new_path_on_the_same_host_is_where_a_waiting_delivery_goes(world):
    log = await queued(world, world.one)
    await change(world, url="https://case.example.org/v2?key=new")
    outcome, _row = await run(log)
    assert outcome.status == "delivered"
    assert world.tls.requests[0].target == "/v2?key=new"


async def test_without_its_destination_a_webhook_sends_nothing_and_can_be_removed(
    world,
):
    """It cannot be deleted while a form uses it, so this is a damaged database:
    nothing goes anywhere, nothing breaks and the webhook can still be edited."""
    log = await queued(world, world.one)
    await container.webhook_destination_repo().delete_by_workspace_ids(
        [world.workspace.id]
    )
    outcome, row = await run(log)
    assert (outcome.status, row.last_error_code) == ("cancelled", "destination_changed")
    late = await queued(world, world.one)
    assert late.host is None and (await run(late))[0].status == "cancelled"
    assert world.tls.requests == [] and await hosts(world) == [None, None]
    (hook,) = await service().list_webhooks(
        world.workspace.id, world.one.form_id, testUser
    )
    assert (hook.host, hook.destination, hook.has_secret) == ("", None, False)
    assert not (await update(world, world.one, world.hook_one, enabled=False)).enabled
    error = await refused(
        service().send_test(world.workspace.id, world.one.form_id, hook.id, testUser)
    )
    assert (error.status_code, error.content["code"]) == (404, "destination_not_found")
    await service().delete_webhook(
        world.workspace.id, world.one.form_id, hook.id, testUser
    )


async def test_a_test_event_goes_to_the_destination(world):
    sent = await service().send_test(
        world.workspace.id, world.two.form_id, world.hook_two.id, testUser
    )
    assert sent.host == "case.example.org"
    assert (await service().run_delivery(sent.id)).status == "delivered"
    (request,) = world.tls.requests
    assert signed_with(request, world.shared.secret)
    assert list(json.loads(request.body)["data"]) == ["age", "colours"]


async def test_a_webhook_that_leaves_waits_for_a_rotation_being_written(world):
    """The destination's secret is being rotated while the webhook leaves it:
    the webhook waits for that, and takes along the newest secret, so the
    receiver that already switched to it is not cut off."""
    newest = signing.new_secret()

    def rotated(stored):
        signing.replace(stored, destinations()._crypto, newest, utcnow())

    await meanwhile(
        container.webhook_destination_repo(),
        world.shared.id,
        rotated,
        lambda: update(world, world.one, world.hook_one, url=URL, secret=OWN),
    )
    world.tls.handler = knows(newest)
    outcome, row = await run(await queued(world, world.one))
    assert outcome.status == "delivered" and row.previous_secret_used
