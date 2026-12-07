"""Independently verify the exact Morning Isle heartbeat-only candidate."""
import json
from pathlib import Path
import re
import subprocess
import sys

BASE = "3a03eb76bf77f079939c1813f14947576d9a0689"
DIST = "beca1a027a80cf6b81d67917345eb996fc0692bc"
PATCH_ID = "73b19bca820436c52b4b94f2b4ad56d58150417e"
FILES = ["bot/agent_loop.py", "tests/test_agent_budget_391_el.py"]
KEYS = ("head", "tree", "dist")


def load_pin(path):
    payload = json.loads(path.read_text())
    pin = {key: payload[key] for key in KEYS}
    assert all(isinstance(sha, str) and re.fullmatch(r"[0-9a-f]{40}", sha) for sha in pin.values())
    assert pin["head"] != BASE and pin["dist"] == DIST
    return pin


def verify_candidate(repository, pin):
    def git(*args):
        return subprocess.check_output(["git", "-C", str(repository), *args], text=True)

    assert not git("status", "--porcelain"), "Candidate checkout must be clean"
    assert git("rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist", "HEAD^").splitlines() == [*pin.values(), BASE]
    assert git("diff", "--name-only", BASE, "HEAD").splitlines() == FILES
    patch = git("diff", "--no-ext-diff", BASE, "HEAD")
    actual_patch = subprocess.run(["git", "patch-id", "--stable"], input=patch,
                                  check=True, capture_output=True, text=True).stdout.split()[0]
    assert actual_patch == PATCH_ID, "Only the verified #1207 heartbeat patch is approved"


if __name__ == "__main__":
    repository, pin_file = map(Path, sys.argv[1:])
    pin = load_pin(pin_file)
    verify_candidate(repository, pin)
    print(pin["head"])
