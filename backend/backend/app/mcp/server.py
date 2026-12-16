"""BetterCollected's MCP server (plan §2.5) — forms as tools for any LLM.

Transport: stateless streamable-HTTP, mounted at /mcp on the main FastAPI
app. Auth: workspace-scoped API keys as Bearer tokens (see
services/ai/api_keys.py) and, while ``MCP_OAUTH_ENABLED`` is on, OAuth access
tokens (services/mcp_oauth), which act as an API key of the person who granted
them; a pure-ASGI middleware resolves the caller into a contextvar the tools
read. Every call lands in the MCP audit log.

Tools deliberately reuse the same services/pipelines as the product —
``update_form`` goes through the exact ops engine the builder chat uses.
"""

import functools
import json
import logging
import unicodedata
from contextvars import ContextVar
from importlib.metadata import version as package_version
from typing import Any, Callable, Dict, List, Optional, Tuple

from common.ids import RecordId
from common.models.standard_form import StandardForm
from common.models.user import User
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from starlette.concurrency import run_in_threadpool

from backend.app.exceptions import HTTPException
from backend.app.middlewares.redirects import ADDED_SLASH
from backend.app.models.dtos.request_dtos import AI_PROMPT_MAX_LENGTH, CreateFormWithAI
from backend.app.models.dtos.response_dtos import StandardFormCamelModel
from backend.app.repositories.response_scope import response_scope
from backend.app.schemas.workspace_api_key import WorkspaceAPIKeyDocument
from backend.app.schemas.workspace_form import WorkspaceFormDocument
from backend.app.services.ai.api_keys import APIKeyService
from backend.app.services.api_responses import (
    list_response_summaries,
    response_detail,
)
from backend.app.public_api.auth import rate_limit_mcp
from backend.app.services.api_access import (
    MISSING_SCOPE_CODE,
    SCOPE_PERMISSIONS,
    acting_user,
    audit_key_call,
    key_actor,
    key_may_use_form,
    require_key_may_create,
    require_key_on_form,
    require_key_scope,
    restrict_to_key_visible,
)
from backend.app.services.ai.chat import persist_ops_to_form
from backend.app.services.ai.ops import applied, parse_ops, too_many_ops
from backend.app.services.ai.profile import AIProfileService
from backend.app.services.mcp_oauth.key import OFFLINE_ACCESS, is_oauth_key
from backend.app.services.mcp_oauth.service import (
    ACCESS_PREFIX,
    TOOL_SCOPES,
    api_root,
    grantable_scopes,
    oauth_enabled,
)
from backend.app.services.form_spec.checks import check_spec_document
from backend.app.services.form_spec.service import (
    DOCUMENT_TOO_LARGE,
    MAX_DOCUMENT_BYTES,
)
from backend.app.services.publish_checks import FORM_NOT_PUBLISHABLE


def _c():
    # Resolved at call time: the container imports services this module depends on.
    from backend.app.container import container

    return container


current_api_key: ContextVar[Optional[WorkspaceAPIKeyDocument]] = ContextVar(
    "current_api_key", default=None
)
# Whether the client called .../mcp (the slash added for it): a challenge in a
# tool result names the protected resource metadata of that URL, as the 401's.
_called_bare: ContextVar[bool] = ContextVar("mcp_called_bare", default=False)

# The tool result ``_meta`` key ChatGPT reads to run sign-in again: a list of
# ``WWW-Authenticate`` values (the MCP authorization spec's scope challenge,
# carried inside the JSON-RPC exchange, where there is no HTTP 403).
WWW_AUTHENTICATE_META = "mcp/www_authenticate"


class _ScopeChallenge(ValueError):
    """A refusal of an OAuth token whose grant lacks the scope a tool needs.
    Its text is the refusal every caller gets; ``challenge`` (a
    ``WWW-Authenticate`` value) goes into the tool result's ``_meta``."""

    def __init__(self, message: str, challenge: str):
        super().__init__(message)
        self.challenge = challenge


def _challenge_of(error: Optional[BaseException]) -> Optional[str]:
    while error is not None:
        if isinstance(error, _ScopeChallenge):
            return error.challenge
        error = error.__cause__
    return None


class _BetterCollectedMCP(MCPServer):
    """MCPServer whose tools report a refusal in words, as they always have.

    mcp 2.x passes only ``ToolError`` text to the client and turns any other
    exception into a bare "Error executing tool <name>". The tools here refuse
    with ``ValueError`` (pydantic's ValidationError included) or the product's
    ``HTTPException``; both still reach the client with their message, exactly
    as under mcp 1.x. Anything else is a crash, whose text stays on the server.

    A refusal that carries a scope challenge (``_ScopeChallenge``, OAuth
    tokens only) is the same error result with
    ``_meta["mcp/www_authenticate"]`` added.
    """

    def add_tool(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> None:
        @functools.wraps(fn)
        async def run(*call_args: Any, **call_kwargs: Any) -> Any:
            try:
                return await fn(*call_args, **call_kwargs)
            except (ValueError, HTTPException) as e:
                raise ToolError(str(e)) from e

        super().add_tool(run, *args, **kwargs)

    async def call_tool(self, name: str, arguments: Dict[str, Any], context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as e:
            challenge = _challenge_of(e)
            if challenge is None:
                raise
            # the text the SDK would have sent ("Error executing tool <name>:
            # <refusal>"), as an error result with the challenge beside it
            return CallToolResult(
                content=[TextContent(type="text", text=str(e))],
                is_error=True,
                meta={WWW_AUTHENTICATE_META: [challenge]},
            )


mcp = _BetterCollectedMCP(
    "bettercollected",
    instructions=(
        "BetterCollected is a privacy-first form builder. Tools operate on the "
        "workspace your API key belongs to. Respect the workspace's AI profile "
        "(get_ai_profile) when creating or editing forms."
    ),
    # serverInfo.version: the SDK's version, as mcp 1.x reported by default.
    version=package_version("mcp"),
)

# mcp 2.x logs every refused call's message at INFO. A refusal can quote the
# caller's input (form text from an op), and 1.x never logged it; crashes
# are still logged, at ERROR.
logging.getLogger("mcp.server.mcpserver.server").setLevel(logging.WARNING)


def _hints(
    title: str,
    *,
    read_only: bool,
    destructive: bool,
    idempotent: Optional[bool] = None,
    open_world: bool = False,
) -> Dict[str, Any]:
    """The arguments of ``mcp.tool()``: a title and the behaviour hints as
    explicit booleans (OpenAI's app review requires ``readOnlyHint``,
    ``destructiveHint`` and ``openWorldHint`` on every tool). ``open_world``
    only for what reaches beyond the private workspace: publishing makes a form
    public. Each tool keeps ``@mcp.tool(...)`` itself, which the call-site
    checks (tests/app/services/test_*_call_sites.py) look for."""
    return {
        "title": title,
        "annotations": ToolAnnotations(
            title=title,
            read_only_hint=read_only,
            destructive_hint=destructive,
            idempotent_hint=idempotent,
            open_world_hint=open_world,
        ),
    }


async def _key(
    scope: str, creates: Optional[str] = None
) -> WorkspaceAPIKeyDocument:
    """The calling key, after its rate limit (the public API's budgets: per key
    and per workspace, counted for MCP on their own) and its scope.

    ``creates``: the name of the tool, for a tool that makes a form, which a key
    limited to a list of forms may not (403 ``key_form_scope``; the refusal is
    audited under that name)."""
    key = current_api_key.get()
    if key is None:
        raise ValueError("Not authenticated")
    try:
        await rate_limit_mcp(key)
        await require_key_scope(key, scope)
        if creates:
            require_key_may_create(key)
    except HTTPException as e:
        if creates and e.status_code == 403:
            await _audit(creates, False, _error_text(e))
        # Our HTTPException carries the message in `content`, which str() drops
        # — re-raise as ValueError so the MCP client sees why it was denied.
        challenge = await _scope_challenge(key, scope, e)
        if challenge:
            # an OAuth token without the scope: the same text, and the client
            # is told which scope to sign in again for
            raise _ScopeChallenge(_error_text(e), challenge) from e
        raise ValueError(_error_text(e)) from e
    return key


def _acting_user(key: WorkspaceAPIKeyDocument) -> User:
    return acting_user(key)


# The longest detail an audit entry keeps (an error list can be long).
AUDIT_DETAIL_MAX = 500


async def _audit(tool: str, ok: bool, detail: str = "") -> None:
    key = current_api_key.get()
    if key is not None:
        detail = str(detail or "")
        if len(detail) > AUDIT_DETAIL_MAX:
            detail = detail[: AUDIT_DETAIL_MAX - 1] + "…"
        await audit_key_call(key, tool, ok, detail)


async def _workspace_form_ids(
    key: WorkspaceAPIKeyDocument, scope: str = "forms:read"
) -> Dict[str, WorkspaceFormDocument]:
    """The workspace's forms the key's creator holds the permissions of
    ``scope`` on (every form while form-level access is off): a form closed to
    them is not in the result, so a tool answers for it as for one that does not
    exist."""
    docs = await _c().workspace_form_repo().list_in_workspace(key.workspace_id)
    visible = await restrict_to_key_visible(
        key, [str(d.form_id) for d in docs], SCOPE_PERMISSIONS[scope]
    )
    keep = set(visible)
    return {d.form_id: d for d in docs if str(d.form_id) in keep}


def _require_form_in_workspace(form_id: str, workspace_forms: Dict[str, Any]) -> None:
    if form_id not in workspace_forms:
        raise ValueError(f"Form '{form_id}' does not exist in this workspace.")


async def _require_form(key: WorkspaceAPIKeyDocument, scope: str, form_id: str) -> None:
    """The one lookup every tool that works on one form goes through: the form
    is one the key's creator may open (else the text of a form that does not
    exist), and holds what ``scope`` needs on it (else the 403's text). While
    form-level access is off it is the workspace-membership check it was."""
    _require_form_in_workspace(form_id, await _workspace_form_ids(key))
    try:
        await require_key_on_form(key, scope, form_id)
    except HTTPException as e:
        if e.status_code == 404:
            raise ValueError(f"Form '{form_id}' does not exist in this workspace.") from e
        raise ValueError(_error_text(e)) from e


@mcp.tool(**_hints("List forms", read_only=True, destructive=False, idempotent=True))
async def list_forms() -> str:
    """List the workspace's forms: id, title, share slug and publish state."""
    key = await _key("forms:read")
    workspace_forms = await _workspace_form_ids(key)
    forms = await _c().form_repo().get_forms_by_form_ids(list(workspace_forms))
    items = [
        {
            "formId": f.form_id,
            "title": f.title,
            "slug": (
                workspace_forms[f.form_id].settings.custom_url
                if workspace_forms[f.form_id].settings
                else None
            ),
            "published": f.published_at is not None,
        }
        for f in forms
    ]
    await _audit("list_forms", True, f"{len(items)} forms")
    return json.dumps(items)


@mcp.tool(**_hints("Get a form", read_only=True, destructive=False, idempotent=True))
async def get_form(form_id: str) -> str:
    """Get a form's full structure (pages, fields, settings) as JSON."""
    key = await _key("forms:read")
    await _require_form(key, "forms:read", form_id)
    form = await _c().form_repo().get_form_document_by_id(form_id)
    await _audit("get_form", True, form_id)
    return json.dumps(
        StandardFormCamelModel(
            **StandardForm(**form.model_dump()).model_dump()
        ).model_dump(mode="json", by_alias=True, exclude_none=True, exclude={"secrets"})
    )


@mcp.tool(
    **_hints(
        "Create a blank form", read_only=False, destructive=False, idempotent=False
    )
)
async def create_form(title: str, description: str = "") -> str:
    """Create a blank draft form (one empty page) — for building precisely
    with update_form ops. Use create_form_with_ai when you want the platform
    to design the form from a prompt instead."""
    key = await _key("forms:write", creates="create_form")
    import uuid as _uuid

    from common.models.standard_form import (
        LayoutType,
        StandardFieldProperty,
        StandardFormField,
        StandardFormFieldType,
        ThankYouPageField,
        WelcomePageField,
    )

    from backend.app.container import container

    # Mirror the builder's defaultForm (webapp constants/form.ts): forms need a
    # welcome + thank-you page — the responder's post-submit screen renders
    # thankyouPage, and API-born forms must behave like builder-born ones.
    blank = StandardForm(
        title=title,
        description=description or None,
        builder_version="v2",
        welcome_page=WelcomePageField(
            title="", layout=LayoutType.SINGLE_COLUMN_NO_BACKGROUND
        ),
        thankyou_page=[
            ThankYouPageField(layout=LayoutType.SINGLE_COLUMN_NO_BACKGROUND)
        ],
        fields=[
            StandardFormField(
                id=str(_uuid.uuid4()),
                index=0,
                type=StandardFormFieldType.SLIDE,
                properties=StandardFieldProperty(
                    fields=[], layout=LayoutType.SINGLE_COLUMN_NO_BACKGROUND
                ),
            )
        ],
    )
    form = await container.workspace_form_service().create_form(
        workspace_id=key.workspace_id, form=blank, user=_acting_user(key)
    )
    await _audit("create_form", True, form.form_id)
    return json.dumps({"formId": form.form_id, "title": form.title, "published": False})


@mcp.tool(
    **_hints(
        "Create a form with AI", read_only=False, destructive=False, idempotent=False
    )
)
async def create_form_with_ai(prompt: str) -> str:
    """Create a new draft form from a natural-language prompt. Generation is
    grounded in the workspace's AI profile (guidelines + compliance)."""
    key = await _key("forms:write", creates="create_form_with_ai")
    from backend.app.container import container

    if not (prompt or "").strip() or len(prompt) > AI_PROMPT_MAX_LENGTH:
        await _audit("create_form_with_ai", False, "prompt length")
        raise ValueError(
            f"The prompt must be between 1 and {AI_PROMPT_MAX_LENGTH} characters."
        )
    try:
        # the same AI limits as the builder (429 ai_rate_limited /
        # ai_daily_limit), counted for the key's creator and workspace
        form = await container.openai_service().create_form_with_ai(
            workspace_id=key.workspace_id,
            create_form_ai=CreateFormWithAI(prompt=prompt),
            user=_acting_user(key),
        )
    except HTTPException as e:
        # e.g. 403 ai_not_enabled or 429: tell the client why, in words
        content = e.content
        message = content.get("message") if isinstance(content, dict) else content
        await _audit("create_form_with_ai", False, str(message or ""))
        raise ValueError(str(message or "Could not create the form")) from e
    await _audit("create_form_with_ai", True, form.form_id)
    return json.dumps({"formId": form.form_id, "title": form.title, "published": False})


def _http_message(error: HTTPException, fallback: str) -> str:
    content = error.content
    if isinstance(content, dict):
        message = content.get("message") or fallback
        errors = content.get("errors")
        if errors:
            message += " " + json.dumps(errors)
        return message
    return str(content or fallback)


@mcp.tool(**_hints("Outline a form with AI", read_only=True, destructive=False))
async def create_form_outline(prompt: str, document_text: str = "") -> str:
    """Step 1 of two-step AI form creation: the platform's outline of a form
    for a prompt (and optionally the text of a document to base it on):
    title, language, pages with section titles, the questions of each page
    (key, label, type, required, whyWeAsk, choices, validation), show/hide
    rules ("logic") and page jumps ("jumps", "to": a page key or "end").
    Nothing is created. Review or edit the outline, then pass it to
    build_form_from_outline. Same AI opt-in and limits as create_form_with_ai."""
    from backend.app.services.ai.outline_service import (
        DOCUMENT_TEXT_MAX_LENGTH,
        FormOutlineRequest,
    )

    key = await _key("forms:write", creates="create_form_outline")
    if not (prompt or "").strip() or len(prompt) > AI_PROMPT_MAX_LENGTH:
        await _audit("create_form_outline", False, "prompt length")
        raise ValueError(
            f"The prompt must be between 1 and {AI_PROMPT_MAX_LENGTH} characters."
        )
    if len(document_text or "") > DOCUMENT_TEXT_MAX_LENGTH:
        await _audit("create_form_outline", False, "document length")
        raise ValueError(
            f"The document text can be at most {DOCUMENT_TEXT_MAX_LENGTH} characters."
        )
    try:
        outline = await _c().form_outline_service().outline(
            workspace_id=key.workspace_id,
            request=FormOutlineRequest(
                prompt=prompt, document_text=document_text or None
            ),
            user=_acting_user(key),
        )
    except HTTPException as e:
        message = _http_message(e, "Could not outline the form")
        await _audit("create_form_outline", False, message)
        raise ValueError(message) from e
    await _audit("create_form_outline", True, f"{len(outline.pages)} pages")
    return json.dumps({"outline": outline.dump()})


@mcp.tool(
    **_hints(
        "Build a form from an outline",
        read_only=False,
        destructive=False,
        idempotent=False,
    )
)
async def build_form_from_outline(
    outline: Dict[str, Any], fill_gaps: bool = True
) -> str:
    """Step 2: build an outline (from create_form_outline, edited or not)
    into a new draft form, through the same ops engine as update_form, all
    or nothing. With fill_gaps the platform's AI suggests what the outline
    leaves out (choices of a choice question, the "why we ask" reason of an
    identity question); nothing you wrote is changed. Returns the formId,
    quality findings (codes and ids) and notes on what was adjusted."""
    from backend.app.services.ai.outline_service import (
        BuildFromOutlineRequest,
        outline_validation_problems,
    )

    key = await _key("forms:write", creates="build_form_from_outline")
    parsed, problems = outline_validation_problems(outline)
    if parsed is None:
        await _audit("build_form_from_outline", False, "invalid outline")
        raise ValueError("The outline is not valid: " + "; ".join(problems))
    try:
        result = await _c().form_outline_service().build_response(
            workspace_id=key.workspace_id,
            request=BuildFromOutlineRequest(outline=parsed, fill_gaps=fill_gaps),
            user=_acting_user(key),
        )
    except HTTPException as e:
        message = _http_message(e, "Could not build the form")
        await _audit("build_form_from_outline", False, message)
        raise ValueError(message) from e
    await _audit("build_form_from_outline", True, result.form_id)
    return json.dumps(
        {**result.model_dump(by_alias=True, mode="json"), "published": False}
    )


@mcp.tool(**_hints("Edit a form", read_only=False, destructive=True, idempotent=False))
async def update_form(
    form_id: str, ops: List[Dict[str, Any]], atomic: bool = False
) -> str:
    """Edit a form with typed operations — the same pipeline the builder's AI
    chat uses. Reference page/field ids from get_form. Op shapes (camelCase):
    {"op":"add_field","pageId":str,"field":{"title":str,"type":str,"required"?:bool,
    "placeholder"?:str,"choices"?:[str],"steps"?:int,"internal"?:bool},"afterFieldId"?:str,"index"?:int} ·
    ("internal": a staff-only "for office use" field, never shown to respondents;
    logic cannot depend on it; not allowed inside a repeating group)
    (or "groupId" instead of "pageId": add into a repeating group) ·
    {"op":"add_group","pageId":str,"title":str,"itemLabel":str,"minItems":int,"maxItems":int,
    "itemTitle"?:str,"exportLayout"?:"columns"|"rows","fields":[field]} (repeating group:
    questions filled once per item, e.g. per applicant; no nesting, no file_upload inside) ·
    {"op":"update_field","fieldId":str,"patch":{...same keys as field}} (a date question's
    patch may also set "label":str and "dateRules":[{"comparison":"before"|"after"|"on_or_before"|
    "on_or_after","target":"date"|"today"|"field","date"?:"YYYY-MM-DD","fieldId"?:str}], max 5,
    [] clears; "fieldId" is another date question of the same level or the same group) ·
    {"op":"remove_field","fieldId":str} ·
    {"op":"move_field","fieldId":str,"toPageId"?:str,"toGroupId"?:str,"index":int} ·
    {"op":"add_page","index"?:int,"fields"?:[field]} · {"op":"remove_page","pageId":str} ·
    {"op":"update_form_info","title"?:str,"description"?:str} ·
    {"op":"update_form_settings","patch":{"purpose"?:str,"retentionText"?:str,
    "privacyPolicyUrl"?:str,"requireVerifiedIdentity"?:bool,"allowEditingResponse"?:bool,
    "showSubmissionNumber"?:bool,"showReviewPage"?:bool,"allowSaveDraft"?:bool,"draftRetentionDays"?:int}} (trust metadata; "" clears a text value;
    "retentionText" is an internal note respondents never see, it does not set the
    retention period they are told; "allowSaveDraft" lets respondents save a draft and
    continue later, "draftRetentionDays" 1 to 90 keeps it that long, 0 is the default 30) ·
    {"op":"set_field_logic","fieldId":str,"logic":{"action":"SHOW"|"HIDE","operator":"AND"|"OR",
    "conditions":[{"fieldId":str,"comparison":"IS_EQUAL"|"IS_NOT_EQUAL"|"CONTAINS"|"IS_EMPTY"|...,
    "value"?:any}]}|null} (conditional visibility; choice values use the LABEL, yes/no uses "Yes"/"No";
    a repeating group is referenced as a whole: "groupMode":"COUNT"|"ANY"|"ALL", with
    "childFieldId" for ANY/ALL; siblings inside a group refer to the same item) ·
    {"op":"set_option_logic","fieldId":str,"choice":str,"logic":{...as set_field_logic}|null}
    (offer one option of a single/multiple choice or dropdown question only (SHOW) or unless (HIDE)
    earlier answers match; "choice" is the option's label or id; the conditions read EARLIER
    questions of the page level; an answer that selects an option that is not offered is refused;
    null clears) ·
    {"op":"set_option_filter","fieldId":str,"filter":{"fieldId":str,"mapping":[{"when":str,"show":[str]}]}|null}
    (filter this choice question's options by an EARLIER choice question's answer: "filter.fieldId" is
    that question, each row says which of this question's options to offer while its option "when" is
    chosen (labels or ids); several chosen options offer the union; no answer there filters nothing;
    null clears; both refused while the server has choice logic switched off) ·
    {"op":"set_field_rules","fieldId":str,"rules":[{"id":str,"when":{"operator"?:"AND"|"OR",
    "conditions"?:[...as set_field_logic] | "expression"?:<expressions-v1 tree>},"then":{"required"?:bool,
    "readOnly"?:true,"title"?:str,"description"?:str,"setValue"?:{"const"?:value | "expression"?:tree}}}]|null}
    (what a question does while a condition holds: required or optional, read-only, a value the server
    sets, another title or description; the whole list is replaced, the last active rule wins per
    property; null clears; never shows or hides; refused while the server has field rules switched off) ·
    {"op":"set_page_jumps","pageId":str,"jumps":[{"operator":"AND"|"OR","conditions":[...],
    "target":"<page id or __SUBMIT__>","endingId"?:str}]|null} (branching; "__SUBMIT__"
    submits and shows the default ending, or the ending "endingId" names) ·
    {"op":"set_page_containers","pageId":str,"containers":[{"type":"panel"|"fieldset","title":str,
    "collapsed"?:bool,"fields":[str],"logic"?:{...as set_field_logic}} | {"type":"tabs","tabs":[{"title":str,
    "fields":[str]}],"logic"?:{...}}]|null} (group the questions of a page into panels, field sets and
    tabs; layout only; a container's questions must be next to each other on the page in the order
    listed, page questions only, no nesting; the list replaces the page's containers, null clears;
    refused while the server has layout containers switched off) ·
    {"op":"add_ending","name"?:str,"title"?:str,"message"?:str,"buttonText"?:str,
    "buttonLink"?:str,"isDefault"?:bool,"index"?:int} (a page shown after submitting; "name"
    is internal, at most 60 characters) ·
    {"op":"update_ending","endingId":str,"patch":{...same keys}} ("" clears a text;
    "isDefault":true makes it the ending a plain submit shows) ·
    {"op":"remove_ending","endingId":str} (never the last one; its jumps then show the
    default ending) ·
    {"op":"duplicate_page","pageId":str,"index"?:int} (clone a page, fresh ids) ·
    {"op":"insert_library_section","pageId":str,"sectionId":str,"index"?:int} (copy a reusable
    section of this workspace's library into a page, new ids, its references pointing at the
    copy; fails when reusable sections are not turned on or the section is not this
    workspace's) ·
    {"op":"set_section_title","pageId"?:str,"pageIndex"?:int,"title":str|null} (a question
    page's section title, shown by the Leaflet style in the section bar and the welcome
    page's contents list; give pageId or pageIndex (0-based among the question pages); a few
    plain words, at most 120 characters; null or "" clears; not for the welcome page or ending) ·
    {"op":"move_page","pageId":str,"index":int} (0-based among the question pages) ·
    {"op":"set_field_validation","fieldId":str,"validation":{"required"?:bool,"minLength"?:int,
    "maxLength"?:int,"minValue"?:num,"maxValue"?:num,"minChoices"?:int,"maxChoices"?:int,
    "pattern"?:str,"preset"?:"digits"|"letters"|"alphanumeric"}} (absent = unchanged, null clears;
    lengths/pattern: text questions, values: number, choices: multiple choice with several answers) ·
    {"op":"set_question_numbering","pageId"?:str,"show":bool} (no pageId: every page) ·
    {"op":"set_form_language","language":str|null} (the language the form's own text is
    written in, so respondent pages mark it for screen readers: nl, en, de, fr, es, it, pt,
    pl, da, sv, nb or fi; null clears) ·
    {"op":"set_theme_preset","name":str,"style"?:"classic"|"sheet"|"studio"|"leaflet"} (the
    look: a theme preset by name, any case: Leaflet (the default for new forms), Default, Paper,
    Ocean, Forest, Cherry, Mono, Sunset, Lavender, Slate, Blossom, Twilight, Honey, Mint, Sky,
    Rose (Blue, Green, Red, Black, Orange, Purple mean the nearest of these), and the complete
    looks Kantlijn and Raster (faces, corners, buttons, background and the welcome layout too);
    no style = the preset's own (Leaflet, Kantlijn, Raster) or the current one) ·
    {"op":"update_theme","theme":{"title":str,"primary":str,"secondary":str,"tertiary":str,
    "accent":str,"style"?:str,"background"?:{...}}} (exact colours of your own).
    References: add_page, add_field, add_group, duplicate_page and add_ending (and the fields inside
    add_page/add_group) take "ref":"<name>"; later ops in the same call may use "$ref:<name>"
    wherever a page or field id is expected (pageId, fieldId, groupId, afterFieldId, toPageId,
    toGroupId, childFieldId, a jump's target, endingId), conditions and jumps included. Each result
    reports the "createdId". atomic=true applies all ops or none (any error: nothing is stored,
    every error is returned); the default applies what it can. Preview with dry_run_ops.
    At most 200 ops per call.
    Field types: short_text, long_text, email, number, url, phone_number, date, yes_no,
    multiple_choice, dropdown, rating, linear_rating, file_upload, text. The newer types day
    (a date typed as day, month and year), time (HH:MM; minTime and maxTime), currency
    (an amount; currencies as ISO 4217 codes, minValue and maxValue), date_range (a first and
    a last day; date rules apply to both) and tags (short free-entry labels; minChoices and
    maxChoices limit how many, maxLength one tag's length), address (a postal address: street,
    house number, postcode, city, country; countries lists the allowed ISO 3166-1 codes, default
    NL only; addressLookup false turns the street and city lookup off; a condition on it
    compares the postcode) and signature (a drawn or typed signature) can be added only where
    the server has turned them on: an op that adds one says so when it has not."""
    key = await _key("forms:write")
    await _require_form(key, "forms:write", form_id)
    form_document = await _c().form_repo().get_form_document_by_id(form_id)
    refusal = too_many_ops(len(ops))
    if refusal:
        await _audit("update_form", False, f"{form_id}: {len(ops)} ops refused")
        raise ValueError(refusal)
    parsed = parse_ops(ops)
    form = StandardForm(**form_document.model_dump())
    _, results, updated_settings = await persist_ops_to_form(
        form_document, form, parsed, workspace_id=key.workspace_id, atomic=atomic
    )
    payload = [r.model_dump(by_alias=True) for r in results]
    await _audit(
        "update_form",
        all(r.ok for r in results),
        f"{form_id}: {len(results)} ops" + (" (atomic)" if atomic else ""),
    )
    return json.dumps(
        {
            "applied": applied(results, atomic),
            "results": payload,
            "settings": updated_settings,
        }
    )


@mcp.tool(
    **_hints("Get a form spec", read_only=True, destructive=False, idempotent=True)
)
async def get_form_spec(form_id: str) -> str:
    """Get a form as a form spec v1 document (docs/spec/README.md): what
    its creator controls, without server-owned data. Page-based forms
    only."""
    key = await _key("forms:read")
    await _require_form(key, "forms:read", form_id)
    service = _c().form_spec_service()
    form, settings = await service.load(key.workspace_id, form_id)
    try:
        document = service.spec_of(form, settings)
    except HTTPException as e:
        await _audit("get_form_spec", False, form_id)
        raise ValueError(_error_text(e)) from e
    await _audit("get_form_spec", True, form_id)
    return json.dumps(document)


@mcp.tool(
    **_hints("Validate a form spec", read_only=True, destructive=False, idempotent=True)
)
async def validate_form(spec: Dict[str, Any]) -> str:
    """Check a form spec v1 document without storing anything. Returns
    {"valid","errors":[{"path","message"}],"warnings","compliance"}; paths
    are JSON pointers into the document. The organisation's compliance rules
    need an AI review and are not checked here. At most 1 MB, 200 pages and
    2000 fields."""
    await _key("forms:read")
    if len(json.dumps(spec)) > MAX_DOCUMENT_BYTES:
        await _audit("validate_form", False, "document too large")
        raise ValueError(DOCUMENT_TOO_LARGE)
    result = await run_in_threadpool(check_spec_document, spec)
    await _audit("validate_form", result["valid"], f"{len(result['errors'])} errors")
    return json.dumps(result)


@mcp.tool(
    **_hints("Preview form edits", read_only=True, destructive=False, idempotent=True)
)
async def dry_run_ops(
    form_id: str, ops: List[Dict[str, Any]], atomic: bool = False
) -> str:
    """Preview update_form: apply the same ops to a copy of the form and
    return {"ok","applied","atomic","form" (the resulting spec document),
    "diff" (pages and fields added, removed, moved, changed, with paths),
    "results"}. Nothing is stored. Op shapes: see update_form
    (at most 200 ops)."""
    key = await _key("forms:write")
    await _require_form(key, "forms:write", form_id)
    service = _c().form_spec_service()
    form, settings = await service.load(key.workspace_id, form_id)
    try:
        preview = await service.preview_async(
            form, settings, ops, atomic, workspace_id=key.workspace_id
        )
    except HTTPException as e:
        await _audit("dry_run_ops", False, form_id)
        raise ValueError(_error_text(e)) from e
    await _audit(
        "dry_run_ops", preview.ok, f"{form_id}: {len(preview.results)} ops (dry run)"
    )
    return json.dumps(preview.model_dump(mode="json", by_alias=True))


def _error_text(error: HTTPException) -> str:
    """An HTTPException's message (and located errors) in words."""
    content = error.content
    if isinstance(content, dict):
        details = "; ".join(
            f"{e.get('path') or '/'}: {e.get('message')}"
            for e in content.get("errors") or []
        )
        message = str(content.get("message") or "")
        return message + (f" ({details})" if details else "")
    return str(content)


# What a refused publish tells the caller: at most this many problems, each
# at most this many characters.
MAX_PUBLISH_PROBLEMS = 20
MAX_PUBLISH_PROBLEM_CHARS = 500
MAX_PUBLISH_FIELD_ID_CHARS = 64


def _one_line(value: Any, limit: int) -> str:
    """``value`` as one plain line of at most ``limit`` characters: control
    and format characters (newlines, ESC and ANSI sequences, bidi overrides,
    zero-width and tag characters) are dropped, other whitespace becomes a
    single space. The text goes to an agent: a question id or title an editor
    wrote must not be able to start a line of its own."""
    text = "".join(
        char
        for char in str(value if value is not None else "")
        if char.isspace() or unicodedata.category(char) not in ("Cc", "Cf")
    )
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _publish_refusal_text(error: HTTPException) -> Optional[str]:
    """Why a publish was refused, one problem per line as ``code: message``
    (``code (field "<id>"): message`` when the problem belongs to a question),
    in the server's order. Only the code, the question id and the message of
    each problem: nothing else of the refusal (no report id or content).
    None unless this is the 422 ``form_not_publishable`` refusal."""
    content = error.content
    if not isinstance(content, dict) or content.get("code") != FORM_NOT_PUBLISHABLE:
        return None
    problems = [p for p in content.get("problems") or [] if isinstance(p, dict)]
    lines = []
    for problem in problems[:MAX_PUBLISH_PROBLEMS]:
        code = _one_line(problem.get("code"), 64) or "problem"
        field_id = _one_line(
            problem.get("fieldId"), MAX_PUBLISH_FIELD_ID_CHARS
        ).replace('"', "'")
        where = f' (field "{field_id}")' if field_id else ""
        message = _one_line(problem.get("message"), MAX_PUBLISH_PROBLEM_CHARS)
        line = f"{code}{where}: {message}"
        if len(line) > MAX_PUBLISH_PROBLEM_CHARS:
            line = line[: MAX_PUBLISH_PROBLEM_CHARS - 3] + "..."
        lines.append(line)
    if len(problems) > MAX_PUBLISH_PROBLEMS:
        lines.append(f"and {len(problems) - MAX_PUBLISH_PROBLEMS} more")
    return "\n".join(["This form can't be published yet:", *lines])


@mcp.tool(
    **_hints(
        "Publish a form",
        read_only=False,
        destructive=True,
        idempotent=True,
        open_world=True,
    )
)
async def publish_form(form_id: str) -> str:
    """Publish a form so it can accept responses. Returns the share slug."""
    key = await _key("forms:write")
    from backend.app.container import container

    await _require_form(key, "forms:write", form_id)
    try:
        await container.workspace_form_service().publish_form(
            workspace_id=key.workspace_id,
            form_id=RecordId(form_id),
            user=_acting_user(key),
        )
    except HTTPException as e:
        reasons = _publish_refusal_text(e)
        if reasons is None:
            # any other refusal (403, 404, 410, ...) is answered as before
            raise
        raise ValueError(reasons) from e
    refreshed = (
        await _c().workspace_form_repo().find_workspace_form(key.workspace_id, form_id)
    )
    slug = refreshed.settings.custom_url if refreshed and refreshed.settings else None
    await _audit("publish_form", True, form_id)
    return json.dumps({"formId": form_id, "published": True, "slug": slug})


@mcp.tool(
    **_hints("List responses", read_only=True, destructive=False, idempotent=True)
)
async def list_responses(form_id: str, limit: int = 20) -> str:
    """List a form's responses (most recent first): response id, submission
    time, answer count and any deletion request's status. Use get_response
    for full answers."""
    key = await _key("responses:read")
    await _require_form(key, "responses:read", form_id)
    # this workspace's responses only (#768)
    items, _ = await list_response_summaries(key.workspace_id, form_id, limit)
    # the export audit too (who: this key; how many; never an answer)
    await _c().response_export_service().audit_key_read(
        key.workspace_id, form_id, str(key.id), "mcp", len(items),
        actor_id=key_actor(key),
    )
    await _audit("list_responses", True, f"{form_id}: {len(items)}")
    return json.dumps(items)


@mcp.tool(
    **_hints("Get a response", read_only=True, destructive=False, idempotent=True)
)
async def get_response(response_id: str) -> str:
    """Get one response's full answers."""
    key = await _key("responses:read")
    # this workspace's copy (#768), decrypted on this read path only (the
    # same rule as the dashboard's response views)
    # the form is known only through the response: one the key's creator may
    # not read is no response of theirs (decided before anything is decrypted)
    detail = await response_detail(
        key.workspace_id,
        response_id,
        may_read=lambda form_id: key_may_use_form(key, "responses:read", form_id),
    )
    if detail is None:
        raise ValueError("Response not found in this workspace.")
    await _c().response_export_service().audit_key_read(
        key.workspace_id, str(detail["formId"]), str(key.id), "mcp", 1,
        actor_id=key_actor(key),
    )
    await _audit("get_response", True, response_id)
    return json.dumps(detail)


@mcp.tool(
    **_hints(
        "List deletion requests", read_only=True, destructive=False, idempotent=True
    )
)
async def list_deletion_requests() -> str:
    """List pending response-deletion requests across the workspace — the
    privacy queue an operator (or agent) should act on."""
    key = await _key("deletion_requests:read")
    workspace_forms = await _workspace_form_ids(key, "deletion_requests:read")
    scope = await response_scope(
        _c().workspace_form_repo(), key.workspace_id, list(workspace_forms)
    )
    requests = (
        await _c().form_response_repo().list_deletion_requests_for_form_ids(scope)
    )
    items = [
        {
            "responseId": r.response_id,
            "formId": r.form_id,
            "status": getattr(r, "status", None),
            "requestedAt": str(getattr(r, "created_at", "")),
        }
        for r in requests
    ]
    await _audit("list_deletion_requests", True, f"{len(items)} requests")
    return json.dumps(items)


@mcp.tool(
    **_hints("Get the AI profile", read_only=True, destructive=False, idempotent=True)
)
async def get_ai_profile() -> str:
    """The workspace's AI profile: about, form guidelines and compliance
    requirements. Respect these when creating or editing forms."""
    key = await _key("forms:read")
    profile = await AIProfileService.get_profile_for_prompt(key.workspace_id)
    await _audit("get_ai_profile", True)
    return json.dumps(
        {
            "about": profile.about if profile else "",
            "guidelines": profile.guidelines if profile else "",
            "compliance": profile.compliance if profile else "",
        }
    )


def www_authenticate(token_given: bool, added_slash: bool) -> Optional[str]:
    """The 401's ``WWW-Authenticate`` while OAuth sign-in is on (RFC 9728 §5.1,
    the MCP authorization spec): where the protected resource metadata is, and
    the scopes to ask for. None while it is off, or without a resource URL."""
    return _challenge(
        added_slash,
        TOOL_SCOPES + (OFFLINE_ACCESS,),
        error="invalid_token" if token_given else None,
    )


def _challenge(
    added_slash: bool,
    scopes: Tuple[str, ...],
    error: Optional[str] = None,
    description: Optional[str] = None,
) -> Optional[str]:
    """A ``Bearer`` challenge (RFC 6750 §3) naming the protected resource
    metadata of the URL called; None while OAuth sign-in is off or without a
    resource URL. Every value is ours (scopes, codes, fixed text): nothing of
    the request is quoted into it."""
    root = api_root() if oauth_enabled() else None
    if root is None:
        return None
    metadata = f"{root}/.well-known/oauth-protected-resource"
    if added_slash:
        # the client called .../mcp: the metadata naming that URL (§3.3)
        metadata += "?form=bare"
    value = f'Bearer resource_metadata="{metadata}", scope="{" ".join(scopes)}"'
    if error:
        value += f', error="{error}"'
    if description:
        value += f', error_description="{description}"'
    return value


async def _scope_challenge(
    key: WorkspaceAPIKeyDocument, scope: str, error: HTTPException
) -> Optional[str]:
    """The challenge of a tool refused to an OAuth token for a scope its grant
    lacks (403 ``missing_scope``), while OAuth sign-in is on: ``error=
    "insufficient_scope"`` with the scopes to ask for, the granted ones plus
    the one the tool needs (re-consent replaces a grant's scopes, so asking
    for the missing one alone would drop the others; the MCP authorization
    spec's scope challenge). None for an API key, and for any other refusal:
    one about the person's own rights is not mended by signing in again.
    None as well when the consent page would not offer the scope to the
    person now (``grantable_scopes``): a Reviewer refused ``responses:read``
    would otherwise approve the same grant again and loop."""
    content = error.content
    if not is_oauth_key(key) or scope not in TOOL_SCOPES:
        return None
    if not isinstance(content, dict) or content.get("code") != MISSING_SCOPE_CODE:
        return None
    if not await _may_grant(key, scope):
        return None
    wanted = set(key.scopes) | {scope}
    return _challenge(
        bool(_called_bare.get()),
        tuple(s for s in TOOL_SCOPES if s in wanted) + (OFFLINE_ACCESS,),
        error="insufficient_scope",
        description=f"This connection lacks the {scope} scope. Sign in again "
        "to grant it.",
    )


async def _may_grant(key: WorkspaceAPIKeyDocument, scope: str) -> bool:
    """Whether the person behind an OAuth token could grant ``scope`` in its
    workspace now. Only on the refusal path, so the lookup costs nothing on a
    call that goes through."""
    authorization = _c().authorization_service()
    held = await authorization.effective_permissions(
        acting_user(key, with_ceiling=False), key.workspace_id
    )
    return scope in grantable_scopes(held)


async def _authenticate(token: str) -> Optional[WorkspaceAPIKeyDocument]:
    """The caller of a Bearer token: a workspace API key, or an OAuth access
    token (``bco_…``) while ``MCP_OAUTH_ENABLED`` is on (services/mcp_oauth),
    which acts as an API key of the person who granted it."""
    if token.startswith(ACCESS_PREFIX):
        key = await _c().mcp_oauth_service().authenticate(token)
        # the workspace's "who may connect AI apps" rule, on every call: a
        # person no longer allowed (an admin demoted under "admins only") loses
        # the connection, which is revoked
        if key is not None and not await _c().mcp_oauth_connected_apps().admit(key):
            return None
        return key
    try:
        return await APIKeyService.authenticate(token)
    except HTTPException:
        return None


class MCPAuthMiddleware:
    """Bearer API key or OAuth token → contextvar; anything else is a clean
    401 (with the OAuth discovery header while OAuth sign-in is on)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        auth = headers.get("authorization", "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        key = await _authenticate(token) if token else None
        if key is None:
            challenge = www_authenticate(bool(token), bool(scope.get(ADDED_SLASH)))
            message = (
                "Sign in, or provide a valid workspace API key as a Bearer token."
                if challenge
                else "Provide a valid workspace API key as a Bearer token."
            )
            body = json.dumps({"error": message}).encode()
            response_headers = [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ]
            if challenge:
                response_headers.append((b"www-authenticate", challenge.encode()))
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": response_headers,
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        ctx_token = current_api_key.set(key)
        bare_token = _called_bare.set(bool(scope.get(ADDED_SLASH)))
        try:
            await self.app(scope, receive, send)
        finally:
            _called_bare.reset(bare_token)
            current_api_key.reset(ctx_token)


@functools.cache
def _streamable_http_app():
    # Built once: each build makes a new session manager, and the app's
    # lifespan runs the one ``mcp.session_manager`` returns.
    return mcp.streamable_http_app(
        stateless_http=True,
        streamable_http_path="/",
        # Host pinning (DNS-rebinding protection) is for unauthenticated
        # localhost servers; this endpoint requires a Bearer API key and is
        # deployed under arbitrary hostnames, so the Host allowlist can't be
        # known here.
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=False
        ),
    )


def build_mcp_asgi_app():
    """The auth-wrapped MCP ASGI app, ready to mount at /mcp."""
    return MCPAuthMiddleware(_streamable_http_app())
