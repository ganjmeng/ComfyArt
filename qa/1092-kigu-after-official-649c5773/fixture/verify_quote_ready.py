"""Require the matching browser long-wait and read-only dry evidence before official pricing."""

from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from xml.etree.ElementTree import parse


def sealed(path):
    [suite] = parse(path.with_name("browser.xml")).getroot().findall("testsuite")
    assert suite.get("tests") == "1"
    assert all(suite.get(key) == "0" for key in ("failures", "errors", "skipped"))
    return json.loads(path.read_bytes())


def verify(repo, scenario_path, delayed_path, cancelled_path):
    raw = scenario_path.read_bytes()
    scenario = json.loads(raw)
    scenario_sha = sha256(raw).hexdigest()
    refs = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"],
                                   text=True).splitlines()
    assert dict(zip(("head", "tree", "dist"), refs, strict=True)) == scenario["pins"]
    assert subprocess.check_output(["git", "-C", repo, "status", "--porcelain"]) == b""
    delayed, cancelled = sealed(delayed_path), sealed(cancelled_path)
    for receipt, mode in ((delayed, "delayed"), (cancelled, "cancel-fenced")):
        assert receipt["verified"] and receipt["mode"] == mode and receipt["scenario_sha256"] == scenario_sha
        assert all(receipt[key] == scenario[key] for key in
                   ("pins", "stage", "role", "model", "tier", "prompt_sha256", "brief_sha256", "intake_answers"))
        assert all(receipt[key] == 0 for key in
                   ("supplier_uploads", "stage_two_quotes", "source_count", "actual_external_cost_usd", "external_requests"))
    assert delayed["native_starts"] == delayed["supplier_submits"] == delayed["canvas_images"] == 1
    assert delayed["lease_seconds"] == 60 and delayed["wait_seconds"] >= 105
    assert delayed["duplicate_reservation_blocked"]
    assert delayed["canvas_sha256"] == delayed["supplier_fixture"]["sha256"]
    assert any(row["held"] and row["seconds_since_result_wait"] >= 60 for row in delayed["lease_renewals"])
    assert cancelled["official_price"] is False and cancelled["confirmed_job_posts"] == 0
    assert cancelled["native_starts"] == cancelled["supplier_submits"] == cancelled["canvas_images"] == 0
    assert cancelled["price_attempts"] == 1 and cancelled["wallet_delta_usd"] == "0"
    assert not any(cancelled[key] for key in ("browser_jobs", "supplier_blocked", "fallback_blocks"))
    assert cancelled["cancel"] == {"ask_id": cancelled["native_quote"]["ask_id"], "http": 202, "selected": ["cancel"]}
    return scenario["pins"]["head"], scenario_sha


if __name__ == "__main__":
    checkout, scenario, long_wait, dry_cancel = sys.argv[1:]
    print(*verify(checkout, Path(scenario), Path(long_wait), Path(dry_cancel)))
