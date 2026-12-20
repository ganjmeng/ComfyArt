"""Shared ZIP reader, no network or model required."""
import os
from pathlib import Path
import shutil
import subprocess

import pytest


def test_design_brief(tmp_path):
    root = Path(__file__).resolve().parents[1]
    if not shutil.which("node") or not (root / "node_modules/rolldown").exists():
        pytest.skip("requires Node and npm install")
    bundle = tmp_path / "design.mjs"
    subprocess.run(["node", "--input-type=module", "-e", """
        import { rolldown } from 'rolldown'
        import config from './tests/js/skillpage960/rolldown.config.mjs'
        const build = await rolldown({ ...config, input: 'tests/js/skillpage960/design.ts' })
        await build.write(config.output)
        await build.close()
    """], cwd=root, env={**os.environ, "OUT": str(bundle)}, check=True, timeout=45)
    subprocess.run(["node", str(bundle)], cwd=root, check=True, timeout=30)
