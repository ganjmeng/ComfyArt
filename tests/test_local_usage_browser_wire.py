"""#1155 Local job accounting transport with an offline network fixture."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess

import pytest

from conftest import node_ready

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.skipif(not node_ready(), reason="needs node and node_modules")
def test_wave_speed_usage_ids_follow_the_job_and_confirmation(tmp_path):
    bundle = tmp_path / "usage-wire.mjs"
    build = subprocess.run(
        [str(ROOT / "node_modules/.bin/rolldown"), "-c", "tests/js/storyboard/rolldown.config.mjs"],
        cwd=ROOT, env={"PATH": os.environ["PATH"], "OUT": str(bundle), "STORYBOARD_ENTRY": "usage_wire.ts"},
        timeout=30, capture_output=True, text=True,
    )
    assert build.returncode == 0, build.stderr
    test = subprocess.run(["node", str(bundle)], timeout=30, capture_output=True, text=True)
    assert test.returncode == 0, test.stderr


def test_usage_link_comes_from_the_command_envelope():
    commands = (ROOT / "src/botCommands.ts").read_text()
    assert "msg.usage_linked === true" in commands
    assert "msg.args?.usage_linked" not in commands
    assert "msg.args.usage_linked" not in commands
    assert 'command_id: msg.id, client_id: CLIENT_ID, project, action: msg.action' in commands
    assert "msg.chat ?? '', msg.id, usageCommand" in commands
