# bettercollected plugin for ChatGPT

The package bettercollected submits to OpenAI's plugin directory, so ChatGPT
users can build, edit and publish bettercollected forms and read their
responses. It connects to the hosted MCP server
(`https://admin.bettercollected.com/api/v1/mcp/`), where users sign in with
their bettercollected account (OAuth), and bundles the same `forms` skill as
the [Claude plugin](../bettercollected/README.md).

This README is for the people packaging and submitting it, and is not part of
the ZIP. How sign-in works on the server is in
[the design](../../docs/mcp-oauth-design.md).

## What's in the package

| File | Holds |
|---|---|
| `plugin.json` | The manifest (Agent Plugins format, `$schema` `agent-plugins.org/schemas/1.0.0`): name, version, and under `extensions["com.openai"]` the listing (`interface`), the review cases (`review`) and the release notes (`publication`) |
| `mcp.json` | The one remote MCP server, `streamable-http`, with OAuth: `client.mode: "cimd"`, the authorization and token URLs, the canonical resource URL and the scopes requested |
| `skills/forms/SKILL.md` | The `forms` skill, a copy of the Claude plugin's. A public ZIP must contain at least one skill |
| `assets/icon.png` | The listing icon and composer icon (512 × 512 PNG, the Claude plugin's icon) |

`.github/scripts/tests/test_plugins.py` checks both plugins' JSON, the listing
limits, and that the two copies of the skill and the icon are identical. Edit
the skill in both places, or copy it over:

```bash
cp plugins/bettercollected/skills/forms/SKILL.md plugins/chatgpt/skills/forms/SKILL.md
python3 -I -m unittest discover -s .github/scripts/tests -p 'test_plugins.py'
```

## Before submitting

The package can only be submitted once OAuth is on in production
(`MCP_OAUTH_ENABLED`, rollout step 5 in the design). Then:

1. **Fill in the TODOs in `plugin.json`** (the packaging script refuses them):
   `review.demo_recording_url` (a video, reachable by the reviewers, that walks
   through the eight test cases on the demo account) and
   `publication.release_notes` (what this version is and what changed). Bump
   `version` for every new upload.
2. **The demo account.** Reviewers sign in with a dedicated bettercollected
   account, never a real user's. It needs:
   - plain email and password sign-in, with no two-step verification, email
     codes or magic links, in a workspace without SSO or MFA required;
   - the admin role in its workspace, so it may connect apps and grant every
     scope;
   - an AI profile, and the sample data the test cases use: a published
     **Event registration** form with a few responses, a published **Customer
     feedback** form with at least three responses, a draft **Newsletter
     sign-up** form, and one pending deletion request;
   - AI features enabled for the workspace (the outline test case uses them).

   Enter the credentials, the sign-in URL (`https://admin.bettercollected.com/login`)
   and the workspace name in the dashboard under **Metadata & Skills → Review
   information → Review details**. Never put them in the ZIP: OpenAI rejects
   `test_credentials` and `reviewer_instructions` in the package. Keep the
   account and its data in place for later reviews, and restore the sample data
   after each run (the test cases add a form and publish one).
3. **Domain verification.** The portal shows a challenge token under **MCPs →
   Connect → Connect MCP server**. It must be served as plain text (the token
   only, no JSON) at
   `https://admin.bettercollected.com/.well-known/openai-apps-challenge`.
   The webapp serves it there from the `OPENAI_APPS_CHALLENGE` setting (#1619):
   set that setting on the hosted webapp to the token, deploy, check that
   `curl https://admin.bettercollected.com/.well-known/openai-apps-challenge`
   prints the token alone, then verify in the portal. While the setting is unset
   the path answers 404.
4. **Sign-in works from ChatGPT.** Test with a private custom MCP server in
   ChatGPT against production before submitting. ChatGPT identifies itself with
   its client ID metadata document, `https://chatgpt.com/oauth/client.json`, and
   returns to `https://chatgpt.com/connector_platform_oauth_redirect` (its
   stable redirect, used because the server returns `iss` in the authorization
   response). That host is in `MCP_OAUTH_REDIRECT_HOSTS` by default.
   ChatGPT's document lists `none` and `private_key_jwt` as the token endpoint
   methods it can use, with `private_key_jwt` as its preference, and our server
   supports `none`: the server must accept the document and use `none`, the
   one method both sides support.
5. **Tool annotations.** Every tool needs explicit `readOnlyHint`,
   `destructiveHint` and `openWorldHint` (rollout step 4); the MCP scan flags
   tools without them.

## Package and submit

Build the ZIP with the packaging script. It refuses to build while
`demo_recording_url` or `release_notes` is still a `TODO` (CI accepts them, so
the package can live in the repository before it is ready), and zips only
`plugin.json`, `mcp.json`, `skills/` and `assets/` at the root of the ZIP, not
this README:

```bash
python3 .github/scripts/package_chatgpt_plugin.py --out ~
```

Then, in an OpenAI organization with business verification done for Sireto
B.V., as an owner or a member with **Apps Management Write**:

1. Open [Plugins](https://platform.openai.com/plugins), choose **Upload new or
   existing plugin**, pick the verified developer identity and upload the ZIP.
2. Resolve what the automated checks report under **Metadata & Skills** (the
   listing, the skill scan, which can take up to two hours) and **MCPs** (the
   server's tools and annotations).
3. Under **MCPs**, connect the server: complete the domain verification
   challenge, then sign in with the demo account.
4. Enter the reviewer credentials (step 2 above) and check the imported test
   cases.
5. **Submit for review** and accept the policy attestations. Review feedback
   arrives by email. Once approved, publish the version from the plugin's page.

Changes to the tools need no new ZIP: OpenAI scans the MCP server daily, and
**MCPs → Rescan** checks right after a deploy. The listing, skill or icon
change only with a new ZIP uploaded to the same plugin. The MCP server URL
cannot be changed by an upload; that needs OpenAI support.

## Listing

| Field | Value |
|---|---|
| Name | bettercollected |
| Subtitle (`shortDescription`, 30 characters at most) | Privacy-friendly forms |
| Developer | Sireto B.V. (the directory shows the verified developer identity) |
| Category | Productivity |
| Website | https://bettercollected.com |
| Support | https://github.com/bettercollected/bettercollected/issues |
| Privacy policy | https://bettercollected.com/privacy-policy/ |
| Terms of service | https://bettercollected.com/terms-of-service/ |

The icon is the Claude plugin's: a dark "b" on a transparent background. It
has no dark-theme variant yet (`logoDark`, `composerIconDark`, optional), so it
may be hard to see in dark mode; a light variant needs to be designed and added
under `assets/`.

## Test cases

Five positive and three negative cases, as OpenAI requires for the first
review, in `plugin.json` under `review.test_cases`. They use the demo
account's sample data:

- Positive: create a form from an outline; add a question with a preview;
  read three responses; list pending deletion requests; publish a draft after
  confirming.
- Negative: delete a form (no tool for it); approve deletion requests (a
  person decides in the dashboard); email respondents (no tool, and responses
  stay where they are).

Run all eight on the demo account before each submission, and record the demo
from that run.
