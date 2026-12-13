"""Reactive canvas export checks keep intervening document changes observable."""

from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROLLDOWN = ROOT / "node_modules/.bin/rolldown"


def test_native_artboard_export_detects_intervening_edits():
    if not ROLLDOWN.exists() or not which("node"):
        pytest.skip("needs node + npm install")
    with TemporaryDirectory(prefix=".ca-artboard-export-test-", dir=ROOT) as directory:
        entry = Path(directory) / "test.mjs"
        subprocess.run(
            [str(ROLLDOWN), "tests/js/artboard_export_session_1226.ts", "--platform", "node",
             "--format", "esm", "--file", str(entry)],
            cwd=ROOT, check=True, capture_output=True, text=True, timeout=30,
        )
        subprocess.run(["node", str(entry)], cwd=ROOT, check=True, timeout=10)
