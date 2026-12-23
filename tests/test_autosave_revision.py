"""A slow project save must not acknowledge edits it did not persist."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_autosave_keeps_later_edits_pending():
    build = ROOT / "node_modules/.bin/rolldown"
    if not build.exists() or not shutil.which("node"):
        pytest.skip("needs node + npm install")
    with TemporaryDirectory(dir=ROOT) as tmp:
        path = Path(tmp)
        for name in ("autosave.ts", "history.ts"):
            shutil.copy(ROOT / "src" / name, path)
        shutil.copy(ROOT / "tests/js/autosave_revision.ts", path)
        (path / "jobs.ts").write_text("export const errorText = String")
        (path / "projects.ts").write_text("""
            export const coversOf = () => []
            export const saveProject = (...args) => globalThis.write(...args)
            export const call = (_, { body }) => { globalThis.version = JSON.parse(body) }
        """)
        subprocess.run([str(build), "autosave_revision.ts", "--platform", "node", "--external", "tldraw",
                        "--format", "esm", "--file", "test.mjs"], cwd=path, check=True, timeout=30)
        subprocess.run(["node", "test.mjs"], cwd=path, check=True, timeout=20)
