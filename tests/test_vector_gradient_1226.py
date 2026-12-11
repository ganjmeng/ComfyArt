"""Distinct native vector shapes keep separate SVG paint and clip definitions."""

from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory

import pytest

ROOT = Path(__file__).resolve().parent.parent
ROLLDOWN = ROOT / "node_modules/.bin/rolldown"


def _check_vector_fixture(name):
    if not ROLLDOWN.exists() or not which("node"):
        pytest.skip("needs node + npm install")
    with TemporaryDirectory(prefix=".ca-vector-test-", dir=ROOT) as directory:
        entry = Path(directory) / "gradient.mjs"
        subprocess.run(
            [str(ROLLDOWN), f"tests/js/{name}", "--platform", "node",
             "--format", "esm", "--file", str(entry)],
            cwd=ROOT, check=True, capture_output=True, text=True, timeout=30,
        )
        subprocess.run(["node", str(entry)], cwd=ROOT, check=True, timeout=10)


def test_native_vector_gradient_definitions_are_unique():
    _check_vector_fixture("vector_gradient_1226.tsx")


def test_native_vector_paths_normalize_subpaths_and_validate_geometry():
    _check_vector_fixture("editable_path_1226.ts")
