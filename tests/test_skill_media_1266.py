"""Exercise ZIP discovery and the shared image placement handler with a local store."""

import json
from pathlib import Path
from shutil import which
import os
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
ROLLDOWN = ROOT / "node_modules/.bin/rolldown"


def test_installed_zip_media_reuses_the_exact_bytes_and_canvas_crop(tmp_path):
    if not ROLLDOWN.exists() or not which("node"):
        pytest.skip("needs node + npm install")
    out = tmp_path / "skill-media.mjs"
    subprocess.run([str(ROLLDOWN), "-c", "tests/js/skill_media_1266.config.mjs"], cwd=ROOT,
                   check=True, env={**os.environ, "OUT": str(out)}, timeout=30)
    runner = tmp_path / "run.mjs"
    runner.write_text("globalThis.location = new URL('http://fixture.local');\nawait import('./skill-media.mjs');\n")
    report = tmp_path / "pages.json"
    subprocess.run(["node", str(runner)], cwd=ROOT, check=True, timeout=30,
                   env={**os.environ, "SKILL_PAGE_REPORT": str(report)})
    from ComfyArt.api.mcp import _payload_to_content
    from ComfyArt.bot._cli_common import TOOL_RESULT_CAP
    from ComfyArt.bot.local_llm import _CACHED_SKILL_NOTE, cap_tool_result

    fixture = json.loads(report.read_text(encoding="utf-8"))
    page_lengths = {}
    for key in ("escaped", "unicode", "instructions"):
        pages = fixture[key]["pages"]
        original = fixture[key]["original"]
        offset = 0
        parts = []
        page_lengths[key] = lengths = []
        for i, result in enumerate(pages):
            wire = _payload_to_content(dict(result))[0]["text"]
            lengths.append(len(wire))
            for lang, prefix in _CACHED_SKILL_NOTE.items():
                assert len(prefix + wire) <= TOOL_RESULT_CAP, (key, lang, len(wire), len(prefix))
                assert cap_tool_result(prefix + wire, "skill", {"action": "read"}, lang) == prefix + wire
            page = json.loads(wire)
            assert page["offset"] == offset
            content = page["content"]
            offset += len(content.encode("utf-16-le")) // 2
            assert page["total_chars"] == len(original.encode("utf-16-le")) // 2
            has_more = i < len(pages) - 1
            assert page["has_more"] is has_more
            assert page["next_offset"] == (offset if has_more else None)
            parts.append(content)
        assert "".join(parts) == original
    assert len(fixture["escaped"]["original"]) < 3000
    assert fixture["unicode"]["pages"][0]["next_offset"] == 2999
    assert fixture["one"]["content"] == "🖌"
    assert fixture["one"]["next_offset"] == 3001
    assert 'action="resources"' in fixture["instructions"]["pages"][0]["resources_note"]
    print("Serialized skill page lengths", page_lengths)
