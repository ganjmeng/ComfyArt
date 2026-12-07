"""A real price is allowed only after the same native crop passed dry."""
import json
from pathlib import Path
import sys
from xml.etree import ElementTree

pin_path, dry_path, plan_hash = sys.argv[1:]
receipt_path = Path(dry_path)
receipt = json.loads(receipt_path.read_text())
assert receipt["pins"] == json.loads(Path(pin_path).read_text())
suite, = ElementTree.parse(receipt_path.with_name("browser.xml")).getroot().findall("testsuite")
assert suite.get("tests") == "1" and all(suite.get(key) == "0" for key in ("errors", "failures", "skipped"))
assert receipt["supplier_mode"] == "dry" and receipt["verified"] and receipt["plan_sha256"] == plan_hash
assert receipt["unconfirmed_probe_count"] == receipt["price_attempts"] == 1 and receipt["preflight_http"] == 409
assert receipt["local_mask"]["region_ids"] == ["C"]
assert receipt["canvas_images"] == 1 and receipt["wallet_delta_usd"] == "0"
assert receipt["supplier_billed_tasks"] == receipt["supplier_media_uploads"] == receipt["confirmed_job_posts"] == 0
