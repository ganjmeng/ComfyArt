"""Only allow official pricing after structured prompt quote and mock-submit proof."""
import json
from pathlib import Path
import sys
from xml.etree import ElementTree

from prompt_contract import MODEL, PROMPT, PROMPT_SHA, TIER


def passed(path, name):
    suite, = ElementTree.parse(path / "browser.xml").getroot().findall("testsuite")
    assert suite.attrib["tests"] == "1" and all(suite.attrib[key] == "0" for key in ("errors", "failures", "skipped"))
    assert suite.find("testcase").attrib["name"] == name


def verify(start, quote):
    pin = json.loads(Path(__file__).with_name("pins.json").read_text())
    passed(start, "test_structured_board_one_start")
    passed(quote, "test_structured_board_quote_cancel")
    start_receipt = json.loads((start / "one-image-receipt.json").read_text())
    start_wire = json.loads((start / "evidence.json").read_text())
    quote_receipt = json.loads((quote / "evidence.json").read_text())
    assert start_receipt["pins"] == quote_receipt["pins"] == pin
    assert start_receipt["mode"] == "loopback_only" and start_receipt["real_spend_usd"] == 0
    assert start_receipt["supplier_posts"] == start_receipt["price_requests"] == 1
    assert start_receipt["native_start_status"] == 202 and start_receipt["supplier_uploads"] == 0
    assert start_receipt["direction"] == {"ids": ["A", "B", "C", "D"], "selected": []}
    assert start_receipt["second_quote"] is False
    [[actual_model, actual_input]] = start_wire["provider"]["submits"]
    assert actual_model == MODEL and actual_input == {**TIER, "prompt": PROMPT}
    assert quote_receipt["verified"] is True and quote_receipt["supplier_mode"] == "dry"
    assert quote_receipt["expected_model"] == MODEL and quote_receipt["expected_price_input"] == TIER
    assert quote_receipt["price_attempts"] == 1 and quote_receipt["prompt_sha256"] == PROMPT_SHA
    assert quote_receipt["supplier_submits"] == quote_receipt["supplier_uploads"] == 0
    assert quote_receipt["cancel"]["selected"] == ["cancel"] and quote_receipt["cancel"]["http"] == 202
    assert not start_wire["exact_send"]["refs"] and start_wire["intake_answers"]["answers"] == quote_receipt["intake_answers"]


if __name__ == "__main__":
    verify(*(Path(arg) for arg in sys.argv[1:]))
