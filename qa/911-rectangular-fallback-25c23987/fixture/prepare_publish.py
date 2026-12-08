"""Package synthetic browser evidence without session-specific identifiers or logs."""

import json
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ET


root = Path(__file__).resolve().parent.parent
run, output = (Path(arg).resolve() for arg in sys.argv[1:])
output.mkdir(exist_ok=False)
source_cases = ("start", "reprice", "replace-source")
images = {
    "start/02-backup-quote.jpg": "01-flare-approval.jpg",
    "start/03-terminal.jpg": "02-native-pasteback.jpg",
    "reprice/03-terminal.jpg": "03-reprice-refusal.jpg",
    "replace-source/03-terminal.jpg": "04-changed-source-refusal.jpg",
}
for relative, name in images.items():
    shutil.copyfile(run / relative, output / name)
for case in source_cases:
    receipt = json.loads((run / case / "receipt.json").read_text())
    assert receipt["supplier_cost_usd"] == "0" and receipt["external_provider_requests"] == 0
    assert len(receipt["chat_shape_refs"]) == 1
    assert receipt["chat_shape_refs"][0]["id"].startswith("shape:")
    receipt["chat_shape_refs"] = [{"kind": "canvas-image", "name": "region-transport-source.png"}]
    blob = json.dumps(receipt, ensure_ascii=False, indent=2)
    blob = re.sub(r"http://127\.0\.0\.1:\d+", "http://127.0.0.1:<fixture-port>", blob)
    blob = re.sub(r"ws_crop_[0-9a-f]+\.png", "legacy-crop-fixture.png", blob)
    blob = re.sub(r"mask-\d+\.png", "legacy-mask-fixture.png", blob)
    (output / f"{case}-receipt.json").write_text(blob + "\n")
for name in ("source-fixture.png", "local-pasteback.png"):
    if (run / "start" / name).is_file():
        shutil.copyfile(run / "start" / name, output / name)
proof = ET.parse(run / "browser.xml")
for suite in proof.iter("testsuite"):
    assert suite.attrib["tests"] == "3" and suite.attrib["failures"] == suite.attrib["errors"] == suite.attrib["skipped"] == "0"
    suite.attrib.pop("hostname", None)
    suite.attrib.pop("timestamp", None)
proof.write(output / "browser.xml", encoding="utf-8", xml_declaration=True)
for name in ("run-exact.sh", "run-proof.sh", "fixture/loopback.c", "fixture/run.sh", "fixture/playwright-replay.py",
             "fixture/prepare_proof.py", "fixture/prepare_publish.py", "fixture/test_native_mask_fallback.py"):
    target = output / name
    target.parent.mkdir(exist_ok=True)
    shutil.copyfile(root / name, target)
