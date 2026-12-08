"""Derive checked quote facts while preserving the original red Chromium report."""
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from xml.etree.ElementTree import parse


root = Path(__file__).resolve().parent
official = root / "official-01"
audit = root.parent / "comfyart-1092-kigu-final-browser-audit/native-cancel-audit"
spec_path = root / "fixture/scenario.json"
spec = json.loads(spec_path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


scenario_sha = digest(spec_path)
raw = official / "evidence.json"
source = json.loads(raw.read_bytes())
replay = json.loads((audit / "evidence.json").read_bytes())
assert digest(raw) == "893727df624f7edea791f76ea963a949abc820c2a15ca1c85cd2d7e26cdd5f97"
assert source["verified"] is False and replay["verified"] is True
assert source["pins"] == replay["pins"] == spec["pins"]
assert source["scenario_sha256"] == replay["scenario_sha256"] == scenario_sha
assert source["references"] == replay["references"] == spec["references"]
assert source["reference_batch_geometry"] == replay["reference_batch_geometry"]
assert source["request_sha256"] == replay["request_sha256"] == spec["brief_sha256"]
assert source["prompt_sha256"] == spec["prompt_sha256"]
assert not source["generated_final"] and source["official_price"] and source["action"] == replay["action"] == "cancel"
hashes = [ref["sha256"] for ref in spec["references"]]
assert [item["sha256"] for item in source["downloaded_originals"]] == hashes
assert source["inputs"] == source["downloaded_originals"]
assert not any(source[key] for key in ("browser_runs", "supplier_blocked", "fallback_blocks"))
assert not any(tool in source["mcp_tool_dispatch"] for tool in ("generate_image", "wait_generation"))
[terminal] = source["terminal"]
assert terminal["run"]["stop"]["code"] == "user_stop:quote_declined"
assert source["native_answer"]["selected"] == ["cancel"]
quote = source["native_quote"]
assert quote["status"] == "pending" and quote["price_state"] == "quote" and len(quote["lines"]) == 1
assert quote["lines"][0]["text"].startswith(spec["role"])
ledger_path = official / "supplier-ledger.jsonl"
ledger = [json.loads(line) for line in ledger_path.read_text().splitlines()]
assert all(line["http"] == 200 and line["kind"] in {"balance_get", "catalog_get", "price"} for line in ledger)
assert ledger[0]["kind"] == ledger[-1]["kind"] == "balance_get"
[wire_price] = [line for line in ledger if line["kind"] == "price"]
[native_price] = source["official_prices"]
assert wire_price == {"kind": "price", **native_price}
assert wire_price["model"] == spec["model"] and wire_price["parameters"] == spec["tier"]
assert Decimal(wire_price["amount_usd"]) == Decimal(source["quote_total_usd"]) == Decimal("0.04")
marker_path = root / f"final-price-attempt.{scenario_sha}.json"
assert json.loads(marker_path.read_bytes()) == {
    "event": "final_price_attempt", "scenario_sha256": scenario_sha,
    "request": {"model_id": spec["model"], "input": spec["tier"]},
}
official_junit = official / "browser.xml"
local_junit = audit / "browser.xml"
[failed] = parse(official_junit).getroot().findall("testsuite")
[passed] = parse(local_junit).getroot().findall("testsuite")
assert failed.get("tests") == failed.get("failures") == "1"
assert passed.get("tests") == "1" and passed.get("failures") == passed.get("errors") == passed.get("skipped") == "0"
[assertion] = failed.findall(".//failure")
assert "assert delta == 0 and not fence.blocked and not rejected and not browser_blocked" in assertion.text
assert "Decimal('0.00000') == 0 and not [] and not []" in assertion.text
external_counts = Counter((row["host"], row["method"], row["type"])
                          for row in replay["blocked_external_browser_resources"])
assert source["browser_blocked"] and set(source["browser_blocked"]) == {"non_loopback"}
assert all(host == "raw.githubusercontent.com" and method == "GET" and kind in {"image", "media"}
           for host, method, kind in external_counts)
assert sum(external_counts.values()) == len(source["browser_blocked"])
receipt = {
    "checked_facts_only": True, "chromium_official_junit": "failed_unexpected_blocked_asset_assertion",
    "supplier_mode": "official", "official_price": True, "price_attempts": 1,
    "amount_usd": wire_price["amount_usd"], "wallet_delta_usd": "0",
    "scenario_sha256": scenario_sha, "pins": spec["pins"], "references": spec["references"],
    "quote": quote, "native_total_label": quote["total"],
    "cancel": {"ask_id": quote["ask_id"], "selected": ["cancel"], "terminal_code": terminal["run"]["stop"]["code"]},
    "price": wire_price, "supplier_uploads": 0, "supplier_submits": 0,
    "blocked_browser_resource_control": [
        {"host": host, "method": method, "type": kind, "count": count}
        for (host, method, kind), count in sorted(external_counts.items())
    ],
    "source_sha256": {"original_evidence": digest(raw), "original_browser_junit": digest(official_junit),
                      "supplier_ledger": digest(ledger_path), "reservation": digest(marker_path),
                      "offline_browser_evidence": digest(audit / "evidence.json"), "offline_browser_junit": digest(local_junit)},
}
print(json.dumps(receipt, ensure_ascii=False, indent=2))
