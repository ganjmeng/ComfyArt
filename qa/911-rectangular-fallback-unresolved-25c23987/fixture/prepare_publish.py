"""Copy the two synthetic browser traces while stripping ephemeral test identifiers."""

import json
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ET


root = Path(__file__).resolve().parent.parent
run, output = (Path(arg).resolve() for arg in sys.argv[1:])
output.mkdir(exist_ok=False)
for name in ("missing-task-id", "drop-connection"):
    receipt = json.loads((run / name / "receipt.json").read_text())
    assert receipt["supplier_cost_usd"] == "0" and receipt["external_provider_requests"] == 0
    assert receipt["pending_holder_verified"]
    assert len(receipt["chat_shape_refs"]) == 1 and receipt["chat_shape_refs"][0]["id"].startswith("shape:")
    receipt["chat_shape_refs"] = [{"kind": "canvas-image", "name": "region-transport-source.png"}]
    blob = json.dumps(receipt, ensure_ascii=False, indent=2)
    blob = re.sub(r"http://127\.0\.0\.1:\d+", "http://127.0.0.1:<fixture-port>", blob)
    blob = re.sub(r"ws_crop_[0-9a-f]+\.png", "legacy-crop-fixture.png", blob)
    blob = re.sub(r"mask-\d+\.png", "legacy-mask-fixture.png", blob)
    assert not re.search(r"(?i)token|\bauthorization\b|\bapi[_-]?key\b|<html", blob)
    (output / f"{name}.json").write_text(blob + "\n")
    shutil.copyfile(run / name / "03-terminal.jpg", output / f"{name}.jpg")
junit = ET.parse(run / "browser.xml")
for suite in junit.iter("testsuite"):
    assert suite.attrib["tests"] == "2" and suite.attrib["failures"] == suite.attrib["errors"] == suite.attrib["skipped"] == "0"
    suite.attrib.pop("hostname", None)
    suite.attrib.pop("timestamp", None)
junit.write(output / "browser.xml", encoding="utf-8", xml_declaration=True)
for name in ("run-exact.sh", "run-proof.sh", "fixture/loopback.c", "fixture/run.sh", "fixture/playwright-replay.py",
             "fixture/prepare_proof.py", "fixture/prepare_publish.py", "fixture/test_native_mask_fallback.py"):
    target = output / name
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(root / name, target)
