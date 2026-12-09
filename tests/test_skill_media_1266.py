"""Exercise ZIP discovery and the shared image placement handler with a local store."""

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
    subprocess.run(["node", str(runner)], cwd=ROOT, check=True, timeout=30)
