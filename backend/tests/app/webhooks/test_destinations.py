"""The destinations a workspace keeps for its forms' webhooks: found by no other
workspace, changed in one place, never deleted under a form, and never told: the
address, the secret and the name stay out of answers, logs and the audit log.
What a form's webhook does with one: ``test_destination_webhooks.py``."""

import datetime as dt
import json
from types import SimpleNamespace

import pytest
from common.clock import utcnow
from httpx import AsyncClient
from loguru import logger

from backend.app.container import container
from backend.app.schemas.workspace_audit_event import (
    WEBHOOK_DESTINATION_CREATED,
    WEBHOOK_DESTINATION_DELETED,
    WEBHOOK_DESTINATION_UPDATED,
)
from backend.app.services.webhooks import destinations as destinations_module
from backend.app.services.webhooks.destinations import DestinationUpdateDto
from backend.app.services.webhooks.sealing import seal_url
from backend.config import settings
from tests.app.controllers.data import testUser, testUser1
from tests.app.controllers.test_permission_matrix import _cookies
from tests.app.form_access.helpers import audit_events, fail_audit
from tests.app.registration.helpers import publish
from tests.app.webhooks.helpers import (
    URL,
    code_of,
    make_destination,
    put_in_workspace,
    refused,
    store_on_destination,
)

pytestmark = pytest.mark.asyncio

ELSEWHERE = "https://elsewhere.example.net/hooks"
OWN = "chosen-by-the-receiver-0123456789"
EVENTS = (
    WEBHOOK_DESTINATION_CREATED,
    WEBHOOK_DESTINATION_UPDATED,
    WEBHOOK_DESTINATION_DELETED,
)


@pytest.fixture()
def lines():
    seen = []
    handler = logger.add(lambda message: seen.append(str(message)), level="DEBUG")
    yield seen
    logger.remove(handler)


@pytest.fixture()
async def world(workspace, webhooks_on, public_dns):
    """A destination that two forms of the workspace use."""
    one, two = await publish(workspace), await publish(workspace)
    shared = await make_destination(workspace)
    for form in (one, two):
        await store_on_destination(workspace.id, form.form_id, shared.id)
    return SimpleNamespace(workspace=workspace, shared=shared, one=one, two=two)


def destinations():
    return container.webhook_destination_service()


async def change(world, **values):
    return await destinations().update_destination(
        world.workspace.id, world.shared.id, DestinationUpdateDto(**values), testUser
    )


async def stored(world, destination_id=None):
    return await container.webhook_destination_repo().get(
        world.workspace.id, destination_id or world.shared.id
    )


async def test_a_destination_of_another_workspace_is_not_there(world, workspace_1):
    theirs = await make_destination(workspace_1, user=testUser1)
    ws = world.workspace.id
    for attempt in (
        destinations().get_destination(ws, theirs.id, testUser),
        destinations().update_destination(
            ws, theirs.id, DestinationUpdateDto(name="Mine"), testUser
        ),
        destinations().rotate_secret(ws, theirs.id, testUser),
        destinations().stop_old_secrets(ws, theirs.id, testUser),
        destinations().delete_destination(ws, theirs.id, testUser),
    ):
        assert (await refused(attempt)).status_code == 404
    assert [d.id for d in await destinations().list_destinations(ws, testUser)] == [
        world.shared.id
    ]


async def test_the_secret_is_shown_once_and_the_address_in_the_detail_only(
    world, lines
):
    ws, shared = world.workspace.id, world.shared
    assert shared.secret.startswith("whsec_") and "url" not in shared.model_dump()
    (listed,) = await destinations().list_destinations(ws, testUser)
    detail = await destinations().get_destination(ws, shared.id, testUser)
    assert detail.url == URL
    for answer in (listed, detail, await change(world, name="Renamed")):
        assert shared.secret not in answer.model_dump_json()
    assert "/hooks/intake" not in listed.model_dump_json()
    assert sorted(f.form_id for f in listed.forms) == sorted(
        [world.one.form_id, world.two.form_id]
    )
    assert {f.title for f in listed.forms} == {"Registration test"}
    kept = json.dumps((await stored(world)).model_dump(mode="json"))
    assert shared.secret not in kept and "/hooks/intake" not in kept
    assert not any(shared.secret in line or "/hooks/intake" in line for line in lines)


async def test_a_secret_of_your_own_is_kept_and_never_returned(world, lines):
    created = await make_destination(world.workspace, "With ours", secret=OWN)
    assert not hasattr(created, "secret") and OWN not in created.model_dump_json()
    targets = destinations()._targets
    target = targets.of_destination(await stored(world, created.id))
    assert targets.has_secret(target, OWN)
    assert not any(OWN in line for line in lines)
    error = await refused(make_destination(world.workspace, "Weak", secret="too short"))
    assert (error.status_code, code_of(error)) == (422, "invalid_secret")
    assert "too short" not in json.dumps(error.content)


async def test_a_name_is_cleaned_and_used_once(world):
    ws = world.workspace
    made = await make_destination(ws, "  Order \t system ")
    assert made.name == "Order system"
    for attempt in (
        make_destination(ws, "ORDER system"),
        destinations().update_destination(
            ws.id, made.id, DestinationUpdateDto(name="case SYSTEM"), testUser
        ),
    ):
        error = await refused(attempt)
        assert (error.status_code, code_of(error)) == (409, "name_taken")
    for name in ("", "   ", "x" * 101, "zero\u200bwidth"):
        error = await refused(make_destination(ws, name))
        assert (error.status_code, code_of(error)) == (422, "invalid_name")
    # its own name in another spelling is a rename
    renamed = await destinations().update_destination(
        ws.id, made.id, DestinationUpdateDto(name="Order System"), testUser
    )
    assert renamed.name == "Order System"


async def test_an_address_is_checked_like_a_webhooks_own(world, monkeypatch):
    from backend.app.services.registration import client

    for url, code in [
        ("http://case.example.org/h", "not_https"),
        ("https://case.example.org:8443/h", "invalid_url"),
        ("https://127.0.0.1/h", "invalid_url"),
    ]:
        for attempt in (
            make_destination(world.workspace, "B", url=url),
            change(world, url=url),
        ):
            error = await refused(attempt)
            assert (error.status_code, code_of(error)) == (422, code), url

    async def inward(host, port=443):
        return ["10.1.2.3"]

    monkeypatch.setattr(client, "resolve", inward)
    assert code_of(await refused(change(world, url=ELSEWHERE))) == "not_allowed"


async def test_a_workspace_has_a_limited_number_of_destinations(world, monkeypatch):
    monkeypatch.setattr(destinations_module, "MAX_DESTINATIONS", 2)
    await make_destination(world.workspace, "Second")
    error = await refused(make_destination(world.workspace, "Third"))
    assert (error.status_code, code_of(error)) == (422, "too_many_destinations")


async def test_while_webhooks_are_off_only_a_new_destination_is_refused(
    world, monkeypatch
):
    monkeypatch.setattr(settings.webhooks, "ENABLED", False)
    error = await refused(make_destination(world.workspace, "New"))
    assert (error.status_code, code_of(error)) == (422, "webhooks_off")
    assert (await change(world, name="Renamed", url=ELSEWHERE)).name == "Renamed"
    rotated = await destinations().rotate_secret(
        world.workspace.id, world.shared.id, testUser
    )
    assert rotated.secret


async def test_one_that_forms_use_is_not_deleted_and_the_refusal_names_them(world):
    ws, shared = world.workspace.id, world.shared.id
    error = await refused(destinations().delete_destination(ws, shared, testUser))
    assert (error.status_code, code_of(error)) == (409, "destination_in_use")
    assert sorted(f["formId"] for f in error.content["forms"]) == sorted(
        [world.one.form_id, world.two.form_id]
    )
    assert {f["title"] for f in error.content["forms"]} == {"Registration test"}
    for form in (world.one, world.two):
        await container.form_webhook_repo().delete_for_form(ws, form.form_id)
    await destinations().delete_destination(ws, shared, testUser)
    assert await destinations().list_destinations(ws, testUser) == []


async def test_the_refusal_names_every_form_however_many_there_are(world):
    """One that is left out is found only by trying to delete once more."""
    ws, shared = world.workspace.id, world.shared.id
    more = [f"form-{i}" for i in range(25)]
    await put_in_workspace(ws, *more)
    for form_id in more:
        await store_on_destination(ws, form_id, shared)
    error = await refused(destinations().delete_destination(ws, shared, testUser))
    named = [f["formId"] for f in error.content["forms"]]
    assert sorted(named) == sorted([*more, world.one.form_id, world.two.form_id])


async def test_they_are_deleted_with_their_workspace(world, workspace_1):
    theirs = await make_destination(workspace_1, user=testUser1)
    await container.webhook_service().delete_for_workspaces([world.workspace.id])
    repo = container.webhook_destination_repo()
    assert await repo.count_for_workspace(world.workspace.id) == 0
    assert (await repo.get(workspace_1.id, theirs.id)) is not None


# ---------------------------------------------------------------- the old secret


async def test_after_a_rotation_the_old_secret_still_counts_until_it_is_stopped(world):
    ws, shared = world.workspace.id, world.shared
    rotated = await destinations().rotate_secret(ws, shared.id, testUser)
    assert rotated.secret != shared.secret
    left = rotated.previous_secret_until - utcnow()
    assert dt.timedelta(hours=23, minutes=59) < left <= dt.timedelta(hours=24)
    targets = destinations()._targets
    target = targets.of_destination(await stored(world))
    assert targets.has_secret(target, rotated.secret)
    assert targets.previous_secrets(target) == [shared.secret]

    stopped = await destinations().stop_old_secrets(ws, shared.id, testUser)
    assert stopped.previous_secret_until is None
    assert (await stored(world)).previous_secrets == []


async def test_the_daily_purge_forgets_old_secrets_whose_time_is_over(
    world, monkeypatch
):
    await destinations().rotate_secret(world.workspace.id, world.shared.id, testUser)
    purge = container.webhook_service()
    monkeypatch.setattr(purge, "_clock", lambda: utcnow() + dt.timedelta(hours=25))
    await purge.purge_expired()
    assert (await stored(world)).previous_secrets == []


# --------------------------------------------------------------- the audit log


def says_nothing_but_ids(entries):
    kept = " ".join(json.dumps(e.model_dump(mode="json")) for e in entries).lower()
    for told in ("example", "http", "case system", "renamed", OWN, "whsec_"):
        assert told not in kept, told


async def test_changes_are_recorded_with_the_names_of_the_parts(world):
    ws, shared = world.workspace.id, world.shared.id
    await change(world, name="Renamed", url=ELSEWHERE, secret=OWN)
    await destinations().rotate_secret(ws, shared, testUser)
    await destinations().stop_old_secrets(ws, shared, testUser)
    # nothing to change, nothing to stop: nothing to record
    await change(world, name="Renamed", url=ELSEWHERE, secret="")
    await destinations().stop_old_secrets(ws, shared, testUser)
    entries = await audit_events(world.workspace, *EVENTS)
    assert sorted((e.event, tuple(e.changed or ())) for e in entries) == [
        (WEBHOOK_DESTINATION_CREATED, ()),
        (WEBHOOK_DESTINATION_UPDATED, ("name", "url", "secret")),
        (WEBHOOK_DESTINATION_UPDATED, ("previous_secrets",)),
        (WEBHOOK_DESTINATION_UPDATED, ("secret",)),
    ]
    assert {(e.user_id, e.destination_id) for e in entries} == {(testUser.id, shared)}
    says_nothing_but_ids(entries)


async def test_a_new_address_is_not_saved_unrecorded_and_a_leaked_secret_can_still_go(
    world, monkeypatch
):
    ws, shared = world.workspace.id, world.shared.id
    spare = await make_destination(world.workspace, "Spare")
    fail_audit(monkeypatch)
    error = await refused(change(world, url=ELSEWHERE))
    assert (error.status_code, code_of(error)) == (503, "audit_unavailable")
    assert (await stored(world)).host == "case.example.org"
    # the rest never waits for the audit store
    assert (await change(world, name="Renamed")).name == "Renamed"
    assert (await destinations().rotate_secret(ws, shared, testUser)).secret
    assert not (
        await destinations().stop_old_secrets(ws, shared, testUser)
    ).previous_secret_until
    await destinations().delete_destination(ws, spare.id, testUser)
    assert (await make_destination(world.workspace, "Another")).id


# ----------------------------------------------------------------- over http


async def test_over_http_a_secret_is_only_in_the_answer_that_generated_it(
    client: AsyncClient, world, lines
):
    base = f"/api/v1/workspaces/{world.workspace.id}/webhooks/destinations"

    async def call(method, path="", body=None, ok=200):
        answer = await client.request(
            method, base + path, json=body, cookies=_cookies(testUser)
        )
        assert answer.status_code == ok, answer.text
        return answer

    made = (await call("POST", body={"name": "Http", "url": URL}, ok=201)).json()
    assert made["secret"].startswith("whsec_") and "url" not in made
    one = f"/{made['id']}"
    entered = await call(
        "POST", body={"name": "Ours", "url": URL, "secret": OWN}, ok=201
    )
    answers = [
        entered,
        await call("GET"),
        await call("GET", one),
        await call("PATCH", one, {"name": "Http 2", "secret": OWN}),
        await call("POST", one + "/stop-old-secrets"),
    ]
    for answer in answers:
        assert "whsec_" not in answer.text and OWN not in answer.text
        assert '"secret"' not in answer.text
    assert (
        (await call("POST", one + "/rotate-secret"))
        .json()["secret"]
        .startswith("whsec_")
    )
    assert (await call("GET", one)).json()["url"] == URL
    bad = await call("PATCH", one, {"secret": "short and with spaces"}, ok=422)
    assert "short and" not in bad.text
    await call("DELETE", one, ok=204)
    in_use = (await call("DELETE", f"/{world.shared.id}", ok=409)).json()
    assert in_use["code"] == "destination_in_use" and len(in_use["forms"]) == 2
    assert not any(OWN in line or "whsec_" in line for line in lines)


async def test_a_request_that_does_not_fit_is_refused_without_repeating_the_secret(
    client: AsyncClient, world, lines
):
    """The framework's own error about a missing field holds the whole body."""
    base = f"/api/v1/workspaces/{world.workspace.id}/webhooks/destinations"
    for body in (
        {"secret": OWN},
        {"name": "CRM", "secret": OWN},
        {"name": "CRM", "url": URL, "secret": [OWN]},
    ):
        answer = await client.post(base, json=body, cookies=_cookies(testUser))
        assert answer.status_code == 422, answer.text
        assert OWN not in answer.text
    assert not any(OWN in line for line in lines)


async def test_over_http_text_that_no_database_takes_is_refused(
    client: AsyncClient, world
):
    """Postgres knows neither a NUL nor half of a surrogate pair."""
    base = f"/api/v1/workspaces/{world.workspace.id}/webhooks/destinations"

    async def call(method, path, body=None):
        return await client.request(
            method,
            path,
            content=body,
            headers={"Content-Type": "application/json"},
            cookies=_cookies(testUser),
        )

    for method, path, body in (
        ("GET", f"{base}/%00", None),
        ("PATCH", f"{base}/%00", '{"name": "Renamed"}'),
        ("POST", f"{base}/%00/rotate-secret", None),
        ("POST", f"{base}/%00/stop-old-secrets", None),
        ("DELETE", f"{base}/%00", None),
    ):
        answer = await call(method, path, body)
        assert answer.status_code == 404, (method, path, answer.text)
    half = '{"name": "\\ud800", "url": "%s"}' % URL
    for method, path in (("POST", base), ("PATCH", f"{base}/{world.shared.id}")):
        answer = await call(method, path, half)
        assert answer.status_code == 422, (method, path, answer.text)
        assert answer.json()["code"] == "invalid_name"


# ------------------------------------------ two admins editing at the same time


def changed_after_reading(monkeypatch, colleague):
    """``colleague()`` runs right after the edit has read the destination,
    before it checks its values and writes."""
    read = destinations()._destination_of
    pending = [colleague]

    async def read_then_colleague(*args):
        document = await read(*args)
        if pending:
            await pending.pop()()  # the colleague's own edit reads normally
        return document

    monkeypatch.setattr(destinations(), "_destination_of", read_then_colleague)


async def address_of(world):
    targets = destinations()._targets
    return targets.url(targets.of_destination(await stored(world)))


async def test_putting_the_address_back_counts_after_a_colleague_changed_it(
    world, monkeypatch
):
    """A's copy still had the old address; meanwhile B moved it. A's "back to
    the old address" is a move on the stored destination: made, and recorded
    before it was written."""
    changed_after_reading(monkeypatch, lambda: change(world, url=ELSEWHERE))
    await change(world, url=URL)
    assert await address_of(world) == URL
    entries = await audit_events(world.workspace, WEBHOOK_DESTINATION_UPDATED)
    # B's move and A's, each recorded
    assert [tuple(e.changed or ()) for e in entries] == [("url",), ("url",)]


async def test_a_move_only_the_stored_destination_shows_is_still_recorded_first(
    world, monkeypatch
):
    async def moved_by_colleague():
        # written straight to the store: the audit log is down for everyone
        crypto = destinations()._crypto

        def move(stored):
            stored.url_sealed = seal_url(crypto, world.workspace.id, stored.id, ELSEWHERE)
            stored.host = "elsewhere.example.net"

        await container.webhook_destination_repo().change(
            world.workspace.id, world.shared.id, move
        )

    changed_after_reading(monkeypatch, moved_by_colleague)
    fail_audit(monkeypatch)
    error = await refused(change(world, url=URL))
    assert code_of(error) == "audit_unavailable"
    monkeypatch.undo()
    assert await address_of(world) == ELSEWHERE


async def test_renaming_back_counts_after_a_colleague_renamed_it(world, monkeypatch):
    before = (await stored(world)).name
    changed_after_reading(monkeypatch, lambda: change(world, name="Their name"))
    await change(world, name=before)
    assert (await stored(world)).name == before


async def test_stopping_during_a_rotation_stops_the_secret_it_replaced(
    world, monkeypatch
):
    changed_after_reading(
        monkeypatch,
        lambda: destinations().rotate_secret(
            world.workspace.id, world.shared.id, testUser
        ),
    )
    await destinations().stop_old_secrets(world.workspace.id, world.shared.id, testUser)
    assert (await stored(world)).previous_secrets == []


async def test_an_edit_that_changes_nothing_writes_nothing(world):
    before = await stored(world)
    await change(world, url=URL, name=before.name)
    assert (await stored(world)).updated_at == before.updated_at
