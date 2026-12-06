"""Reduce the two physical Chromium sessions to comparable wire facts."""
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parent
cases = {}
for mode in ("before-wait", "in-flight"):
    def read(name):
        return json.loads((root / mode / name).read_text())

    held = read("held-reload-wire.json")
    settled = read("settled-wire.json")
    holder = held["holder_id"]
    job = held["before_reload"]["id"]
    ledger = settled["persisted_asks"][0]["multi_angle_state"]
    replies = {req.get("body", {}).get("command_id") for req in settled["browser_http"]}
    waits = [
        {"command_id": cmd["data"]["id"], "socket": cmd["sid"],
         "browser_timeout_s": cmd["data"]["args"]["timeout_s"],
         "replied": cmd["data"]["id"] in replies}
        for cmd in settled["ws_commands"] if cmd["data"]["action"] == "wait_generation"
        and cmd["data"]["args"].get("ids") == [holder]
    ]
    runs = [
        {"model": model, "references": [settled["supplier_uploads"][ref] for ref in body["images"]]}
        for model, body in settled["supplier_submits"]
    ]
    assert job == held["after_reload"]["id"] == "ws:task2"
    assert len(held["supplier_submits"]) == 2
    assert held["supplier_held_polls"]
    assert all(run["references"][0]["sha256"] == settled["fixture"]["input_sha256"] for run in runs)
    assert all(len(run["references"]) == 2 for run in runs[1:])
    cases[mode] = {
        "revision": settled["revision"],
        "dist": settled["dist"],
        "holder_id_before_and_after_reload": holder,
        "supplier_id_before_and_after_reload": job,
        "holder_phase_at_capture": [held["before_reload"]["phase"], held["after_reload"]["phase"]],
        "websocket_lifecycle": held["ws_lifecycle"],
        "first_final_wait_commands": waits,
        "submit_count_while_held_after_reload": len(held["supplier_submits"]),
        "total_submits": len(runs),
        "submits_and_uploads": runs,
        "canvas": settled["canvas"],
        "ledger": {
            key: {field: value[field] for field in ("status", "delivered", "urls") if field in value}
            for key, value in ledger.items() if key == "preview" or key.startswith("final:")
        },
        "turn_result": settled["provider_result"],
        "elapsed_agent_turn_s": float(re.search(r"'turn_s': (\d+\.\d+)", settled["provider_result"])[1]),
        "actual_external_spend_usd": settled["actual_external_spend_usd"],
    }

assert cases["before-wait"]["total_submits"] == 4
assert len(cases["before-wait"]["canvas"]) == 4
assert len({run["references"][1]["sha256"] for run in cases["before-wait"]["submits_and_uploads"][1:]}) == 3
assert cases["in-flight"]["total_submits"] == 2
assert len(cases["in-flight"]["canvas"]) == 2
assert cases["in-flight"]["ledger"]["final:1"] == {"status": "submitted"}
assert cases["in-flight"]["first_final_wait_commands"]
assert not any(wait["replied"] for wait in cases["in-flight"]["first_final_wait_commands"])
(root / "flat-reload-wire.json").write_text(json.dumps(cases, ensure_ascii=False, indent=2) + "\n")
