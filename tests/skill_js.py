"""Run a bundled skill test and leave only its JSON report in the caller's cache."""
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def run_skill_report(config: str, **build_env: str) -> dict:
    with TemporaryDirectory(prefix="comfyart-skill-") as directory:
        out = str(Path(directory) / "report.mjs")
        subprocess.run(
            [str(ROOT / "node_modules/.bin/rolldown"), "-c", f"tests/js/{config}/rolldown.config.mjs"],
            cwd=ROOT, check=True, capture_output=True, env={**os.environ, **build_env, "OUT": out},
        )
        result = subprocess.run(["node", out], check=True, capture_output=True, text=True, timeout=60)
        return json.loads(result.stdout)
