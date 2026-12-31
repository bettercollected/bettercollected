"""The signing secret of a form's webhook: replaced without cutting off its
receiver (both count for 24 hours: a delivery refused with the new one is sent
again signed with the old one), stopped at once when asked, and entered by a
person without ever coming back in an answer or a log line."""

import datetime as dt
import json
from types import SimpleNamespace

import pytest
from common.clock import utcnow
from httpx import AsyncClient
from loguru import logger

from backend.app.container import container
from backend.app.schemas.webhook import LogStatus
from backend.app.services.webhooks import signing
from backend.app.services.webhooks.service import MAX_REQUESTS, WebhookUpdateDto
from tests.app.controllers.data import testUser
from tests.app.controllers.test_permission_matrix import _cookies
from tests.app.registration.helpers import publish, submit
from tests.app.webhooks.helpers import (
    URL,
    knows,
    logs_of,
    make_webhook,
    meanwhile,
    refused,
    signed_with,
)

pytestmark = pytest.mark.asyncio

OWN = "chosen-by-the-receiver-0123456789"


@pytest.fixture()
def lines():
    seen = []
    handler = logger.add(lambda message: seen.append(str(message)), level="DEBUG")
    yield seen
    logger.remove(handler)


@pytest.fixture()
async def world(workspace, webhooks_on, memory_jobs, tls):
    form = await publish(workspace)
    hook = await make_webhook(workspace, form, ["name"])
    return SimpleNamespace(workspace=workspace, form=form, hook=hook, tls=tls)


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


async def stop(world):
    return await service().stop_old_secrets(
        world.workspace.id, world.form.form_id, world.hook.id, testUser
    )


async def queued(world):
    response = await submit(world.workspace, world.form)
    (row,) = [
        r for r in await logs_of(world.form) if r.response_id == response.response_id
    ]
    return row


async def run(log):
    outcome = await service().run_delivery(str(log.id))
    return outcome, await container.action_log_repo().get(log.id)


async def deliver(world):
    return await run(await queued(world))


async def shown(world):
    (webhook,) = await service().list_webhooks(
        world.workspace.id, world.form.form_id, testUser
    )
    return webhook


async def stored(world):
    return await container.form_webhook_repo().get(
        world.workspace.id, world.form.form_id, world.hook.id
    )


# ------------------------------------------------ both secrets count for 24 hours


async def test_a_receiver_that_has_the_new_secret_gets_one_request(world):
    world.tls.handler = knows(await rotate(world))
    outcome, row = await deliver(world)
    assert outcome.status == "delivered" and len(world.tls.requests) == 1
    assert row.previous_secret_used is False


async def test_a_receiver_that_still_has_the_old_secret_loses_nothing(world, lines):
    new = await rotate(world)
    world.tls.handler = knows(world.hook.secret)
    outcome, row = await deliver(world)
    assert outcome.status == "delivered"
    first, second = world.tls.requests
    assert signed_with(first, new) and signed_with(second, world.hook.secret)
    # the same delivery: a receiver that drops repeats by id drops nothing here,
    # it refused the first
    assert first.body == second.body
    assert (
        first.headers["x-bettercollected-delivery"]
        == second.headers["x-bettercollected-delivery"]
        == str(row.id)
    )
    # one attempt, delivered, and the log says that the old secret was needed
    assert (row.status, row.attempts) == (LogStatus.DELIVERED, 1)
    assert row.last_http_status == 200 and row.last_error_code is None
    assert row.previous_secret_used is True
    (listed,) = (
        await service().list_deliveries(
            world.workspace.id, world.form.form_id, testUser
        )
    ).items
    assert listed.previous_secret_used is True
    for secret in (new, world.hook.secret):
        assert not any(secret in line for line in lines)


async def test_the_list_says_until_when_and_the_old_secret_ends_then(
    world, monkeypatch
):
    assert (await shown(world)).previous_secret_until is None
    before = utcnow()
    new = await rotate(world)
    until = (await shown(world)).previous_secret_until
    assert dt.timedelta(hours=24) <= until - before < dt.timedelta(hours=24, minutes=1)

    monkeypatch.setattr(service(), "_clock", lambda: utcnow() + dt.timedelta(hours=25))
    assert (await shown(world)).previous_secret_until is None
    world.tls.handler = knows(world.hook.secret)
    outcome, row = await deliver(world)
    assert (outcome.status, row.last_http_status) == ("failed", 401)
    (request,) = world.tls.requests
    assert signed_with(request, new)


async def test_stopping_ends_the_old_secret_at_once(world):
    await rotate(world)
    world.tls.handler = knows(world.hook.secret)
    answer = await stop(world)
    assert answer.previous_secret_until is None
    assert (await stored(world)).previous_secrets == []
    outcome, _row = await deliver(world)
    assert outcome.status == "failed" and len(world.tls.requests) == 1
    # in the form's own history, by name; a second stop has nothing to do
    await stop(world)
    trail = await service().list_audit(world.workspace.id, world.form.form_id, testUser)
    assert [(a.event, a.changed) for a in trail] == [
        ("updated", ["previous_secrets"]),
        ("secret_rotated", []),
        ("created", []),
    ]


async def test_stopping_during_a_rotation_stops_the_secret_it_replaced(world):
    """The stop is decided on the row as it is stored, not on a copy read
    before a colleague's rotation: the secret just replaced stops too."""
    await rotate(world)
    replaced = (await stored(world)).previous_secrets
    await stop(world)
    assert (await stored(world)).previous_secrets == []

    def rotated(document):
        document.previous_secrets = replaced

    await meanwhile(
        container.form_webhook_repo(), world.hook.id, rotated, lambda: stop(world)
    )
    assert (await stored(world)).previous_secrets == []


async def test_a_new_secret_that_got_lost_can_be_replaced_again(world):
    """Rotated twice: the receiver, which has neither, is not cut off."""
    lost = await rotate(world)
    new = await rotate(world)
    world.tls.handler = knows(world.hook.secret)
    outcome, row = await deliver(world)
    assert outcome.status == "delivered" and row.previous_secret_used
    # the one in use, then newest first
    for request, secret in zip(
        world.tls.requests, (new, lost, world.hook.secret), strict=True
    ):
        assert signed_with(request, secret)


async def test_a_bounded_number_of_old_secrets_is_kept(world):
    made = [world.hook.secret] + [
        await rotate(world) for _ in range(signing.MAX_PREVIOUS + 1)
    ]
    assert len((await stored(world)).previous_secrets) == signing.MAX_PREVIOUS
    world.tls.handler = knows()
    await deliver(world)
    assert len(world.tls.requests) == 1 + signing.MAX_PREVIOUS
    assert not any(signed_with(r, made[0]) for r in world.tls.requests)


async def test_when_every_secret_is_refused_the_first_answer_stands(world):
    await rotate(world)
    answers = iter([(403, {}, b""), (422, {}, b"")])
    world.tls.handler = lambda request: next(answers)
    outcome, row = await deliver(world)
    assert outcome.status == "failed" and len(world.tls.requests) == 2
    assert (row.last_error_code, row.last_http_status) == ("http_4xx", 403)
    assert row.previous_secret_used is False


async def test_a_receiver_that_is_slow_to_refuse_is_not_asked_with_every_secret(
    world, monkeypatch
):
    """An attempt holds one of the few hands of the jobs worker, and each request
    may take 20 seconds."""
    for _ in range(signing.MAX_PREVIOUS):
        await rotate(world)
    clock = SimpleNamespace(ahead=dt.timedelta())
    monkeypatch.setattr(service(), "_clock", lambda: utcnow() + clock.ahead)

    def slow(request):
        clock.ahead += dt.timedelta(seconds=19)
        return 401, {}, b"no"

    world.tls.handler = slow
    outcome, row = await deliver(world)
    assert (outcome.status, row.last_http_status) == ("failed", 401)
    assert len(world.tls.requests) == 3


@pytest.mark.parametrize("status", [408, 429, 500, 503])
async def test_only_a_refusal_is_answered_with_the_old_secret(world, status):
    """Not a receiver that is busy or down: that is retried later, as always."""
    await rotate(world)
    world.tls.script.answers = [(status, {}, b"")]
    outcome, row = await deliver(world)
    assert (outcome.status, outcome.retry) == ("retrying", True)
    assert row.last_http_status == status and len(world.tls.requests) == 1


@pytest.mark.parametrize("status", [400, 404, 410, 413, 422])
async def test_a_refusal_of_the_request_itself_is_not_asked_again(world, status):
    """Only a refused signature (401, 403) is worth an old secret: another 4xx
    is about the body, which the old secret would only send again."""
    await rotate(world)
    world.tls.script.answers = [(status, {}, b"")]
    _outcome, row = await deliver(world)
    assert row.last_http_status == status and len(world.tls.requests) == 1
    assert row.previous_secret_used is False


async def test_a_receiver_that_fails_on_the_old_secret_is_tried_again_later(world):
    """Its own secret was recognised and it broke then: not a refusal."""
    new = await rotate(world)
    world.tls.handler = lambda r: (
        (401, {}, b"") if signed_with(r, new) else (503, {}, b"")
    )
    log = await queued(world)
    outcome, row = await run(log)
    assert (outcome.status, row.last_http_status) == ("retrying", 503)
    world.tls.handler = knows(world.hook.secret)
    outcome, row = await run(log)
    assert (
        outcome.status == "delivered" and row.attempts == 2 and row.previous_secret_used
    )


async def test_a_response_erased_after_the_refusal_is_not_sent_again(
    world, monkeypatch
):
    await rotate(world)
    world.tls.handler = knows(world.hook.secret)
    log = await queued(world)
    responses = service()._responses
    real = responses.workspace_response

    async def erased_once_sent(*args, **kwargs):
        return None if world.tls.requests else await real(*args, **kwargs)

    monkeypatch.setattr(responses, "workspace_response", erased_once_sent)
    outcome, row = await run(log)
    assert outcome.status == "gone" and row is None
    assert len(world.tls.requests) == 1


async def test_a_secret_stopped_after_the_refusal_is_not_used(world, monkeypatch):
    await rotate(world)
    log = await queued(world)
    post = service()._post

    async def stopped_while_it_answers(*args):
        try:
            return await post(*args)
        finally:
            await stop(world)

    monkeypatch.setattr(service(), "_post", stopped_while_it_answers)
    world.tls.handler = knows(world.hook.secret)
    outcome, _row = await run(log)
    assert outcome.status == "failed" and len(world.tls.requests) == 1


def while_the_body_is_built(world, monkeypatch, change):
    """``change()`` happens after the webhook was read for an attempt and before
    anything is sent."""
    responses = service()._responses
    real, done = responses.workspace_response, []

    async def changed_meanwhile(*args, **kwargs):
        response = await real(*args, **kwargs)
        if not done:
            done.append(await change())
        return response

    monkeypatch.setattr(responses, "workspace_response", changed_meanwhile)
    return done


async def test_a_secret_stopped_while_the_body_was_built_signs_nothing(
    world, monkeypatch
):
    log = await queued(world)

    async def rotated_and_stopped():
        new = await rotate(world)
        await stop(world)
        return new

    made = while_the_body_is_built(world, monkeypatch, rotated_and_stopped)
    world.tls.handler = knows()
    await run(log)
    (request,) = world.tls.requests
    assert signed_with(request, made[0])
    assert not signed_with(request, world.hook.secret)


async def test_an_address_saved_while_the_body_was_built_is_the_one_used(
    world, monkeypatch
):
    log = await queued(world)
    while_the_body_is_built(
        world,
        monkeypatch,
        lambda: update(world, url="https://case.example.org/v2/hooks"),
    )
    outcome, _row = await run(log)
    assert outcome.status == "delivered"
    assert [r.target for r in world.tls.requests] == ["/v2/hooks"]


def while_the_receiver_answers(world, monkeypatch, *changes):
    """Each of ``changes`` happens during one request, in order."""
    post, left = service()._post, list(changes)

    async def changed_meanwhile(*args):
        try:
            return await post(*args)
        finally:
            if left:
                await left.pop(0)()

    monkeypatch.setattr(service(), "_post", changed_meanwhile)


@pytest.mark.parametrize("rotated_before", [False, True])
async def test_a_secret_replaced_while_the_receiver_answered_is_tried_too(
    world, monkeypatch, rotated_before
):
    """The receiver was given the new secret first: it refuses the one that was
    in use when the request left, and takes the one that is by now."""
    if rotated_before:
        await rotate(world)
    log = await queued(world)
    made = []

    async def replaced():
        made.append(await rotate(world))

    while_the_receiver_answers(world, monkeypatch, replaced)
    world.tls.handler = lambda request: knows(*made)(request)
    outcome, row = await run(log)
    assert outcome.status == "delivered" and len(world.tls.requests) == 2
    # it is the secret in use, not a replaced one
    assert row.previous_secret_used is False


async def test_a_refused_delivery_is_sent_to_an_address_saved_meanwhile(
    world, monkeypatch
):
    log = await queued(world)
    while_the_receiver_answers(
        world,
        monkeypatch,
        lambda: update(world, url="https://case.example.org/v2/hooks"),
    )
    world.tls.handler = lambda request: (
        (200, {}, b"") if request.target == "/v2/hooks" else (404, {}, b"")
    )
    outcome, _row = await run(log)
    assert outcome.status == "delivered"
    first, second = world.tls.requests
    assert signed_with(first, world.hook.secret)
    assert signed_with(second, world.hook.secret)


@pytest.mark.parametrize(
    "moment", [while_the_body_is_built, while_the_receiver_answers]
)
async def test_a_new_address_does_not_get_what_was_built_for_the_one_before(
    world, monkeypatch, moment
):
    """Saved in one go with other questions, or with another format: it was never
    meant to get the answer that was taken out, and may not take the old body."""
    log = await queued(world)
    new = "https://case.example.org/v2/hooks"
    fields = [{"source": "age"}]
    moment(world, monkeypatch, lambda: update(world, url=new, fields=fields))
    world.tls.handler = lambda request: (
        (200, {}, b"") if request.target == "/v2/hooks" else (410, {}, b"")
    )
    outcome, row = await run(log)
    assert outcome.status == "retrying" and row.last_error_code == "webhook_changed"
    assert "/v2/hooks" not in [r.target for r in world.tls.requests]
    world.tls.requests.clear()
    outcome, row = await run(row)
    assert outcome.status == "delivered" and row.last_error_code is None
    (request,) = world.tls.requests
    assert request.target == "/v2/hooks"
    assert list(json.loads(request.body)["data"]) == ["age"]


async def test_the_old_body_is_not_sent_once_the_webhook_has_the_signed_format(
    world, monkeypatch
):
    def legacy(document):
        document.format = "legacy_list"

    await container.form_webhook_repo().change(
        world.workspace.id, world.form.form_id, world.hook.id, legacy
    )
    log = await queued(world)
    while_the_body_is_built(
        world, monkeypatch, lambda: update(world, format="envelope")
    )
    _outcome, row = await run(log)
    assert row.last_error_code == "webhook_changed" and world.tls.requests == []
    outcome, _row = await run(row)
    assert outcome.status == "delivered"
    assert "data" in json.loads(world.tls.requests[0].body)


@pytest.mark.parametrize("rotated_before", [False, True])
async def test_a_refusal_stands_when_the_webhook_was_switched_off_meanwhile(
    world, monkeypatch, rotated_before
):
    """It was sent, so the log does not say that nothing was."""
    if rotated_before:
        await rotate(world)
    log = await queued(world)
    while_the_receiver_answers(world, monkeypatch, lambda: update(world, enabled=False))
    world.tls.handler = knows()
    outcome, row = await run(log)
    assert outcome.status == "failed" and len(world.tls.requests) == 1
    assert (row.last_error_code, row.last_http_status) == ("http_4xx", 401)


async def test_an_attempt_ends_however_often_the_secret_is_replaced(world, monkeypatch):
    log = await queued(world)
    while_the_receiver_answers(world, monkeypatch, *[lambda: rotate(world)] * 12)
    world.tls.handler = knows()
    outcome, _row = await run(log)
    assert outcome.status == "failed"
    assert len(world.tls.requests) == MAX_REQUESTS == 7


async def test_an_old_secret_signs_for_the_host_it_was_used_with_only(world, lines):
    """The receiver at another address never had it: with it, that one could
    hand its deliveries on to the old receiver as if they came from us."""
    await rotate(world)
    await update(world, url="https://elsewhere.example.net/hooks")
    assert (await shown(world)).previous_secret_until is None
    world.tls.handler = knows()
    target = await service()._targets.of(await stored(world))
    assert target.host == "elsewhere.example.net" and target.previous == ()
    # another path on the same host is the same receiver
    await update(world, url="https://case.example.org/v2/hooks")
    assert (await shown(world)).previous_secret_until is not None
    world.tls.handler = knows(world.hook.secret)
    outcome, _row = await deliver(world)
    assert outcome.status == "delivered"


async def test_an_old_secret_that_cannot_be_read_is_skipped(world, lines):
    lost = await rotate(world)
    await rotate(world)

    def break_the_newest(document):
        document.previous_secrets[0].sealed = "not a sealed value"

    await container.form_webhook_repo().change(
        world.workspace.id, world.form.form_id, world.hook.id, break_the_newest
    )
    world.tls.handler = knows(world.hook.secret)
    outcome, _row = await deliver(world)
    assert outcome.status == "delivered" and len(world.tls.requests) == 2
    assert not any(signed_with(r, lost) for r in world.tls.requests)
    assert any(world.hook.id in line and "unreadable" in line for line in lines)


async def test_the_daily_purge_forgets_the_old_secrets_whose_time_is_over(
    world, monkeypatch
):
    await rotate(world)
    assert await service().purge_expired() == 0
    assert len((await stored(world)).previous_secrets) == 1
    monkeypatch.setattr(service(), "_clock", lambda: utcnow() + dt.timedelta(hours=25))
    # what it returns is still the number of log rows
    assert await service().purge_expired() == 0
    assert (await stored(world)).previous_secrets == []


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
    target = await service()._targets.of(row)
    assert service()._targets.secret(target) == made[0]
    assert service()._targets.previous_secrets(target) == [world.hook.secret]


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


# --------------------------------------------------------- a secret of your own


async def test_a_secret_can_be_entered_and_is_never_returned(world, lines):
    created = await make_webhook(world.workspace, world.form, ["name"], secret=OWN)
    assert created.has_secret and not hasattr(created, "secret")
    assert OWN not in created.model_dump_json()
    row = await container.form_webhook_repo().get_by_id(created.id)
    assert OWN not in json.dumps(row.model_dump(mode="json"))
    await service().delete_webhook(
        world.workspace.id, world.form.form_id, world.hook.id, testUser
    )
    world.tls.handler = knows(OWN)
    outcome, _row = await deliver(world)
    assert outcome.status == "delivered" and len(world.tls.requests) == 1
    assert not any(OWN in line for line in lines)


async def test_entering_another_secret_keeps_the_one_before_for_a_day(world):
    answer = await update(world, secret=OWN)
    assert OWN not in answer.model_dump_json() and answer.previous_secret_until
    world.tls.handler = knows(world.hook.secret)
    outcome, row = await deliver(world)
    assert outcome.status == "delivered" and row.previous_secret_used
    assert signed_with(world.tls.requests[0], OWN)
    last, *_rest = await service().list_audit(
        world.workspace.id, world.form.form_id, testUser
    )
    assert (last.event, last.changed) == ("updated", ["secret"])


async def test_an_empty_secret_or_the_same_one_changes_nothing(world):
    await update(world, secret=OWN)
    before = await stored(world)
    for secret in ("", None, OWN):
        await update(world, secret=secret)
    assert await stored(world) == before


@pytest.mark.parametrize(
    "secret",
    [
        "x" * 23,
        "x" * 257,
        # long enough, and guessed offline from one signed delivery
        "x" * 24,
        "passwordpasswordpassword",
        "passwordpasswordpasswordpass",
        "abcdefghabcdefghabcdefgh",
        "has a space in the middle of it",
        "ends-with-a-line-break-012345\n",
        "a-letter-outside-ascii-é-01234567",
    ],
)
async def test_a_weak_or_ambiguous_secret_is_refused_without_repeating_it(
    client: AsyncClient, world, lines, secret
):
    base = (
        f"/api/v1/workspaces/{world.workspace.id}/forms/{world.form.form_id}/webhooks"
    )
    for answer in (
        await client.post(
            base,
            json={"url": "https://case.example.org/h", "secret": secret},
            cookies=_cookies(testUser),
        ),
        await client.patch(
            f"{base}/{world.hook.id}",
            json={"secret": secret},
            cookies=_cookies(testUser),
        ),
    ):
        assert answer.status_code == 422, answer.text
        assert "invalid_secret" in answer.text and secret.strip() not in answer.text
    assert not any(secret.strip() in line for line in lines)
    assert (await stored(world)).previous_secrets == []


async def test_a_request_that_does_not_fit_is_refused_without_repeating_the_secret(
    client: AsyncClient, world, lines
):
    """The framework's own error about a missing field holds the whole body."""
    base = (
        f"/api/v1/workspaces/{world.workspace.id}/forms/{world.form.form_id}/webhooks"
    )
    for body in (
        {"secret": OWN},
        {"url": "", "secret": OWN},
        {"url": "https://case.example.org/h", "secret": [OWN]},
    ):
        answer = await client.post(base, json=body, cookies=_cookies(testUser))
        assert answer.status_code == 422, answer.text
        assert OWN not in answer.text
    assert not any(OWN in line for line in lines)


@pytest.mark.parametrize(
    "secret",
    [
        "k3Y9-qL2_vZ8+wR5!mN7@tP4",
        "".join(chr(0x21 + (i * 37 + (i >> 3)) % 94) for i in range(256)),
        "!\"#$%&'()*+,-./:;<=>?@[]^_`{|}~",
    ],
)
async def test_every_other_visible_character_is_fine(world, secret):
    await update(world, secret=secret)
    world.tls.handler = knows(secret)
    outcome, _row = await deliver(world)
    assert outcome.status == "delivered" and len(world.tls.requests) == 1


async def test_only_a_generated_secret_is_in_an_answer(client: AsyncClient, world):
    base = (
        f"/api/v1/workspaces/{world.workspace.id}/forms/{world.form.form_id}/webhooks"
    )
    address = {"url": "https://case.example.org/h", "fields": [{"source": "name"}]}

    async def secret_in(method, path, body=None):
        answer = await client.request(
            method, path, json=body, cookies=_cookies(testUser)
        )
        assert answer.status_code in (200, 201), answer.text
        return answer.json().get("secret", "no such key")

    assert (await secret_in("POST", base, address)).startswith("whsec_")
    assert await secret_in("POST", base, {**address, "secret": OWN}) == "no such key"
    one = f"{base}/{world.hook.id}"
    assert await secret_in("PATCH", one, {"secret": OWN}) == "no such key"
    assert (await secret_in("POST", f"{one}/rotate-secret")).startswith("whsec_")
    assert await secret_in("POST", f"{one}/stop-old-secrets") == "no such key"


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
    assert service()._targets.url(service()._targets.of_own(row)) == URL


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
