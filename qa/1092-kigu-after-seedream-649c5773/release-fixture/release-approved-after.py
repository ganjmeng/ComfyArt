"""Release one fresh native, source-free KIGU quote after checking recorded scope."""

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import sleep, time


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def main():
    folder, out = (Path(arg).resolve(strict=True) for arg in sys.argv[1:3])
    assert folder == out.parent and out.name in {"live-after-01", "live-exact-01"}
    scenario_path = folder / "scenario.json"
    scenario = read(scenario_path)
    scenario_hash = sha(scenario_path.read_bytes())
    pins = scenario["pins"]
    repo = folder.parent / "comfyart-1092-kigu-after-one-shot/ComfyArt"
    actual = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"],
        text=True,
    ).splitlines()
    assert actual == [pins[k] for k in ("head", "tree", "dist")]
    assert not subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"])
    marker = folder / f"paid-after-only-attempt.{pins['head']}.{scenario_hash}"
    assert not marker.exists()
    canceled = folder / "official-01/evidence.json"
    receipt = read(canceled)
    expected_quote_sha = "c92f928de2a7f6f815f84337358fdd5c304e6c825ef86af9f85518cfc5b47125"
    assert sha(canceled.read_bytes()) == expected_quote_sha
    assert receipt["pins"] == pins and receipt["scenario_sha256"] == scenario_hash
    assert receipt["official_price"] and receipt["wallet_delta_usd"] == "0"
    assert receipt["quote_total_usd"] == "0.04" and receipt["cancel"]["selected"] == ["cancel"]
    assert receipt["native_starts"] == receipt["supplier_submits"] == receipt["canvas_images"] == 0
    [price] = receipt["prices"]
    assert price["model"] == scenario["model"] and price["parameters"] == scenario["tier"]
    assert receipt["intake_answers"] == scenario["intake_answers"]
    challenge_path = out / "review-ready.json"
    deadline = time() + 120
    while not challenge_path.is_file():
        if time() >= deadline:
            raise TimeoutError("Fresh native challenge was not ready")
        sleep(0.2)
    assert not challenge_path.is_symlink()
    raw = challenge_path.read_bytes()
    challenge = json.loads(raw)
    assert challenge["pins"] == pins and challenge["mode"] == "live"
    for key in ("scenario", "role", "stage", "model", "tier", "prompt_sha256"):
        assert challenge[key] == scenario[key]
    assert challenge["source_count"] == 0 and challenge["supplier_usd"] == "0.04"
    assert challenge["official_quote_sha256"] == expected_quote_sha
    assert re.fullmatch(r"[0-9a-f]{32}", challenge["nonce"])
    assert re.fullmatch(r"[0-9a-f]{32}", challenge["ask_id"])
    assert time() < challenge["expires_at"] and not marker.exists()
    tmp = out / ".release-approved.json"
    target = out / "release.json"
    with tmp.open("xb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())
    os.link(tmp, target)
    tmp.unlink()
    print("Released native KIGU After, US$0.04, no reference sources")


if __name__ == "__main__":
    main()
