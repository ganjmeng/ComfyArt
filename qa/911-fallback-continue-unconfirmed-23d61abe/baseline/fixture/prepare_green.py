"""Archive a successful blocked-Continue browser run without runtime identifiers."""

import json
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ET


run, output = (Path(arg).resolve() for arg in sys.argv[1:])
output.mkdir(exist_ok=False)
case = run / "missing-task-id"
receipt = json.loads((case / "receipt.json").read_text())
continuation = receipt["continuation"]
assert receipt["supplier_cost_usd"] == "0" and receipt["external_provider_requests"] == 0
assert receipt["pending_holder_verified"] and len(receipt["chat_shape_refs"]) == 1
assert continuation["outcome"] == "blocked" and continuation["continue_http"] == 409
assert not (continuation["planner_operations"] or continuation["observed_provider_posts"] or continuation["visible_continue_count"])
assert not (continuation["provider_quotes_after_continue"] or continuation["fresh_quote_visible"])
receipt["chat_shape_refs"] = [{"kind": "canvas-image", "name": "region-transport-source.png"}]
wire = json.dumps(receipt, ensure_ascii=False, indent=2)
wire = re.sub(r"http://127\.0\.0\.1:\d+", "http://127.0.0.1:<fixture-port>", wire)
wire = re.sub(r"ws_crop_[a-f0-9]+\.png", "legacy-crop-fixture.png", wire)
wire = re.sub(r"mask-\d+\.png", "legacy-mask-fixture.png", wire)
assert not re.search(r"(?i)token|\bauthorization\b|\bapi[_-]?key\b|<html", wire)
(output / "receipt.json").write_text(wire + "\n")
shutil.copyfile(case / "05-after-continue.jpg", output / "pending-continue-blocked.jpg")
junit = ET.parse(run / "browser.xml")
for suite in junit.iter("testsuite"):
    assert suite.attrib["tests"] == "1" and suite.attrib["failures"] == suite.attrib["errors"] == suite.attrib["skipped"] == "0"
    suite.attrib.pop("hostname", None)
    suite.attrib.pop("timestamp", None)
junit.write(output / "browser.xml", encoding="utf-8", xml_declaration=True)
