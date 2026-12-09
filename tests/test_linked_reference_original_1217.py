"""Exercise the shared send path with in-memory canvas records and chat transport."""

import os
from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROLLDOWN = ROOT / "node_modules/.bin/rolldown"


def test_linked_reference_uses_each_automatically_attached_original_once():
    if not ROLLDOWN.exists() or not which("node"):
        pytest.skip("needs node + npm install")
    with TemporaryDirectory(prefix=".ca-linked-reference-test-", dir=ROOT) as directory:
        entry = Path(directory) / "test.mjs"
        build = subprocess.run(
            [str(ROLLDOWN), "-c", "tests/js/linked_reference_1217.config.mjs"],
            cwd=ROOT, env={**os.environ, "OUT": directory}, capture_output=True, text=True, timeout=30,
        )
        assert build.returncode == 0, build.stderr
        result = subprocess.run(["node", str(entry)], cwd=ROOT, capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr
