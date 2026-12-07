"""Verify the two clean local Seedream lanes before permitting an official price request."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from xml.etree.ElementTree import parse


here = Path(__file__).resolve().parent
scenario_path = here / "scenario.json"
raw = scenario_path.read_bytes()
digest = sha256(raw).hexdigest()
assert digest == "5d05d752a950b66cbc62391b79c2b7d45978b14935c860d477edae0ecda245a6"
scenario = json.loads(raw)
repo = sys.argv[1]
refs = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"],
                               text=True).splitlines()
assert scenario["pins"] == dict(zip(("head", "tree", "dist"), refs, strict=True))
assert subprocess.check_output(["git", "-C", repo, "status", "--porcelain"]) == b""

for lane, count in (("cancel-dry-02", 0), ("start-dry-02", 1)):
    path = here / lane
    receipt = json.loads((path / "evidence.json").read_bytes())
    [suite] = parse(path / "browser.xml").getroot().findall("testsuite")
    assert suite.get("tests") == "1" and all(suite.get(key) == "0" for key in ("failures", "errors", "skipped"))
    assert receipt["verified"] and receipt["scenario_sha256"] == digest
    assert all(receipt[key] == scenario[key] for key in
               ("pins", "stage", "role", "model", "tier", "prompt_sha256", "brief_sha256", "intake_answers"))
    assert all(receipt[key] == count for key in ("native_starts", "supplier_submits", "canvas_images"))
    assert all(receipt[key] == 0 for key in
               ("source_count", "supplier_uploads", "stage_two_quotes", "actual_external_cost_usd", "external_requests"))
    assert receipt["native_action_http"] == 202
    if not count:
        assert not any(receipt[key] for key in ("browser_jobs", "supplier_blocked", "fallback_blocks"))
        assert receipt["cancel"]["selected"] == ["cancel"] and receipt["wallet_delta_usd"] == "0"
        assert receipt["price_attempts"] == 1 and receipt["official_price"] is False
    else:
        assert receipt["supplier_and_canvas_pixels"] == [2048, 2048] and receipt["duplicate_reservation_blocked"]
        assert receipt["canvas_sha256"] == receipt["supplier_fixture"]["sha256"]
print(refs[0], digest)
