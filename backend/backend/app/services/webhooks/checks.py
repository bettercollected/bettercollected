"""What a form's webhooks and a workspace's destinations check and refuse in the
same way: an address, and how often one may be checked."""

from __future__ import annotations

from http import HTTPStatus
from typing import Tuple

from common.constants import MESSAGE_NOT_FOUND
from common.records import RecordId

from backend.app.exceptions import HTTPException
from backend.app.services.webhooks import formats, guard

URL_CHECK_SCOPE = "webhook_url_check"
URL_CHECK_PER_WINDOW = 30
URL_CHECK_WINDOW_SECONDS = 60


def refused(status: HTTPStatus, code: str, message: str, **more) -> HTTPException:
    return HTTPException(status, content={"code": code, "message": message, **more})


def not_found(message: str = MESSAGE_NOT_FOUND) -> HTTPException:
    return HTTPException(HTTPStatus.NOT_FOUND, message)


async def rate_limit(limiter, scope, subject, limit, window, message) -> None:
    if limiter is None:
        return
    verdict = await limiter.hit(scope, str(subject), limit, window)
    if not verdict.allowed:
        raise HTTPException(
            HTTPStatus.TOO_MANY_REQUESTS,
            content={"code": "rate_limited", "message": message},
            headers={"Retry-After": str(verdict.retry_after)},
        )


async def checked_url(
    limiter, url: str, workspace_id: RecordId, format_: str = formats.ENVELOPE
) -> Tuple[str, str]:
    """``(normalised address, host)`` of a public https address, or a 422."""
    # the answers (not allowed / unreachable / ok) say whether a name
    # resolves to a private address: bounded per workspace
    await rate_limit(
        limiter,
        URL_CHECK_SCOPE,
        workspace_id,
        URL_CHECK_PER_WINDOW,
        URL_CHECK_WINDOW_SECONDS,
        "Too many address checks; try again in a minute.",
    )
    try:
        checked, host = await guard.check_destination(url)
        guard.check_chat_destination(format_, checked)
        return checked, host
    except guard.DestinationRefused as failed:
        messages = {
            "not_https": "Use a https:// address.",
            "not_allowed": "That address is not a public one.",
            "unreachable": "That address does not resolve.",
            "host_not_allowed": (
                f"A {format_} webhook goes to {format_}'s own webhook address."
            ),
        }
        raise refused(
            HTTPStatus.UNPROCESSABLE_ENTITY,
            failed.code,
            messages.get(
                failed.code,
                "Use a https:// address without a port, user name or fragment.",
            ),
        )
