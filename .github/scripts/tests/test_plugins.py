"""Checks of the Claude and ChatGPT plugin packages (standard library only).

The Claude plugin (plugins/bettercollected) signs in with OAuth, so it must not
carry an API key; the ChatGPT package (plugins/chatgpt) must meet OpenAI's
submission rules (docs: developers.openai.com/plugins/deploy/submission); both
point at the same MCP server, and share the `forms` skill as two identical files.

Run: python3 -m unittest discover -s .github/scripts/tests
 or: uv run --no-project --with pytest pytest .github/scripts/tests
"""

import ast
import json
import re
import struct
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CLAUDE = ROOT / "plugins" / "bettercollected"
CHATGPT = ROOT / "plugins" / "chatgpt"
MCP_SERVER = ROOT / "backend" / "backend" / "app" / "mcp" / "server.py"

MCP_URL = "https://admin.bettercollected.com/api/v1/mcp/"
ISSUER = "https://admin.bettercollected.com/api/v1/oauth"
SCOPES = {
    "forms:read",
    "forms:write",
    "responses:read",
    "deletion_requests:read",
    "offline_access",
}
# developers.openai.com/plugins/deploy/submission-errors, plugin_category_unknown
CATEGORIES = {
    "Productivity",
    "Creativity",
    "Developer Tools",
    "Business & Operations",
    "Data & Analytics",
    "Communication",
    "Education & Research",
    "Security",
    "Finance",
    "Healthcare",
    "Travel",
    "Entertainment",
    "Other",
}
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _walk(value, path=""):
    """Every (path, key, value) in a JSON document."""
    if isinstance(value, dict):
        for key, item in value.items():
            yield path, key, item
            yield from _walk(item, f"{path}/{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _walk(item, f"{path}/{i}")


def _front_matter(text: str) -> dict:
    """The flat `key: value` front matter of a SKILL.md."""
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    if not match:
        return {}
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    fields["__body__"] = match.group(2).strip()
    return fields


def _png_size(path: Path):
    data = path.read_bytes()[:24]
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def _tool_names() -> set:
    """The functions of the MCP server decorated with `@mcp.tool(...)`."""
    tree = ast.parse(MCP_SERVER.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorator in node.decorator_list:
                target = decorator.func if isinstance(decorator, ast.Call) else decorator
                if ast.unparse(target) == "mcp.tool":
                    names.add(node.name)
    return names


class ClaudePluginTest(unittest.TestCase):
    def setUp(self):
        self.manifest = _json(CLAUDE / ".claude-plugin" / "plugin.json")
        self.mcp = _json(CLAUDE / ".mcp.json")

    def test_manifest_fields(self):
        m = self.manifest
        self.assertEqual(m["name"], "bettercollected")
        self.assertRegex(m["version"], SEMVER)
        self.assertGreaterEqual(int(m["version"].split(".")[0]), 1)
        for field in (
            "description",
            "homepage",
            "privacyPolicyUrl",
            "termsOfServiceUrl",
            "supportUrl",
            "documentationUrl",
        ):
            self.assertTrue(m.get(field), field)
        for field in ("homepage", "privacyPolicyUrl", "termsOfServiceUrl", "supportUrl"):
            self.assertTrue(m[field].startswith("https://"), field)

    def test_no_api_key_left(self):
        self.assertNotIn("userConfig", self.manifest)
        for folder in (CLAUDE, CHATGPT):
            for path in folder.rglob("*"):
                if path.is_file() and path.suffix in {".json", ".md"}:
                    text = path.read_text(encoding="utf-8")
                    self.assertNotIn("user_config", text, path)
                    self.assertNotIn("api_key", text, path)

    def test_mcp_server_signs_in_with_oauth(self):
        servers = self.mcp["mcpServers"]
        self.assertEqual(list(servers), ["bettercollected"])
        server = servers["bettercollected"]
        self.assertEqual(server["type"], "http")
        self.assertEqual(server["url"], MCP_URL)
        # any header (an Authorization one above all) would stop the OAuth flow
        self.assertNotIn("headers", server)
        self.assertNotIn("headersHelper", server)
        self.assertNotIn("Authorization", json.dumps(self.mcp))

    def test_marketplace_lists_the_plugin(self):
        marketplace = _json(ROOT / ".claude-plugin" / "marketplace.json")
        entries = {p["name"]: p for p in marketplace["plugins"]}
        entry = entries["bettercollected"]
        self.assertEqual((ROOT / entry["source"]).resolve(), CLAUDE)
        self.assertEqual(entry["description"], self.manifest["description"])


class ChatGPTPluginTest(unittest.TestCase):
    def setUp(self):
        self.manifest = _json(CHATGPT / "plugin.json")
        self.openai = self.manifest["extensions"]["com.openai"]
        self.interface = self.openai["interface"]
        self.mcp = _json(CHATGPT / "mcp.json")

    def test_manifest_identity(self):
        m = self.manifest
        self.assertEqual(
            m["$schema"], "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
        )
        self.assertRegex(m["name"], KEBAB)
        self.assertLessEqual(len(m["name"]), 64)
        self.assertRegex(m["version"], SEMVER)
        self.assertLessEqual(len(m.get("description", "")), 4000)
        self.assertLessEqual(len(m.get("keywords", [])), 25)

    def test_listing_fields_and_limits(self):
        i = self.interface
        for field, limit in (
            ("displayName", 30),
            ("shortDescription", 30),
            ("longDescription", 4000),
            ("developerName", 80),
        ):
            self.assertTrue(i.get(field, "").strip(), field)
            self.assertLessEqual(len(i[field]), limit, field)
        for field in ("displayName", "shortDescription"):
            self.assertNotIn("\n", i[field], field)
        self.assertIn(i["category"], CATEGORIES)
        self.assertLessEqual(len(i.get("capabilities", [])), 20)
        for capability in i.get("capabilities", []):
            self.assertLessEqual(len(capability), 120)
        prompts = i.get("defaultPrompt", [])
        self.assertLessEqual(len(prompts), 3)
        self.assertEqual(len(prompts), len(set(prompts)))
        for prompt in prompts:
            self.assertLessEqual(len(prompt), 128)
            self.assertNotIn("@", prompt)

    def test_listing_urls_match_the_claude_plugin(self):
        claude = _json(CLAUDE / ".claude-plugin" / "plugin.json")
        i = self.interface
        self.assertEqual(i["websiteURL"], claude["homepage"])
        self.assertEqual(i["supportURL"], claude["supportUrl"])
        self.assertEqual(i["privacyPolicyURL"], claude["privacyPolicyUrl"])
        self.assertEqual(i["termsOfServiceURL"], claude["termsOfServiceUrl"])
        for field in ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL"):
            self.assertTrue(i[field].startswith("https://"), field)
            self.assertLessEqual(len(i[field]), 1024, field)

    def test_icons_exist_and_are_square(self):
        for field in ("logo", "composerIcon", "logoDark", "composerIconDark"):
            if field not in self.interface:
                continue
            ref = self.interface[field]
            self.assertTrue(ref.startswith("./assets/"), field)
            path = CHATGPT / ref
            self.assertTrue(path.is_file(), ref)
            self.assertLessEqual(path.stat().st_size, 5 * 1024 * 1024)
            size = _png_size(path)
            self.assertIsNotNone(size, f"{ref} is not a PNG")
            width, height = size
            self.assertEqual(width, height, ref)
            self.assertTrue(48 <= width <= 4096, ref)
        self.assertIn("logo", self.interface)

    def test_review_cases(self):
        review = self.openai["review"]
        cases = review["test_cases"]
        self.assertEqual(len(cases["positive"]), 5)
        self.assertEqual(len(cases["negative"]), 3)
        tools = _tool_names()
        self.assertIn("publish_form", tools)  # the parser still finds the tools
        for case in cases["positive"]:
            for field in ("description", "prompt", "tools_triggered", "expected_behavior"):
                self.assertTrue(case.get(field, "").strip(), field)
            for name in case["tools_triggered"].split(","):
                self.assertIn(name.strip(), tools, case["description"])
        for case in cases["negative"]:
            for field in ("description", "prompt"):
                self.assertTrue(case.get(field, "").strip(), field)
        self.assertIn("demo_recording_url", review)
        self.assertIn("release_notes", self.openai["publication"])

    def test_no_credentials_or_secrets_in_the_package(self):
        for document in (self.manifest, self.mcp):
            for _, key, _ in _walk(document):
                self.assertNotIn(
                    key,
                    {
                        "test_credentials",
                        "reviewer_instructions",
                        "headers",
                        "clientSecret",
                        "client_secret",
                    },
                )

    def test_mcp_server_uses_oauth_with_cimd(self):
        self.assertEqual(
            self.mcp["$schema"], "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
        )
        servers = self.mcp["mcpServers"]
        self.assertEqual(len(servers), 1, "one MCP server per plugin")
        (server,) = servers.values()
        self.assertEqual(server["type"], "streamable-http")
        self.assertEqual(server["url"], MCP_URL)
        claude = _json(CLAUDE / ".mcp.json")["mcpServers"]["bettercollected"]
        self.assertEqual(server["url"], claude["url"])
        auth = server["extensions"]["com.openai"]["auth"]
        self.assertEqual(auth["type"], "oauth")
        self.assertEqual(auth["authorizationUrl"], f"{ISSUER}/authorize")
        self.assertEqual(auth["tokenUrl"], f"{ISSUER}/token")
        # for cimd and dcr, `client` holds `mode` only
        self.assertEqual(auth["client"], {"mode": "cimd"})
        self.assertNotIn("registrationUrl", auth)
        self.assertEqual(auth.get("resource", MCP_URL), MCP_URL)
        for field in ("baseScopes", "defaultScopes"):
            self.assertLessEqual(set(auth.get(field, [])), SCOPES, field)


class SharedFilesTest(unittest.TestCase):
    def test_forms_skill_copies_are_identical(self):
        claude = (CLAUDE / "skills" / "forms" / "SKILL.md").read_bytes()
        chatgpt = (CHATGPT / "skills" / "forms" / "SKILL.md").read_bytes()
        self.assertEqual(
            claude,
            chatgpt,
            "plugins/chatgpt/skills/forms/SKILL.md must be a copy of "
            "plugins/bettercollected/skills/forms/SKILL.md",
        )

    def test_icon_copies_are_identical(self):
        self.assertEqual(
            (CLAUDE / ".claude-plugin" / "icon.png").read_bytes(),
            (CHATGPT / "assets" / "icon.png").read_bytes(),
        )

    def test_chatgpt_skills_meet_openai_rules(self):
        name = _json(CHATGPT / "plugin.json")["name"]
        skills = [p for p in (CHATGPT / "skills").iterdir() if p.is_dir()]
        self.assertTrue(skills, "a public ZIP needs at least one skill")
        for folder in skills:
            self.assertFalse(folder.name.startswith("."))
            fields = _front_matter((folder / "SKILL.md").read_text(encoding="utf-8"))
            self.assertTrue(fields.get("name"), folder)
            self.assertTrue(fields.get("description"), folder)
            self.assertLessEqual(len(fields["description"]), 1024)
            self.assertTrue(fields["__body__"])
            self.assertLessEqual(len(f"{name}:{fields['name']}"), 64)


if __name__ == "__main__":
    unittest.main()
