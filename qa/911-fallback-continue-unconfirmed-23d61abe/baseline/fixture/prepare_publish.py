"""Package one synthetic witness, preserving the order of events and sanitizing runtime identifiers."""

import json
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ET


root = Path(__file__).resolve().parent.parent
run, output = (Path(arg).resolve() for arg in sys.argv[1:])
output.mkdir(exist_ok=False)
case = run / "missing-task-id"
for source, name in (("03-before-continue.jpg", "pending-before-continue.jpg"),
                     ("04-continue-quote.jpg", "fresh-quote-after-continue.jpg"),
                     ("05-after-continue.jpg", "after-new-start.jpg")):
    shutil.copyfile(case / source, output / name)
receipt = json.loads((case / "receipt.json").read_text())
assert receipt["supplier_cost_usd"] == "0" and receipt["external_provider_requests"] == 0
assert receipt["pending_holder_verified"]
assert len(receipt["chat_shape_refs"]) == 1 and receipt["chat_shape_refs"][0]["id"].startswith("shape:")
observed = receipt["continuation"]
assert observed["continue_http"] == 200 and observed["fresh_quote_visible"] and observed["start_clicked"]
assert observed["provider_posts_before_fresh_start"] == 0 and len(observed["observed_provider_posts"]) == 1
assert observed["outcome"] == "repeated-post"
receipt["chat_shape_refs"] = [{"kind": "canvas-image", "name": "region-transport-source.png"}]
wire = json.dumps(receipt, ensure_ascii=False, indent=2)
wire = re.sub(r"http://127\.0\.0\.1:\d+", "http://127.0.0.1:<fixture-port>", wire)
wire = re.sub(r"ws_crop_[a-f0-9]+\.png", "legacy-crop-fixture.png", wire)
wire = re.sub(r"mask-\d+\.png", "legacy-mask-fixture.png", wire)
assert not re.search(r"(?i)token|\bauthorization\b|\bapi[_-]?key\b|<html", wire)
(output / "receipt.json").write_text(wire + "\n")

initial_run, unresolved_run, repeated_run = receipt["browser_run_requests"]
(primary_model, primary_payload), = receipt["supplier_posts"]
fallback_payload, = receipt["backup_posts"]
repeated_post, = observed["observed_provider_posts"]
crop_by_url = {item["url"]: item["sha256"] for item in receipt["uploads"]}


def normalized_provider(payload):
    return {**payload, "images": [crop_by_url[url] for url in payload["images"]]}


def normalized_browser(request):
    return {**request, "inputs": {**request["inputs"], "mask": bool(request["inputs"].get("mask"))}}


normalized_repeat = normalized_provider(repeated_post["payload"])
comparison = {
    "pinned_head": receipt["pins"][0],
    "comparison_method": {
        "provider": "Replace ephemeral crop URLs with SHA-256 of uploaded bytes, then compare all payload fields",
        "browser": "Compare all inputs and the handoff Boolean with randomized browser mask filename replaced by presence",
    },
    "continue_response_http": observed["continue_http"],
    "repeat_before_new_start": observed["provider_posts_before_fresh_start"],
    "repeat_after_new_start": len(observed["observed_provider_posts"]),
    "same_normalized_browser_request_as_initial": normalized_browser(initial_run) == normalized_browser(repeated_run),
    "same_normalized_payload_as_initial": normalized_provider(primary_payload) == normalized_repeat,
    "same_normalized_payload_as_unresolved_fallback": normalized_provider(fallback_payload) == normalized_repeat,
    "initial_model": primary_model,
    "unresolved_model": unresolved_run["inputs"]["model"],
    "repeated_model": repeated_post["model"],
    "normalized_repeated_supplier_payload": normalized_repeat,
    "delivery_committed": False,
    "external_provider_requests": receipt["external_provider_requests"],
    "actual_spend_usd": receipt["supplier_cost_usd"],
}
assert all(comparison[key] for key in ("same_normalized_browser_request_as_initial", "same_normalized_payload_as_initial",
                                       "same_normalized_payload_as_unresolved_fallback"))
(output / "normalized-comparison.json").write_text(json.dumps(comparison, indent=2) + "\n")

junit = ET.parse(run / "browser.xml")
for suite in junit.iter("testsuite"):
    assert suite.attrib["tests"] == "1" and suite.attrib["failures"] == suite.attrib["errors"] == suite.attrib["skipped"] == "0"
    suite.attrib.pop("hostname", None)
    suite.attrib.pop("timestamp", None)
junit.write(output / "browser.xml", encoding="utf-8", xml_declaration=True)
for name in ("run-exact.sh", "run-proof.sh", "fixture/loopback.c", "fixture/run.sh", "fixture/playwright-replay.py",
             "fixture/prepare_proof.py", "fixture/prepare_publish.py", "fixture/test_native_mask_fallback.py"):
    target = output / name
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(root / name, target)
