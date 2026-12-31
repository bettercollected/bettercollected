"""What a signed delivery says about where it comes from: the workspace, the form
and the chosen questions, after the fields it always had. None of it is an answer,
and what cannot be read never stops a delivery. Everything here is synthetic."""

import datetime as dt
import json
from types import SimpleNamespace

import pytest
from common.models.standard_form import StandardForm, StandardFormSettings
from common.records import RecordId
from loguru import logger

from backend.app.container import container
from backend.app.models.dtos.settings_patch import SettingsPatchDto
from backend.app.models.workspace import WorkspaceFormSettings
from backend.app.schemas.workspace import WorkspaceDocument
from backend.app.repositories.postgres.forms import PostgresFormRepository
from backend.app.schemas.webhook import FormWebhookDocument
from backend.app.schemas.workspace_form import WorkspaceFormDocument
from backend.app.services.registration import body as body_builder
from backend.app.services.webhooks import context, payload
from backend.app.services.webhooks.service import FieldDto, WebhookUpdateDto
from backend.config import settings
from backend.db.models import WorkspaceFormRow
from tests.app.controllers.data import testUser
from tests.app.registration.helpers import ANSWERS, FIELDS, submit
from tests.app.webhooks.helpers import ENVELOPE, logs_of, make_webhook
from tests.app.webhooks.test_new_question_types import NEW_FIELDS

NAME = {"title": "Full name", "type": "short_text", "hidden": False}


def quoting(before, after="", **quoted):
    """A rich title that quotes an earlier answer between two texts."""
    attrs = {"kind": "field", "pipeKey": "name", "label": "Full name", **quoted}
    parts = [
        {"type": "text", "text": before},
        {"type": "answerPipe", "attrs": attrs},
        {"type": "text", "text": after},
    ]
    parts = [part for part in parts if part.get("text") != ""]
    return {"type": "doc", "content": [{"type": "paragraph", "content": parts}]}


def standard_form(fields=FIELDS, title="Intake", language=None, hidden=None):
    return StandardForm(
        builder_version="v2",
        title=title,
        settings=StandardFormSettings(language=language),
        hidden_fields=hidden,
        fields=[
            {
                "id": "s1",
                "type": "slide",
                "index": 0,
                "properties": {"fields": fields},
            }
        ],
    )


async def make_form(workspace, *, published=True, **values):
    service = container.workspace_form_service()
    form = await service.create_form(workspace.id, standard_form(**values), testUser)
    if published:
        await service.publish_form(workspace.id, form.form_id, testUser)
    return form


@pytest.fixture()
async def setup(workspace, webhooks_on, memory_jobs, tls, monkeypatch):
    monkeypatch.setattr(settings.api_settings, "CLIENT_URL", "https://forms.example/")
    return SimpleNamespace(workspace=workspace, tls=tls)


@pytest.fixture()
def lines():
    seen = []
    handler = logger.add(lambda message: seen.append(str(message)), level="DEBUG")
    yield seen
    logger.remove(handler)


async def submitted(setup, form, **values):
    """A response and the row of the one delivery it queued."""
    response = await submit(setup.workspace, form, **values)
    (row,) = [r for r in await logs_of(form) if r.response_id == response.response_id]
    return response, row


async def sent_for(setup, row):
    outcome = await container.webhook_service().run_delivery(str(row.id))
    assert outcome.status == "delivered"
    return json.loads(setup.tls.requests[-1].body)


# ----------------------------------------------------------- the whole body


async def test_the_body_of_a_submission(setup):
    form = await make_form(setup.workspace, language="nl", hidden=["source"])
    chosen = ["source", "people", FieldDto(source="name", key="full_name")]
    await make_webhook(setup.workspace, form, chosen)
    response, row = await submitted(setup, form, hidden={"source": "newsletter"})
    sent = await sent_for(setup, row)
    slug = setup.workspace.workspace_name
    expected = {
        "event": "submission",
        "delivery_id": str(row.id),
        "form_id": form.form_id,
        "response_id": response.response_id,
        "submitted_at": sent["submitted_at"],
        "data": {
            "source": "newsletter",
            "people": [{"pname": "Bo", "pyears": 3}, {"pname": "Cy", "pyears": None}],
            "full_name": "Ada Example",
        },
        "workspace": {"id": str(setup.workspace.id), "slug": slug},
        "form": {
            "slug": "intake",
            "title": "Intake",
            "url": f"https://forms.example/{slug}/forms/intake",
            "language": "nl",
            "version": 1,
        },
        # the form's order, whatever the order they were chosen in; what came
        # with the link last
        "questions": {
            "full_name": NAME,
            "people": {
                "title": "People",
                "type": "group",
                "hidden": False,
                "questions": {
                    "pname": {**NAME, "title": "Person name"},
                    "pyears": {"title": "Years", "type": "number", "hidden": False},
                },
            },
            "source": {"title": "source", "type": "short_text", "hidden": True},
        },
    }
    # the order too: what a delivery had before comes first, as it was
    (request,) = setup.tls.requests
    compact = json.dumps(expected, ensure_ascii=False, separators=(",", ":"))
    assert request.body == compact.encode()
    # nothing of the questions that were not chosen, their titles included
    for text in ("Your story", "Birth date", "ada@example.test"):
        assert text.encode() not in request.body


async def test_a_test_event_says_the_same(setup):
    form = await make_form(setup.workspace, language="nl", hidden=["source"])
    hook = await make_webhook(setup.workspace, form, ["name", "people", "source"])
    _response, row = await submitted(setup, form)
    real = await sent_for(setup, row)
    queued = await container.webhook_service().send_test(
        setup.workspace.id, form.form_id, hook.id, testUser
    )
    test = await sent_for(setup, queued)
    assert test["event"] == "test" and list(test) == list(real) == ENVELOPE
    for part in ("workspace", "form", "questions"):
        assert test[part] == real[part], part


async def test_a_form_that_was_never_published_has_no_version_yet(setup):
    form = await make_form(setup.workspace, published=False, title="Draft")
    hook = await make_webhook(setup.workspace, form, ["name"])
    queued = await container.webhook_service().send_test(
        setup.workspace.id, form.form_id, hook.id, testUser
    )
    sent = await sent_for(setup, queued)
    assert sent["form"]["title"] == "Draft" and sent["form"]["version"] is None
    assert sent["form"]["language"] is None  # the form has none set


# ---------------------------------------------------------------- the switch


async def switched(setup, form, hook, on):
    return await container.webhook_service().update_webhook(
        setup.workspace.id, form.form_id, hook.id, WebhookUpdateDto(send_context=on), testUser
    )


async def test_a_webhook_saved_before_the_switch_keeps_its_body(setup):
    # what an older release stored has no such key, which reads as off
    assert FormWebhookDocument.model_fields["send_context"].default is False
    form = await make_form(setup.workspace)
    hook = await make_webhook(setup.workspace, form, ["name"])
    repo = container.form_webhook_repo()
    row = await repo.get(setup.workspace.id, form.form_id, hook.id)
    stored = row.model_dump(mode="json")
    stored.pop("send_context")
    await repo.save(FormWebhookDocument.model_validate(stored))
    _response, row = await submitted(setup, form)
    sent = await sent_for(setup, row)
    assert list(sent) == ENVELOPE[:6] and sent["data"] == {"name": "Ada Example"}
    queued = await container.webhook_service().send_test(
        setup.workspace.id, form.form_id, hook.id, testUser
    )
    assert list(await sent_for(setup, queued)) == ENVELOPE[:6]


async def test_the_context_is_turned_on_and_off_per_webhook(setup):
    form = await make_form(setup.workspace)
    hook = await make_webhook(setup.workspace, form, ["name"], send_context=False)
    service = container.webhook_service()
    (listed,) = await service.list_webhooks(setup.workspace.id, form.form_id, testUser)
    assert listed.send_context is False
    _response, row = await submitted(setup, form)
    assert list(await sent_for(setup, row)) == ENVELOPE[:6]

    answer = await switched(setup, form, hook, True)
    assert answer.send_context is True
    _response, row = await submitted(setup, form)
    assert list(await sent_for(setup, row)) == ENVELOPE

    await switched(setup, form, hook, False)
    _response, row = await submitted(setup, form)
    assert list(await sent_for(setup, row)) == ENVELOPE[:6]
    audit = await service.list_audit(setup.workspace.id, form.form_id, testUser)
    assert [a.changed for a in audit].count(["send_context"]) == 2
    # asking for what it already is writes nothing
    await switched(setup, form, hook, False)
    audit = await service.list_audit(setup.workspace.id, form.form_id, testUser)
    assert [a.changed for a in audit].count(["send_context"]) == 2


async def test_a_new_webhook_has_it_on(setup):
    form = await make_form(setup.workspace)
    hook = await make_webhook(setup.workspace, form, ["name"])
    assert hook.send_context is True


# ------------------------------------------------------- which form it tells


async def test_the_version_is_that_of_the_form_whose_questions_are_told(
    setup, monkeypatch
):
    form = await make_form(setup.workspace)
    await make_webhook(setup.workspace, form, ["name"])
    _response, row = await submitted(setup, form)
    service = container.workspace_form_service()
    renamed = [{**FIELDS[0], "title": "Your name"}, *FIELDS[1:]]
    await service.update_form(
        setup.workspace.id, RecordId(form.form_id), standard_form(renamed), testUser
    )
    await service.publish_form(setup.workspace.id, form.form_id, testUser)

    # the version it was given on is gone: the latest one is told, with its number
    async def gone(self, form_id, version):
        return None

    monkeypatch.setattr(PostgresFormRepository, "get_form_by_by_version", gone)
    sent = await sent_for(setup, row)
    assert sent["questions"] == {"name": {**NAME, "title": "Your name"}}
    assert sent["form"]["version"] == 2


async def test_it_tells_the_version_that_was_answered_and_the_present_address(setup):
    form = await make_form(setup.workspace, language="nl")
    await make_webhook(setup.workspace, form, ["name"])
    _response, row = await submitted(setup, form)
    # before it is sent, the form is changed, published again and renamed
    service = container.workspace_form_service()
    renamed = [{**FIELDS[0], "title": "Your name"}, *FIELDS[1:]]
    await service.update_form(
        setup.workspace.id,
        RecordId(form.form_id),
        standard_form(renamed, title="Aanvraag", language="en"),
        testUser,
    )
    await service.publish_form(setup.workspace.id, form.form_id, testUser)
    await container.form_service().patch_settings_in_workspace_form(
        setup.workspace.id,
        form.form_id,
        SettingsPatchDto(custom_url="aanvraag"),
        testUser,
    )
    present = {
        "slug": "aanvraag",
        "url": f"https://forms.example/{setup.workspace.workspace_name}/forms/aanvraag",
    }
    sent = await sent_for(setup, row)
    assert sent["form"] == {
        **present,
        "title": "Intake",
        "language": "nl",
        "version": 1,
    }
    assert sent["questions"] == {"name": NAME}
    # the next one is given on the new version
    _response, row = await submitted(setup, form)
    sent = await sent_for(setup, row)
    assert sent["form"] == {
        **present,
        "title": "Aanvraag",
        "language": "en",
        "version": 2,
    }
    assert sent["questions"] == {"name": {**NAME, "title": "Your name"}}


async def test_the_slug_is_the_one_in_the_webhooks_own_workspace(setup, workspace_1):
    form = await make_form(setup.workspace)
    await make_webhook(setup.workspace, form, ["name"])
    repo = container.workspace_form_repo()
    own = await repo.find_workspace_form(setup.workspace.id, form.form_id)
    # the older of the two: the one that is found by the form alone
    elsewhere = await repo.save_document(
        WorkspaceFormDocument(
            workspace_id=workspace_1.id,
            form_id=form.form_id,
            user_id="u1",
            settings=WorkspaceFormSettings(custom_url="elsewhere"),
            created_at=own.created_at - dt.timedelta(days=1),
        )
    )
    assert (await repo.one(WorkspaceFormRow.form_id == form.form_id)).id == elsewhere.id
    _response, row = await submitted(setup, form)
    sent = await sent_for(setup, row)
    assert sent["workspace"]["id"] == str(setup.workspace.id)
    assert sent["form"]["slug"] == "intake"


IN_USE = {
    "is_pro": True,
    "custom_domain": "forms.acme.example",
    "custom_domain_verified": True,
}


@pytest.mark.parametrize(
    "changed, link",
    [
        ({}, "https://forms.acme.example/forms/intake"),
        ({"custom_domain_verified": False}, "https://forms.example/acme/forms/intake"),
        ({"custom_domain_disabled": True}, "https://forms.example/acme/forms/intake"),
        ({"is_pro": False}, "https://forms.example/acme/forms/intake"),
        ({"custom_domain": None}, "https://forms.example/acme/forms/intake"),
    ],
)
def test_the_link_is_on_the_own_domain_while_that_is_in_use(monkeypatch, changed, link):
    monkeypatch.setattr(settings.api_settings, "CLIENT_URL", "https://forms.example")
    workspace = WorkspaceDocument(workspace_name="acme", **{**IN_USE, **changed})
    assert context.form_link(workspace, "intake") == link


def test_no_name_can_end_the_links_path(monkeypatch):
    monkeypatch.setattr(settings.api_settings, "CLIENT_URL", "https://forms.example")
    workspace = WorkspaceDocument(workspace_name="a/b?c")
    link = context.form_link(workspace, "in take#1")
    assert link == "https://forms.example/a%2Fb%3Fc/forms/in%20take%231"


async def test_a_form_without_a_slug_is_found_by_its_id(setup):
    form = await make_form(setup.workspace)
    await make_webhook(setup.workspace, form, ["name"])
    repo = container.workspace_form_repo()
    stored = await repo.find_workspace_form(setup.workspace.id, form.form_id)
    stored.settings.custom_url = None
    await repo.save(stored)
    _response, row = await submitted(setup, form)
    sent = await sent_for(setup, row)
    assert sent["form"]["slug"] == form.form_id
    assert sent["form"]["url"].endswith(f"/forms/{form.form_id}")


# --------------------------------------------------------------- questions


def test_the_questions_are_those_of_the_data_in_the_forms_order():
    internal = {"id": "note", "type": "short_text", "title": "Note", "internal": True}
    form = standard_form([*FIELDS, *NEW_FIELDS, internal], hidden=["source"])
    sendable = [v.source for v in body_builder.mappable(form) if v.source != "upload"]
    # chosen in another order, with what the form does not have (any more)
    mapping = [(s, f"k_{s}") for s in reversed(sendable + ["note", "gone"])]
    questions = context.questions_of(form, mapping)
    assert set(questions) == set(payload.sample_data(form, mapping))
    assert {key[2:]: question["type"] for key, question in questions.items()} == {
        "name": "short_text",
        "story": "long_text",
        "mail": "email",
        "age": "number",
        "agree": "yes_no",
        "born": "date",
        "colour": "multiple_choice",
        "colours": "multiple_choice",
        "people": "group",
        "at": "time",
        "day": "day",
        "price": "currency",
        "stay": "date_range",
        "labels": "tags",
        "source": "short_text",
    }
    asked = [
        f["id"] for f in [*FIELDS, *NEW_FIELDS] if f["id"] not in ("upload", "intro")
    ]
    assert list(questions) == [f"k_{source}" for source in [*asked, "source"]]
    assert [k for k, question in questions.items() if question["hidden"]] == [
        "k_source"
    ]


async def test_a_title_that_quotes_an_answer_never_holds_it(setup):
    city = {
        "id": "city",
        "type": "short_text",
        "title": quoting("Thanks ", ", where do you live?", fallback="there"),
    }
    form = await make_form(setup.workspace, fields=[*FIELDS, city])
    await make_webhook(setup.workspace, form, ["city"])
    answers = {**ANSWERS, "city": {"type": "text", "text": "Utrecht"}}
    _response, row = await submitted(setup, form, answers=answers)
    sent = await sent_for(setup, row)
    # the name of what it quotes, as the dashboard shows the question
    title = "Thanks Full name, where do you live?"
    assert sent["questions"]["city"]["title"] == title
    assert sent["data"] == {"city": "Utrecht"}
    assert b"Ada Example" not in setup.tls.requests[-1].body


@pytest.mark.parametrize(
    "title, told",
    [
        ("  Full name  ", "Full name"),
        (
            {"type": "doc", "content": [{"type": "text", "text": "Full name"}]},
            "Full name",
        ),
        # a quoted hidden field, and one that lost its label: by its key
        (quoting("From ", "?", kind="hidden", pipeKey="utm", label="utm"), "From utm?"),
        (quoting("Hi ", "", label=""), "Hi name"),
        (quoting("", "", label=None, pipeKey=None), "q"),
        ({"type": "doc", "content": [{"type": "answerPipe", "attrs": "odd"}]}, "q"),
        (
            {"type": "doc", "content": [{"type": "text", "text": "Age", "content": 1}]},
            "Age",
        ),
        (
            {
                "type": "doc",
                "content": [
                    {"type": "paragraph", "content": [{"type": "text", "text": text}]}
                    for text in ("Your name", "As in your passport")
                ],
            },
            "Your name As in your passport",
        ),
        # no title: the question's id, as the webhook's settings show it
        (None, "q"),
        ("x" * 300, "x" * 200),
    ],
)
def test_titles(title, told):
    form = standard_form([{"id": "q", "type": "short_text", "title": title}])
    assert context.questions_of(form, [("q", "q")])["q"]["title"] == told


def test_a_question_from_before_rich_titles_has_its_text_elsewhere():
    old = {"id": "q", "type": "short_text", "title": None, "value": "Your name"}
    questions = context.questions_of(standard_form([old]), [("q", "q")])
    assert questions["q"]["title"] == "Your name"


# ------------------------------------------------- it never stops a delivery


async def broken(*_args):
    raise RuntimeError("detail of the database")


async def nothing(*_args):
    return None


@pytest.mark.parametrize("read", [broken, nothing])
async def test_what_cannot_be_read_is_null(setup, monkeypatch, lines, read):
    form = await make_form(setup.workspace)
    await make_webhook(setup.workspace, form, ["name"])
    _response, row = await submitted(setup, form)
    part = container.webhook_service()._context
    monkeypatch.setattr(part, "_workspaces", SimpleNamespace(find_by_id=read))
    monkeypatch.setattr(
        part, "_workspace_forms", SimpleNamespace(find_workspace_form=read)
    )
    sent = await sent_for(setup, row)
    assert sent["workspace"] == {"id": str(setup.workspace.id), "slug": None}
    assert sent["form"] == {
        "slug": None,
        "title": "Intake",
        "url": None,
        "language": None,
        "version": 1,
    }
    assert sent["questions"] == {"name": NAME} and sent["data"] == {
        "name": "Ada Example"
    }
    # the log names the webhook and the kind of error, not what it said
    told = [line for line in lines if "goes without" in line]
    assert len(told) == (2 if read is broken else 0)
    assert all("RuntimeError" in line for line in told)
    assert not any("detail of the database" in line for line in lines)


async def test_a_question_that_cannot_be_named_is_sent_all_the_same(
    setup, monkeypatch, lines
):
    form = await make_form(setup.workspace)
    await make_webhook(setup.workspace, form, ["name"])
    _response, row = await submitted(setup, form)

    def odd(*_args):
        raise TypeError("detail of the form")

    monkeypatch.setattr(context, "questions_of", odd)
    sent = await sent_for(setup, row)
    assert sent["questions"] is None and sent["form"]["title"] == "Intake"
    assert sent["data"] == {"name": "Ada Example"}
    assert any("questions' names" in line and "TypeError" in line for line in lines)
    assert not any("detail of the form" in line for line in lines)


def test_it_never_makes_a_delivery_too_large():
    told = {
        "workspace": {"id": "w", "slug": "acme"},
        "form": {"slug": "intake"},
        "questions": {f"q{i}": {"title": "x" * 200} for i in range(100)},
    }

    def body(size, context):
        return payload.serialize(
            event="submission",
            delivery_id="d",
            form_id="f",
            response_id="r",
            submitted_at=None,
            data={"story": "x" * size},
            context=context,
        )

    assert json.loads(body(1000, told))["questions"] == told["questions"]
    # first without the names of the questions
    large = body(payload.MAX_BODY_BYTES - 1000, told)
    assert len(large) <= payload.MAX_BODY_BYTES
    sent = json.loads(large)
    assert sent["questions"] is None and len(sent["data"]["story"]) > 1_000_000
    assert sent["workspace"] == told["workspace"] and sent["form"] == told["form"]
    # the largest there could be before is sent as it was, a larger one is refused
    largest = payload.MAX_BODY_BYTES - len(body(0, None))
    assert len(body(largest, None)) == payload.MAX_BODY_BYTES
    assert body(largest, told) == body(largest, None)
    assert len(body(largest + 1, told)) == payload.MAX_BODY_BYTES + 1
