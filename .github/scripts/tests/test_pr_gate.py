"""Tests for .github/scripts/pr_gate.py (standard library only).

Run: python3 -m unittest discover -s .github/scripts/tests
"""

import base64
import importlib.util
import sys
import unittest
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "pr_gate", Path(__file__).resolve().parents[1] / "pr_gate.py"
)
pr_gate = importlib.util.module_from_spec(_SPEC)
sys.modules["pr_gate"] = pr_gate  # dataclasses look the module up
_SPEC.loader.exec_module(pr_gate)

REPO = "acme/app"
CODEOWNERS = """\
# comment @not-an-owner
*            @acme/maintainers
/docs/       @Writer  docs@example.com   # trailing comment @nobody
/.github/    @acme/release-team
"""


class FakeGitHub:
    def __init__(self, labels=(), codeowners=CODEOWNERS, members=None, label_status=200):
        self.labels = list(labels)
        self.codeowners = codeowners
        self.members = members or {}  # (org, slug) -> set of logins
        self.label_status = label_status
        self.calls = []

    def __call__(self, path, token):
        self.calls.append((path, token))
        if path.startswith(f"/repos/{REPO}/issues/"):
            if self.label_status != 200:
                return self.label_status, None
            return 200, [{"name": n} for n in self.labels]
        if path.startswith(f"/repos/{REPO}/contents/"):
            if self.codeowners is None or not path.startswith(f"/repos/{REPO}/contents/.github/CODEOWNERS"):
                return 404, None
            assert "ref=base123" in path, path  # always the base commit
            return 200, {"content": base64.b64encode(self.codeowners.encode()).decode()}
        if path.startswith("/orgs/"):
            if token != "team-token":
                return 403, None
            _, _, org, _, slug, _, login = path.split("/")
            if login in self.members.get((org, slug), set()):
                return 200, {"state": "active"}
            return 404, None
        raise AssertionError(path)


def env(**extra):
    base = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_REPOSITORY": REPO,
        "GITHUB_TOKEN": "gh-token",
        "PR_NUMBER": "7",
        "PR_AUTHOR": "dependabot[bot]",
        "BASE_SHA": "base123",
    }
    base.update(extra)
    return base


class ParseCodeowners(unittest.TestCase):
    def test_users_and_teams_anywhere_in_the_file(self):
        owners = pr_gate.parse_codeowners(CODEOWNERS)
        self.assertEqual(owners.users, {"writer"})
        self.assertEqual(owners.teams, {("acme", "maintainers"), ("acme", "release-team")})

    def test_comments_emails_and_blank_lines_are_ignored(self):
        owners = pr_gate.parse_codeowners("\n# * @x\n* someone@example.com\n")
        self.assertEqual((owners.users, owners.teams), (set(), set()))


class Decide(unittest.TestCase):
    def test_other_events_are_not_gated(self):
        for event in ("push", "schedule", "workflow_dispatch"):
            gh = FakeGitHub()
            self.assertTrue(pr_gate.decide(env(GITHUB_EVENT_NAME=event), gh).allowed)
            self.assertEqual(gh.calls, [])

    def test_dependabot_without_the_label_is_blocked(self):
        decision = pr_gate.decide(env(), FakeGitHub())
        self.assertFalse(decision.allowed)
        self.assertIn("'ci-approved'", decision.reason)
        self.assertIn("CI_GATE_TOKEN is not available", decision.reason)

    def test_the_label_lets_anyone_run(self):
        decision = pr_gate.decide(env(), FakeGitHub(labels=["dependencies", "ci-approved"]))
        self.assertTrue(decision.allowed)

    def test_a_listed_user_is_an_owner_case_insensitively(self):
        self.assertTrue(pr_gate.decide(env(PR_AUTHOR="WRITER"), FakeGitHub()).allowed)

    def test_a_team_member_is_an_owner_with_the_team_token(self):
        gh = FakeGitHub(members={("acme", "release-team"): {"alice"}})
        self.assertTrue(pr_gate.decide(env(PR_AUTHOR="alice", TEAM_TOKEN="team-token"), gh).allowed)
        self.assertFalse(pr_gate.decide(env(PR_AUTHOR="bob", TEAM_TOKEN="team-token"), gh).allowed)

    def test_a_team_member_without_the_team_token_needs_the_label(self):
        gh = FakeGitHub(members={("acme", "maintainers"): {"alice"}})
        self.assertFalse(pr_gate.decide(env(PR_AUTHOR="alice"), gh).allowed)
        self.assertFalse(any(path.startswith("/orgs/") for path, _ in gh.calls))

    def test_a_token_that_cannot_read_teams_is_an_error_not_a_pass(self):
        with self.assertRaises(pr_gate.GateError):
            pr_gate.decide(env(PR_AUTHOR="alice", TEAM_TOKEN="weak"), FakeGitHub())

    def test_unreadable_labels_are_an_error_not_a_pass(self):
        with self.assertRaises(pr_gate.GateError):
            pr_gate.decide(env(), FakeGitHub(label_status=500))

    def test_no_codeowners_file_means_only_the_label_counts(self):
        self.assertFalse(pr_gate.decide(env(PR_AUTHOR="writer"), FakeGitHub(codeowners=None)).allowed)


if __name__ == "__main__":
    unittest.main()
