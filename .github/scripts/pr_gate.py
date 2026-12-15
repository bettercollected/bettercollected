"""Decide whether a pull request may run CI (standard library only).

A pull request runs CI when its opener is a code owner or it carries the
`ci-approved` label; any other event (push, schedule, manual run) always may.
Without either, CI does not run at all: Dependabot's pull requests and those
from forks wait until someone who may label the pull request approves them.

- The label is read from the API, not the event payload, so re-running a gated
  run after adding the label passes.
- Code owners come from CODEOWNERS at the pull request's **base** commit, so a
  pull request cannot make its own author an owner. A user listed there
  (`@login`) is an owner; for a team (`@org/team`), membership is looked up with
  TEAM_TOKEN, a token that may read the organisation's teams (the workflow's own
  token cannot). Dependabot and fork pull requests never receive that secret:
  for them only the label counts.

Exit status 0: CI may run; 1: it may not (the reason is printed as an error
annotation and in the job summary).

Environment: GITHUB_EVENT_NAME, GITHUB_REPOSITORY, GITHUB_TOKEN (reads labels
and CODEOWNERS), PR_NUMBER, PR_AUTHOR, BASE_SHA, TEAM_TOKEN (optional),
APPROVE_LABEL (default ci-approved), GITHUB_API_URL, GITHUB_STEP_SUMMARY.
"""

from __future__ import annotations

import base64
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Optional

APPROVE_LABEL = "ci-approved"
CODEOWNERS_PATHS = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")
_USER = re.compile(r"^@([A-Za-z0-9](?:[A-Za-z0-9-]{0,38}))$")
_TEAM = re.compile(r"^@([A-Za-z0-9][A-Za-z0-9-]*)/([A-Za-z0-9_.-]+)$")


class GateError(Exception):
    """The gate could not decide (an API error): CI does not run."""


@dataclass
class Owners:
    users: set[str] = field(default_factory=set)  # lower-case logins
    teams: set[tuple[str, str]] = field(default_factory=set)  # (org, slug), lower-case


def parse_codeowners(text: str) -> Owners:
    """Every user and team named anywhere in a CODEOWNERS file."""
    owners = Owners()
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        for token in line.split()[1:]:
            if m := _TEAM.match(token):
                owners.teams.add((m.group(1).lower(), m.group(2).lower()))
            elif m := _USER.match(token):
                owners.users.add(m.group(1).lower())
    return owners


# (method path, token) -> (status, parsed JSON or None)
Fetch = Callable[[str, Optional[str]], tuple[int, object]]


def github_fetch(api: str) -> Fetch:
    def fetch(path: str, token: Optional[str]) -> tuple[int, object]:
        request = urllib.request.Request(
            api.rstrip("/") + path,
            headers={
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "bettercollected-pr-gate",
                **({"Authorization": f"Bearer {token}"} if token else {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as exc:
            return exc.code, None
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise GateError(f"GitHub API request failed: {type(exc).__name__}") from exc

    return fetch


@dataclass
class Decision:
    allowed: bool
    reason: str


def _q(value: str) -> str:
    return urllib.parse.quote(value, safe="")


def labels(fetch: Fetch, repo: str, number: str, token: str) -> set[str]:
    status, body = fetch(f"/repos/{repo}/issues/{_q(number)}/labels?per_page=100", token)
    if status != 200 or not isinstance(body, list):
        raise GateError(f"could not read the pull request's labels (HTTP {status})")
    return {str(item.get("name", "")) for item in body if isinstance(item, dict)}


def codeowners(fetch: Fetch, repo: str, ref: str, token: str) -> Optional[str]:
    for path in CODEOWNERS_PATHS:
        status, body = fetch(f"/repos/{repo}/contents/{path}?ref={_q(ref)}", token)
        if status == 404:
            continue
        if status != 200 or not isinstance(body, dict) or "content" not in body:
            raise GateError(f"could not read {path} at the base commit (HTTP {status})")
        return base64.b64decode(body["content"]).decode("utf-8", "replace")
    return None


def in_team(fetch: Fetch, org: str, slug: str, login: str, token: str) -> bool:
    status, body = fetch(
        f"/orgs/{_q(org)}/teams/{_q(slug)}/memberships/{_q(login)}", token
    )
    if status == 200 and isinstance(body, dict):
        return body.get("state") == "active"
    if status == 404:  # not a member (or no such team)
        return False
    raise GateError(
        f"could not check membership of @{org}/{slug} (HTTP {status}); "
        "CI_GATE_TOKEN needs read access to the organisation's members"
    )


def decide(env: dict[str, str], fetch: Fetch) -> Decision:
    if env.get("GITHUB_EVENT_NAME") != "pull_request":
        return Decision(True, f"{env.get('GITHUB_EVENT_NAME') or 'this event'} is not gated")
    repo = env["GITHUB_REPOSITORY"]
    token = env.get("GITHUB_TOKEN", "")
    author = env.get("PR_AUTHOR", "")
    label = env.get("APPROVE_LABEL") or APPROVE_LABEL

    if label in labels(fetch, repo, env["PR_NUMBER"], token):
        return Decision(True, f"the pull request has the {label!r} label")

    text = codeowners(fetch, repo, env["BASE_SHA"], token)
    owners = parse_codeowners(text or "")
    login = author.lower()
    if login in owners.users:
        return Decision(True, f"@{author} is a code owner")

    team_token = env.get("TEAM_TOKEN", "")
    unchecked = ""
    if owners.teams and team_token:
        for org, slug in sorted(owners.teams):
            if in_team(fetch, org, slug, author, team_token):
                return Decision(True, f"@{author} is a code owner (@{org}/{slug})")
    elif owners.teams:
        unchecked = (
            " Team membership was not checked: CI_GATE_TOKEN is not available here"
            " (Dependabot and fork pull requests never receive it)."
        )
    return Decision(
        False,
        f"CI did not run: @{author} is not a code owner and the pull request has no "
        f"{label!r} label. Someone who may label pull requests adds {label!r} after "
        f"reviewing the change; CI then starts.{unchecked}",
    )


def main() -> int:
    env = dict(os.environ)
    try:
        decision = decide(env, github_fetch(env.get("GITHUB_API_URL", "https://api.github.com")))
    except (GateError, KeyError) as exc:
        decision = Decision(False, f"CI did not run: the gate could not decide ({exc}).")
    if decision.allowed:
        print(f"CI may run: {decision.reason}.")
    else:
        print(f"::error title=CI not approved::{decision.reason}")
    summary = env.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as out:
            out.write(f"### CI gate\n\n{'Passed' if decision.allowed else 'Blocked'}: {decision.reason}\n")
    return 0 if decision.allowed else 1


if __name__ == "__main__":
    sys.exit(main())
