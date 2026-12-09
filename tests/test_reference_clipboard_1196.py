"""Exercise the actual clipboard handler against browser API fixtures."""

from functools import lru_cache
import json
import os
from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROLLDOWN = ROOT / "node_modules/.bin/rolldown"


@lru_cache(maxsize=1)
def results():
    if not ROLLDOWN.exists() or not which("node"):
        pytest.skip("needs node + npm install")
    with TemporaryDirectory(prefix=".ca-reference-clipboard-", dir=ROOT) as directory:
        entry = Path(directory) / "test.mjs"
        build = subprocess.run(
            [str(ROLLDOWN), "-c", "tests/js/reference_clipboard_1196.config.mjs"],
            cwd=ROOT, env={**os.environ, "OUT": str(entry)}, capture_output=True, text=True, timeout=30,
        )
        assert build.returncode == 0, build.stderr
        run = subprocess.run(["node", str(entry)], cwd=ROOT, capture_output=True, text=True, timeout=10)
        assert run.returncode == 0, run.stderr
        return json.loads(run.stdout)


def test_reference_clipboard_keeps_original_png_bytes():
    assert results()["direct"] == {"outcome": "copied", "decodes": 0, "writes": 1, "revoked": 0, "exactPng": True}


def test_reference_clipboard_rejects_unsuccessful_response():
    assert results()["missing"] == {"outcome": "error", "decodes": 0, "writes": 0, "revoked": 0, "exactPng": False}


def test_reference_clipboard_releases_the_converted_image():
    assert results()["converted"] == {"outcome": "copied", "decodes": 1, "writes": 1, "revoked": 1, "exactPng": True}


@pytest.mark.parametrize("case", ["unreadable", "badEncoding", "deniedClipboard"])
def test_reference_clipboard_errors_settle_and_release_the_source(case):
    assert results()[case] == {"outcome": "error", "decodes": 1, "writes": 0, "revoked": 1, "exactPng": False}
