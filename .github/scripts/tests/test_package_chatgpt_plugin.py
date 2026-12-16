"""Checks of .github/scripts/package_chatgpt_plugin.py: it refuses a package
whose placeholders are not filled in, and zips only what OpenAI accepts."""

import copy
import importlib.util
import json
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "package_chatgpt_plugin",
    Path(__file__).resolve().parents[1] / "package_chatgpt_plugin.py",
)
package = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(package)


def _filled(manifest: dict) -> dict:
    manifest = copy.deepcopy(manifest)
    openai = manifest["extensions"]["com.openai"]
    openai["review"]["demo_recording_url"] = "https://example.org/demo.mp4"
    openai["publication"]["release_notes"] = "First version."
    return manifest


class PackageTest(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads((package.PLUGIN / "plugin.json").read_text())

    def test_the_committed_placeholders_are_refused(self):
        found = package.problems(self.manifest)
        self.assertEqual(len(found), 2, found)
        with tempfile.TemporaryDirectory() as out:
            with self.assertRaises(SystemExit):
                package.build(package.PLUGIN, Path(out))
            self.assertEqual(list(Path(out).iterdir()), [])

    def test_the_demo_recording_must_be_an_https_url(self):
        for url in ("", "TODO: later", "todo", "http://example.org/demo", "https://", "demo.mp4"):
            manifest = _filled(self.manifest)
            manifest["extensions"]["com.openai"]["review"]["demo_recording_url"] = url
            self.assertEqual(len(package.problems(manifest)), 1, url)

    def test_the_release_notes_must_be_written(self):
        for notes in ("", "  ", "TODO: replace"):
            manifest = _filled(self.manifest)
            manifest["extensions"]["com.openai"]["publication"]["release_notes"] = notes
            self.assertEqual(len(package.problems(manifest)), 1, notes)

    def test_a_filled_package_zips_only_its_contents(self):
        self.assertEqual(package.problems(_filled(self.manifest)), [])
        with tempfile.TemporaryDirectory() as tmp:
            plugin = Path(tmp) / "chatgpt"
            shutil.copytree(package.PLUGIN, plugin)
            (plugin / "plugin.json").write_text(json.dumps(_filled(self.manifest)))
            target = package.build(plugin, Path(tmp) / "out")
            self.assertEqual(
                target.name, f"bettercollected-chatgpt-{self.manifest['version']}.zip"
            )
            with zipfile.ZipFile(target) as archive:
                names = archive.namelist()
        self.assertIn("plugin.json", names)
        self.assertIn("mcp.json", names)
        self.assertIn("skills/forms/SKILL.md", names)
        self.assertIn("assets/icon.png", names)
        self.assertNotIn("README.md", names)
        for name in names:
            self.assertTrue(name.split("/")[0] in package.CONTENTS, name)


if __name__ == "__main__":
    unittest.main()
