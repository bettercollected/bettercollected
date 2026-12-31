"""What a signed delivery says about where it comes from: the ``workspace``, the
``form`` and the ``questions`` whose answers it holds. ``payload.serialize`` puts
the three after the fields a delivery always had.

Rules this module keeps:

- It is never given the answers, so none can end up here. Only the questions
  chosen for the webhook are named. A title that quotes an earlier answer says
  which question it quotes, as the dashboard shows it, never what was answered.
- The workspace and the form's place in it are looked up by the webhook's own
  workspace and form.
- What cannot be read is ``None`` in the body and never stops a delivery.
"""

from __future__ import annotations

from inspect import isawaitable
from typing import Any, Callable, Dict, Iterable, Optional, Tuple
from urllib.parse import quote

from loguru import logger

from backend.app.schemas.webhook import FormWebhookDocument
from backend.app.services.registration import body as body_builder
from backend.app.services.response_export.table import title_text
from backend.config import settings

TITLE_MAX = 200


class WebhookContext:
    def __init__(self, workspace_repo, workspace_form_repo):
        self._workspaces = workspace_repo
        self._workspace_forms = workspace_form_repo

    async def of(
        self,
        hook: FormWebhookDocument,
        form: Any,
        version: Optional[int],
        mapping: Iterable[Tuple[str, str]],
    ) -> Dict[str, Any]:
        """``form`` and ``version``: the form the delivery was made from (the
        one the response was given on, or the latest when that one is gone). Its title,
        its language and its questions are told; the slug and the link are the
        present ones."""
        workspace = await self._read(
            hook,
            "workspace",
            lambda: self._workspaces.find_by_id(hook.workspace_id),
        )
        association = await self._read(
            hook,
            "form's address",
            lambda: self._workspace_forms.find_workspace_form(
                hook.workspace_id, str(hook.form_id)
            ),
        )
        questions = await self._read(
            hook, "questions' names", lambda: questions_of(form, mapping)
        )
        slug = _slug(association)
        language = getattr(getattr(form, "settings", None), "language", None)
        return {
            "workspace": {
                "id": str(hook.workspace_id),
                "slug": getattr(workspace, "workspace_name", None),
            },
            "form": {
                "slug": slug,
                "title": getattr(form, "title", None) or None,
                "url": form_link(workspace, slug),
                "language": language or None,
                "version": version,
            },
            "questions": questions,
        }

    @staticmethod
    async def _read(
        hook: FormWebhookDocument, what: str, read: Callable[[], Any]
    ) -> Any:
        try:
            found = read()
            return await found if isawaitable(found) else found
        except Exception as error:  # noqa: BLE001 - never stops a delivery
            logger.warning(
                "webhook goes without the {}: webhook={} ({})",
                what,
                hook.id,
                type(error).__name__,
            )
            return None


def _slug(association: Any) -> Optional[str]:
    """The form's name in its address: the one it was given, else its id."""
    if association is None:
        return None
    named = getattr(association.settings, "custom_url", None)
    return named or str(association.form_id)


def form_link(workspace: Any, slug: Optional[str]) -> Optional[str]:
    """The form's public address: on the workspace's own domain once that is in
    use (the rule of ``getFormShareURL`` in the web app), else on
    ``API_CLIENT_URL``, as every link the backend gives a respondent."""
    if workspace is None or not slug:
        return None
    path = f"/forms/{quote(slug, safe='')}"
    if (
        workspace.is_pro
        and workspace.custom_domain
        and workspace.custom_domain_verified
        and not workspace.custom_domain_disabled
    ):
        return f"https://{workspace.custom_domain}{path}"
    base = (settings.api_settings.CLIENT_URL or "").rstrip("/")
    return f"{base}/{quote(workspace.workspace_name, safe='')}{path}"


def questions_of(form: Any, mapping: Iterable[Tuple[str, str]]) -> Dict[str, Any]:
    """The questions of ``data`` under the same names, in the form's order; the
    hidden fields, which have no place in it, come last."""
    index = body_builder.variables_of(form)
    names = dict(mapping)
    chosen = [v for v in index.values() if v.supported and v.source in names]
    chosen.sort(key=lambda v: v.kind == "hidden")
    return {names[v.source]: _question(v, index) for v in chosen}


def _question(
    variable: body_builder.Variable, index: Dict[str, body_builder.Variable]
) -> Dict[str, Any]:
    if variable.kind == "hidden":
        return {"title": variable.label, "type": "short_text", "hidden": True}
    question: Dict[str, Any] = {
        "title": _title(variable.field),
        "type": variable.type,
        "hidden": False,
    }
    if variable.type == body_builder.GROUP:
        # its answers are named by the ids of the questions in it
        question["questions"] = {
            v.source.split(".", 1)[1]: _question(v, index)
            for v in index.values()
            if v.group is variable.field and v.supported
        }
    return question


def _title(field: Any) -> str:
    """The question as the dashboard and an export show it. One without a title
    is named by its id, as in the webhook's settings."""
    part = (
        field.get if isinstance(field, dict) else lambda key: getattr(field, key, None)
    )
    text = title_text({"title": part("title"), "value": part("value")}).strip()
    return text[:TITLE_MAX] or str(part("id") or "")
