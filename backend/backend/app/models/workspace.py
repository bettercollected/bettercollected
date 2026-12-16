import datetime as dt
import re
from typing import Any, Literal, Optional, Dict, List

from common.ids import RecordId
from common.models.consent import ResponseRetentionType
from common.models.standard_form import THEME_PATTERNS
from fastapi_camelcase import CamelModel
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_serializer,
    model_validator,
)
from pydantic.alias_generators import to_camel

from backend.app.constants.themes import THEME_STYLES

HEX_COLOUR = re.compile(r"#[0-9a-fA-F]{6}")

# The look of the staff dashboard (services/app_theme, APP_THEME_PIGMENT_ENABLED):
# a strict choice of two. Never part of a respondent's page.
AppTheme = Literal["daybreak", "pigment"]

# Respondent feedback: the statuses staff can give a submission ("Selected").
DEFAULT_FEEDBACK_STATUSES = ["Under review", "Selected", "Rejected"]
MAX_FEEDBACK_STATUSES = 10
MAX_FEEDBACK_STATUS_LENGTH = 40


def normalize_feedback_statuses(statuses: List[str]) -> List[str]:
    """Trimmed statuses; at most ``MAX_FEEDBACK_STATUSES``, each 1 to
    ``MAX_FEEDBACK_STATUS_LENGTH`` characters, unique ignoring case."""
    if len(statuses) > MAX_FEEDBACK_STATUSES:
        raise ValueError(f"At most {MAX_FEEDBACK_STATUSES} statuses are allowed.")
    cleaned: List[str] = []
    seen = set()
    for status in statuses:
        status = " ".join(str(status).split())
        if not 1 <= len(status) <= MAX_FEEDBACK_STATUS_LENGTH:
            raise ValueError(
                f"Each status must be 1 to {MAX_FEEDBACK_STATUS_LENGTH} characters."
            )
        if status.casefold() in seen:
            raise ValueError(f"The status '{status}' is listed twice.")
        seen.add(status.casefold())
        cleaned.append(status)
    return cleaned


class WorkspaceThemeBackgroundDto(BaseModel):
    """Optional page-ground decoration for a saved theme.

    camelCase field names on purpose — the webapp sends the theme JSON
    verbatim (see common.models.standard_form.ThemeBackground).
    """

    type: str
    gradientFrom: Optional[str] = None
    gradientTo: Optional[str] = None
    gradientAngle: Optional[int] = None
    pattern: Optional[str] = None
    imageUrl: Optional[str] = None
    # Built-in artwork (common.models.standard_form THEME_ARTWORKS), checked
    # with the theme's other listed keys (theme_problems, at the endpoint).
    artwork: Optional[str] = None

    @field_validator("type")
    @classmethod
    def _known_type(cls, v: str) -> str:
        if v not in ("color", "gradient", "pattern", "image"):
            raise ValueError(
                "Background type must be color, gradient, pattern or image."
            )
        return v

    @field_validator("gradientFrom", "gradientTo")
    @classmethod
    def _hex_stop(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not HEX_COLOUR.fullmatch(v):
            raise ValueError("Gradient colours must be 6-digit hex, e.g. #2456CC")
        return v

    @field_validator("gradientAngle")
    @classmethod
    def _sane_angle(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and not 0 <= v <= 360:
            raise ValueError("Gradient angle must be between 0 and 360.")
        return v

    @field_validator("pattern")
    @classmethod
    def _known_pattern(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in THEME_PATTERNS:
            raise ValueError("Pattern must be one of: " + ", ".join(THEME_PATTERNS) + ".")
        return v

    @field_validator("imageUrl")
    @classmethod
    def _sane_image_url(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return v
        if len(v) > 2048:
            raise ValueError("Image URL must be 2048 characters or fewer.")
        if not (v.startswith("https://") or v.startswith("http://")):
            raise ValueError("Image URL must start with http:// or https://")
        return v


class WorkspaceThemeDto(BaseModel):
    """A custom form theme saved at the workspace level.

    Mirrors the webapp's FormTheme roles (webapp/src/constants/theme.ts):
    primary = question/answer text, secondary = button fills, tertiary = input
    borders, accent = page background — optionally decorated by `background`.
    """

    title: str
    primary: str
    secondary: str
    tertiary: str
    accent: str
    background: Optional[WorkspaceThemeBackgroundDto] = None
    style: Optional[str] = None
    # Type, shape and highlight (common.models.standard_form THEME_FONTS and
    # the lists beside it); absent keeps the look forms had before them.
    # Checked by the theme-presets endpoint (services/form_themes.py), with
    # the same 422 as a form save.
    titleFont: Optional[str] = None
    bodyFont: Optional[str] = None
    dataFont: Optional[str] = None
    titleWidth: Optional[str] = None
    radius: Optional[str] = None
    buttonStyle: Optional[str] = None
    # Lettered choice keys (THEME_CHOICE_KEYS); absent: the options as before.
    choiceKeys: Optional[str] = None
    highlight: Optional[str] = None
    selection: Optional[str] = None
    # The answers typed in the white input boxes; absent: primary.
    inputText: Optional[str] = None

    @field_validator("style")
    @classmethod
    def _known_style(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and v not in THEME_STYLES:
            raise ValueError("Style must be one of: " + ", ".join(THEME_STYLES) + ".")
        return v

    @field_validator("title")
    @classmethod
    def _sane_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Theme name cannot be empty.")
        if len(v) > 40:
            raise ValueError("Theme name must be 40 characters or fewer.")
        return v

    @field_validator("primary", "secondary", "tertiary", "accent")
    @classmethod
    def _hex_colour(cls, v: str) -> str:
        if not HEX_COLOUR.fullmatch(v):
            raise ValueError("Colours must be 6-digit hex, e.g. #2456CC")
        return v

    @field_validator("inputText")
    @classmethod
    def _hex_input_text(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not HEX_COLOUR.fullmatch(v):
            raise ValueError("Colours must be 6-digit hex, e.g. #2456CC")
        return v


class WorkspaceRequestDto(BaseModel):
    """Model for creating or updating a workspace."""

    title: Optional[str] = None
    workspace_name: Optional[str] = None
    description: Optional[str] = None
    profile_image: Optional[str] = None
    banner_image: Optional[str] = None
    custom_domain: Optional[str] = None
    privacy_policy: Optional[str] = None
    terms_of_service: Optional[str] = None
    # Saved custom form themes ("brand kit" palettes). Optional and additive —
    # existing workspace documents simply have none.
    custom_themes: Optional[List[WorkspaceThemeDto]] = None


class ParameterValue(BaseModel):
    name: Optional[str] = Field(None)
    value: Optional[str] = Field(None)
    required: Optional[bool] = Field(False)


class WorkspaceRequestWithActionDto(WorkspaceRequestDto):
    id: Optional[RecordId] = None
    parameters: Optional[Dict[str, Optional[List[ParameterValue]]]] = None
    secrets: Optional[Dict[str, Optional[List[ParameterValue]]]] = None


class WorkspaceRequestDtoCamel(WorkspaceRequestDto, CamelModel):
    pass


class Workspace(WorkspaceRequestDto):
    """Model for storing information about a workspace."""

    created_at: Optional[dt.datetime] = None
    updated_at: Optional[dt.datetime] = None
    is_pro: Optional[bool] = None
    # Mirror of the custom-domain service's domain resource (docs/custom-domain.md):
    # the domain id we registered, its lifecycle status, the DNS records the
    # customer must publish and the four checks. ``custom_domain_verified`` is
    # derived (status == ready). All None on the legacy certificate-server path.
    custom_domain_id: Optional[str] = None
    custom_domain_status: Optional[str] = None
    custom_domain_dns_records: Optional[List[Dict[str, Any]]] = None
    custom_domain_checks: Optional[List[Dict[str, Any]]] = None
    custom_domain_updated_at: Optional[dt.datetime] = None
    # nonce of the registration in progress (idempotency), cleared on success
    custom_domain_attempt: Optional[str] = None
    # AI consent (#715): off until a workspace admin opts in, for the one
    # provider consent was granted for. See services/ai/consent.py.
    ai_enabled: Optional[bool] = False
    ai_provider: Optional[str] = None
    ai_enabled_by: Optional[str] = None
    ai_enabled_at: Optional[dt.datetime] = None
    ai_disabled_by: Optional[str] = None
    ai_disabled_at: Optional[dt.datetime] = None
    # Single sign-on (docs/sso.md). ``sso_required``: members of the
    # workspace's verified domains must sign in with SSO (OTP and Google are
    # refused; the owner keeps OTP as break-glass). ``sso_default_role``: the
    # role a first SSO sign-in gets (None: the default, see
    # services/sso/policy.py). Changed through /workspaces/{id}/sso/settings.
    sso_required: Optional[bool] = False
    sso_required_changed_by: Optional[str] = None
    sso_required_changed_at: Optional[dt.datetime] = None
    sso_default_role: Optional[str] = None
    # Authenticator app (docs/totp.md): members must present a second factor in
    # every session that reaches the workspace. Changed through
    # /workspaces/{id}/security/totp (owners only); enforced per request in
    # AuthorizationService, only while TOTP_ENABLED is on.
    require_totp: Optional[bool] = False
    # How long the workspace's audit entries are kept, in months: 6, 12, 24 or
    # 60 (None: 12). Set by an owner through /workspaces/{id}/audit-log/retention
    # (services/audit_log/retention.py); the daily purge applies it.
    audit_retention_months: Optional[int] = None
    # Sites that may show the workspace's forms in a frame (docs/embed.md,
    # services/form_embed.py): canonical origins, none = no site. Changed
    # through /workspaces/{id}/embed/settings; not part of the public
    # workspace response.
    embed_allowed_origins: Optional[List[str]] = None
    # The automatic spam check (services/captcha, CAPTCHA_ENABLED): whether the
    # workspace's forms ask for it unless a form says otherwise (None: yes).
    # Changed through /workspaces/{id}/captcha/settings; not part of the public
    # workspace response.
    captcha_default: Optional[bool] = None
    # The look of the staff dashboard (services/app_theme, APP_THEME_PIGMENT_ENABLED):
    # what the owners chose (None: not chosen, which is ``daybreak``). Changed
    # through /workspaces/{id}/app-theme; served to members only, as the
    # effective theme (``daybreak`` while the switch is off), never in a public
    # workspace response.
    app_theme: Optional[AppTheme] = None
    # Who may connect AI apps through the MCP server's OAuth sign-in
    # (services/mcp_oauth/consent.py): ``admins`` (None: the default),
    # ``members`` (every member, within their own rights) or ``off``. Changed
    # through /workspaces/{id}/security/ai-apps; not part of the public
    # workspace response.
    ai_apps: Optional[str] = None


class PromotedFrom(BaseModel):
    """Where a form was last copied from (``FORM_PROMOTION_ENABLED``): ids, a
    hash and counts, never a title or a name. Staff-only: respondents never get
    it (``services/internal_fields.py``). Stored under camelCase keys."""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    workspace_id: str
    form_id: str
    at: dt.datetime
    # the person who copied it (an account id)
    by: str
    # a hash of the form's document as it was stored by that copy: a later
    # difference means someone changed the form here since
    source_hash: str
    # what the copy did not bring, with counts: webhooks, emailActions, sheets,
    # registrations
    not_carried: Dict[str, int] = Field(default_factory=dict)
    # what it adjusted to fit, with counts (images, patterns, lists, ...)
    adjusted: Dict[str, int] = Field(default_factory=dict)


class WorkspaceFormSettings(BaseModel):
    """Model for storing the form settings of a workspace."""

    pinned: Optional[bool] = False
    embed_url: Optional[str] = None
    custom_url: Optional[str] = None
    private: Optional[bool] = False
    hidden: Optional[bool] = False
    # Who may open the form in the dashboard (form-level access, only while
    # FORM_ACCESS_ENABLED is on): "restricted" = only owners, admins, the
    # creator and holders of a grant; "workspace" = every member by their
    # role; none = not chosen (a Private form, ``hidden``, then counts as
    # restricted). Not a caller-settable field: no create, import, replace or
    # settings patch reads it from input, and the workspace-form repository
    # keeps the stored value when it writes settings back
    # (services/form_access).
    access_mode: Optional[str] = None
    response_data_owner_field: Optional[str] = None
    provider: Optional[str] = None
    privacy_policy_url: Optional[str] = None
    # Trust layer content (Design-Language §4): why the data is collected and
    # how long it's kept, in the creator's plain words. Shown to responders on
    # every step of the form.
    purpose: Optional[str] = None
    retention_text: Optional[str] = None
    response_expiration: Optional[str] = None
    response_expiration_type: Optional[ResponseRetentionType] = None
    # Set when the form is created: the version of the publish checks
    # (services/publish_checks.py) the form was made under. Forms made
    # before them have none and are held to the rules that applied then.
    publish_checks_version: Optional[int] = None
    disable_branding: Optional[bool] = None
    form_close_date: Optional[dt.datetime | str] = None
    # The instant the form starts taking responses (services/form_availability.py);
    # none = open from the start.
    form_open_date: Optional[dt.datetime | str] = None
    # The number of responses after which the form takes no more; none = no limit.
    response_limit: Optional[int] = None
    require_verified_identity: Optional[bool] = None
    show_submission_number: Optional[bool] = None
    # Respondents see their answers on a page of their own before sending
    # (client-only: nothing is stored until they submit). Off unless set.
    show_review_page: Optional[bool] = None
    allow_editing_response: Optional[bool] = None
    # "Let respondents save and continue later" (services/form_drafts): off by
    # default; drafts are kept ``draft_retention_days`` days (none = the
    # default of 30), encrypted, apart from the responses.
    allow_save_draft: Optional[bool] = None
    draft_retention_days: Optional[int] = None
    # The automatic spam check (a proof of work solved by the respondent's
    # browser, services/captcha) before a response is accepted: on unless the
    # creator turned it off for this form (none = the default, on). Only
    # while the server switch CAPTCHA_ENABLED is on; respondents are served
    # ``captcha_required`` instead (response_dtos.py), never this.
    captcha_enabled: Optional[bool] = None
    show_original_form: Optional[bool] = None
    # "Allow AI insights on responses" (#716): off by default, admins only.
    # While on, respondents see a notice naming the provider, and only
    # responses submitted after ai_insights_enabled_at are ever analysed.
    ai_insights_enabled: Optional[bool] = None
    ai_insights_provider: Optional[str] = None
    ai_insights_provider_name: Optional[str] = None
    ai_insights_enabled_by: Optional[str] = None
    ai_insights_enabled_at: Optional[dt.datetime] = None
    # "Respond to submissions": admins post a status and/or message on a
    # submission that its respondent sees (services/respondent_feedback.py).
    respondent_feedback_enabled: Optional[bool] = False
    feedback_statuses: Optional[List[str]] = Field(
        default_factory=lambda: list(DEFAULT_FEEDBACK_STATUSES)
    )
    # A draft made by an import from another product (Open Formulieren, see
    # services/open_formulieren): not yet looked over by its creator, with
    # the report of what was dropped on the import record ``import_id``
    # (``/open-formulieren-imports/{id}``). Cleared when the creator marks
    # the import reviewed; publishing is refused while it is set
    # (services/publish_checks.py ``review_problem``).
    needs_review: Optional[bool] = None
    import_source: Optional[str] = None
    import_id: Optional[str] = None
    # Set when the form was made or last changed by copying another form from
    # another workspace (FORM_PROMOTION_ENABLED). Staff-only; no input sets it:
    # only the promotion service writes it.
    promoted_from: Optional[PromotedFrom] = None


class WorkspaceResponseDto(WorkspaceRequestDto, CamelModel):
    """Model for returning information about a workspace."""

    id: Optional[RecordId] = None
    # the billing owner: the account whose plan the workspace runs on (a
    # workspace can have other owners with the same rights)
    owner_id: Optional[str] = None
    # in the caller's own workspace list only: whether they are one of its
    # owners (the billing owner or a member with role OWNER)
    is_owner: Optional[bool] = None
    # in the caller's own workspace list only: their role there (OWNER for
    # every owner, else the membership's highest role); None when unknown
    role: Optional[str] = None
    dashboard_access: Optional[bool] = None
    # The theme of the staff dashboard, for a member with dashboard access only
    # (the effective theme, see services/app_theme/mode.py); absent from every
    # other answer, so a respondent or a visitor learns nothing of it. It is
    # only ever taken from the input together with ``dashboard_access``, and
    # is left out of a serialised answer while it is not set.
    app_theme: Optional[AppTheme] = None
    disabled: Optional[bool] = None
    default: Optional[bool] = None
    is_pro: Optional[bool] = False
    privacy_policy: Optional[str] = None
    terms_of_service: Optional[str] = None
    custom_domain_verified: Optional[bool] = False
    # Mirror of the custom-domain service's domain resource (docs/custom-domain.md):
    # the domain id we registered, its lifecycle status, the DNS records the
    # customer must publish and the four checks. ``custom_domain_verified`` is
    # derived (status == ready). All None on the legacy certificate-server path.
    custom_domain_id: Optional[str] = None
    custom_domain_status: Optional[str] = None
    custom_domain_dns_records: Optional[List[Dict[str, Any]]] = None
    custom_domain_checks: Optional[List[Dict[str, Any]]] = None
    custom_domain_updated_at: Optional[dt.datetime] = None

    @model_validator(mode="before")
    @classmethod
    def _theme_only_with_dashboard_access(cls, data):
        """A workspace's stored theme never rides along with the rest of its
        document: every constructor passes ``**workspace.model_dump()``, so the
        field is dropped unless the same input says the caller has dashboard
        access (the one place that sets it, with the effective theme)."""
        if isinstance(data, dict) and not (
            data.get("dashboard_access") or data.get("dashboardAccess")
        ):
            return {
                key: value
                for key, value in data.items()
                if key not in ("app_theme", "appTheme")
            }
        return data

    @model_serializer(mode="wrap")
    def _omit_theme_when_not_set(self, handler):
        """No ``appTheme`` key at all (not even null) in an answer that has none:
        a public workspace response gains no field."""
        data = handler(self)
        if self.app_theme is None and isinstance(data, dict):
            data.pop("appTheme", None)
            data.pop("app_theme", None)
        return data
