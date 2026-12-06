"""Build a minimal baseline manifest without credentials, URLs or provider tokens."""
import json
import re
from pathlib import Path

root = Path(__file__).resolve().parent
trace = root / "main" / "in-flight"
held = json.loads((trace / "held-reload-wire.json").read_text())
final = json.loads((trace / "settled-wire.json").read_text())
old_frame = held["original_client_wait"]
document = held["original_document_wait"]
holder = held["holder_id"]
assert old_frame in held["browser_ws_frames"]
assert document["id"] == old_frame["data"]["id"]
assert document["sid"] == old_frame["sid"]
assert document["holders"] == [holder]
assert held["before_reload"]["id"] == held["after_reload"]["id"] == "ws:task2"
assert {"action": "close", "sid": old_frame["sid"]} in held["ws_lifecycle"]
assert len(held["supplier_submits"]) == len(final["supplier_submits"]) == 2
assert len(final["canvas"]) == 2
assert final["actual_external_spend_usd"] == 0
assert not final["reattached_client_wait"]
replies = [event for event in final["browser_http"] if "/mcp_command_result" in event["path"]]
assert all(row["body"].get("command_id") != document["id"] for row in replies)
ledger = final["persisted_asks"][0]["multi_angle_state"]
assert ledger["final:1"]["status"] == "submitted" and not ledger["final:1"].get("delivered")
assert "final:2" not in ledger and "final:3" not in ledger
error = final["tools"][-1]["result"]
assert error.startswith("BrowserReplyUncertain:") and "closed before 'wait_generation' finished" in error
assert "'stop_code': 'error:browser_tab'" in final["provider_result"]
manifest = {
    "revision": final["revision"],
    "committed_dist_tree": final["dist"],
    "served_dist_index_sha256": final["served_dist_index_sha256"],
    "original_source_sha256": final["fixture"]["input_sha256"],
    "historical_preview_sha256": final["fixture"]["hosted_preview_sha256"],
    "old_wait_websocket_frame": old_frame,
    "old_document_javascript_receipt": document,
    "socket_lifecycle": held["ws_lifecycle"],
    "original_approval_ids": [entry["path"].split("/asks/", 1)[1].split("/", 1)[0]
                              for entry in final["original_start_approvals"]],
    "holder_and_supplier_id": {"holder": holder, "supplier_task": held["after_reload"]["id"]},
    "old_wait_replied": False,
    "reattached_wait_received": False,
    "requested_browser_timeout_s": old_frame["data"]["args"]["timeout_s"],
    "configured_server_allowance_s": 15,
    "observed_agent_turn_s": float(re.search(r"'turn_s': (\d+\.\d+)", final["provider_result"])[1]),
    "supplier_submissions": [
        {"model": model, "references": [final["supplier_uploads"][ref] for ref in body["images"]]}
        for model, body in final["supplier_submits"]
    ],
    "canvas_assets": [{"shape": asset["shape"], "asset": asset["asset"], "pixels": asset["pixels"]}
                      for asset in final["canvas"]],
    "expected_canvas_assets": 4,
    "observed_canvas_assets": len(final["canvas"]),
    "ledger": {"preview_delivered": ledger["preview"]["delivered"], "first_final_delivered": False,
               "first_final_status": ledger["final:1"]["status"], "additional_final_slots": []},
    "turn_stop_code": "error:browser_tab",
    "turn_error": error,
    "actual_external_spend_usd": 0,
}
(root / "main" / "wire-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
