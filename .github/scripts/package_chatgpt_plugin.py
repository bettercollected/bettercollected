#!/usr/bin/env python3
"""Build the ZIP of the ChatGPT plugin (plugins/chatgpt) for OpenAI's plugin
directory, after checking that nothing still waits to be filled in.

The package keeps two placeholders while it is not ready to submit:
``review.demo_recording_url`` and ``publication.release_notes``. CI accepts
them (the package lives in the repository before it can be submitted); this
script refuses them, so a placeholder can never be uploaded.

    python3 .github/scripts/package_chatgpt_plugin.py [--out DIR]

The ZIP holds the plugin root's files directly: plugin.json, mcp.json,
skills/ and assets/, and nothing else (not the README).
"""

import argparse
import json
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "plugins" / "chatgpt"
CONTENTS = ("plugin.json", "mcp.json", "skills", "assets")


def problems(manifest: dict) -> list:
    """What still keeps the package from being submitted, as readable lines."""
    found = []
    openai = manifest.get("extensions", {}).get("com.openai", {})
    url = str(openai.get("review", {}).get("demo_recording_url", "")).strip()
    parts = urlsplit(url)
    if url.upper().startswith("TODO") or parts.scheme != "https" or not parts.netloc:
        found.append("review.demo_recording_url must be the https URL of the demo recording")
    notes = str(openai.get("publication", {}).get("release_notes", "")).strip()
    if not notes or notes.upper().startswith("TODO"):
        found.append("publication.release_notes must describe this version")
    return found


def _files(plugin: Path):
    for name in CONTENTS:
        path = plugin / name
        if path.is_file():
            yield path
        else:
            for child in sorted(path.rglob("*")):
                if child.is_file() and not child.is_symlink():
                    yield child


def build(plugin: Path, out: Path) -> Path:
    manifest = json.loads((plugin / "plugin.json").read_text(encoding="utf-8"))
    found = problems(manifest)
    if found:
        raise SystemExit("Not ready to package:\n- " + "\n- ".join(found))
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"bettercollected-chatgpt-{manifest['version']}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in _files(plugin):
            archive.write(path, path.relative_to(plugin).as_posix())
    return target


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path.cwd(), help="where to write the ZIP")
    args = parser.parse_args(argv)
    print(build(PLUGIN, args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
