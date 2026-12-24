"""A slow project save must not acknowledge edits it did not persist."""
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("case", ["autosave_revision", "autosave_before_frame", "duplicate_project", "project_receipt"])
def test_autosave_revision(case):
    build = ROOT / "node_modules/.bin/rolldown"
    if not build.exists() or not shutil.which("node"):
        pytest.skip("needs node + npm install")
    with TemporaryDirectory(dir=ROOT) as tmp:
        path = Path(tmp)
        for name in ("autosave.ts", "history.ts"):
            shutil.copy(ROOT / "src" / name, path)
        shutil.copy(ROOT / f"tests/js/{case}.ts", path)
        (path / "i18n.ts").write_text("export const t = key => key")
        (path / "jobs.ts").write_text("export const errorText = String")
        if case in ("duplicate_project", "project_receipt"):
            shutil.copy(ROOT / "src/projects.ts", path)
            (path / "comfy.ts").write_text("export const api = (...args) => globalThis.request(...args)")
            (path / "id.ts").write_text("export const uuid = () => 'copy1234'")
            (path / "wsErrors.ts").write_text("export const wsBodyError = (_, fallback) => fallback")
        else:
            (path / "projects.ts").write_text("""
                export const checkProjectSnapshot = () => { throw new Error("unexpected restore") }
                export const duplicateProject = () => { throw new Error("unexpected copy") }
                export const openProject = () => { throw new Error("unexpected navigation") }
                export const coversOf = () => []
                export const loadProject = id => globalThis.readSavedProject(id)
                export const saveProject = (...args) => globalThis.write(...args)
                export const call = (_, { body }) => { globalThis.version = JSON.parse(body) }
            """)
        subprocess.run([str(build), f"{case}.ts", "--platform", "node", "--external", "tldraw",
                        "--format", "esm", "--file", "test.mjs"], cwd=path, check=True, timeout=30)
        subprocess.run(["node", "test.mjs"], cwd=path, check=True, timeout=20)
