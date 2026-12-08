"""Register the chat preview attribution runtime suite in the merge Gate."""

import re
import subprocess
from pathlib import Path

import pytest
from conftest import node_ready


@pytest.mark.skipif(not node_ready(), reason="needs node and node_modules")
def test_chat_generation_output_attribution():
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["node", "--experimental-strip-types", "--experimental-test-isolation=none",
         "--test", "--test-reporter=tap", "tests/test_chat_generation_outputs.mjs"],
        cwd=root, capture_output=True, text=True, timeout=20,
    )
    assert result.returncode == 0, (result.stdout, result.stderr)
    passed = re.search(r"^# pass (\d+)$", result.stdout, re.MULTILINE)
    assert passed and int(passed[1]) >= 4, result.stdout
