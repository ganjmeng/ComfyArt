"""Gate the new quote on native direction-board placement past the lease TTL."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from xml.etree import ElementTree

from verify_candidate import load_pin


def verify_delay(pin, path):
    raw = path.read_bytes()
    observation = json.loads(raw)
    receipt_bytes = path.with_name("one-image-receipt.json").read_bytes()
    receipt = json.loads(receipt_bytes)
    assert receipt["pins"] == pin and receipt["mode"] == "loopback_only"
    assert receipt["scenario"] == "morning-isle-direction-board" and receipt["real_spend_usd"] == 0
    assert receipt["audit"] == observation["audit"] and receipt["supplier_original"] == observation["supplier_original"]
    assert receipt["supplier_original"]["sha256"] == receipt["canvas_sha256"]
    assert receipt["native_start_status"] == 202 and receipt["price_requests"] == 1
    assert receipt["supplier_posts"] == observation["supplier_posts"] == 1
    assert receipt["supplier_uploads"] == observation["supplier_uploads"] == 0
    assert receipt["direction"] == {"ids": ["A", "B", "C", "D"], "selected": []}
    assert receipt["second_quote"] is False and receipt["duplicate_reservation_blocked"] is True
    lease, waited = observation["lease_ttl_seconds"], observation["delay_seconds"]
    assert 0 < lease < waited
    audit = observation["audit"]
    [start] = [item for item in audit if item["event"] == "result_wait_started"]
    [done] = [item for item in audit if item["event"] == "result_wait_completed"]
    renewals = [item for item in audit if item["event"] == "lease_renewal"]
    assert start["seconds_requested"] == waited and done["seconds_waited"] >= waited
    assert renewals and all(item["held"] is True and item["ttl_seconds"] == lease for item in renewals)
    assert any(lease < item["seconds_since_result_wait"] < done["seconds_waited"] for item in renewals)
    suite, = ElementTree.parse(path.with_name("browser.xml")).getroot().findall("testsuite")
    assert suite.attrib["tests"] == "1" and all(suite.attrib[key] == "0" for key in ("errors", "failures", "skipped"))
    assert suite.find("testcase").attrib["name"] == "test_one_job_stops_at_unselected_direction"
    return {"observation_sha256": sha256(raw).hexdigest(), "placement_receipt_sha256": sha256(receipt_bytes).hexdigest(),
            "lease_ttl_seconds": lease, "wait_seconds_observed": done["seconds_waited"], "lease_renewals": len(renewals),
            "last_renewal_seconds": max(item["seconds_since_result_wait"] for item in renewals)}


if __name__ == "__main__":
    pin_file, delay_file = map(Path, sys.argv[1:])
    verify_delay(load_pin(pin_file), delay_file)
