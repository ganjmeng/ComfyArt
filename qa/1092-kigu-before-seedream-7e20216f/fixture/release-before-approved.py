"""Bind one official Before confirmation to the approved After and verified rehearsal."""
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from time import sleep, time


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def main():
    repo, scenario_file, official, rehearsal_file, source, after, out = [
        Path(value).resolve(strict=True) for value in sys.argv[1:]
    ]
    assert out.name == "live-before-01"
    scenario = read(scenario_file)
    quote = read(official)
    rehearsal = read(rehearsal_file)
    scope = ("pins", "stage", "role", "model", "tier", "brief_sha256", "prompt_sha256",
             "intake_answers", "after_source_sha256", "stage_one_receipt_sha256")
    assert all(scenario[key] == quote[key] for key in scope)
    assert scenario["stage"] == 2 and scenario["role"] == "翻新前派生图"
    assert scenario["model"] == "bytedance/seedream-v4.5/edit"
    assert scenario["tier"] == {"size": "2048*2048", "images": ["ref-1"]}
    assert digest(source) == scenario["after_source_sha256"] == "b112ca2bd5587056cf6d1a1552e58f5fee4c3078c2f97a862f3f46ac7b1e9782"
    after_row = read(after)
    assert digest(after) == scenario["stage_one_receipt_sha256"]
    assert after_row["verified"] and after_row["delivered_pixels"] == [2048, 2048]
    assert after_row["canvas_sha256"] == digest(source) and after_row["stage_two_quotes"] == 0
    assert quote["verified"] and quote["official_price"] and quote["supplier_mode"] == "official"
    assert quote["scenario_sha256"] == digest(scenario_file) and quote["source_count"] == 1
    assert quote["wallet_delta_usd"] == "0" and quote["price_attempts"] == 1
    assert all(quote[key] == 0 for key in ("native_starts", "supplier_uploads", "supplier_submits", "stage_two_quotes"))
    price = Decimal(quote["quote_total_usd"])
    (price_receipt,) = quote["prices"]
    assert price.is_finite() and price > 0 and Decimal(price_receipt["amount_usd"]) == price
    assert price_receipt["model"] == scenario["model"] and price_receipt["parameters"] == scenario["tier"]
    assert quote["cancel"] == {"ask_id": quote["native_quote"]["ask_id"], "selected": ["cancel"], "http": 202}
    assert rehearsal["verified"] and rehearsal["mode"] == "simulate-release"
    assert rehearsal["scenario_sha256"] == digest(scenario_file) and rehearsal["official_quote_sha256"] == digest(official)
    assert rehearsal["source_original_sha256"] == digest(source) and rehearsal["physical_dimensions_match"]
    assert rehearsal["native_starts"] == rehearsal["supplier_submits"] == rehearsal["supplier_uploads"] == 1
    assert rehearsal["supplier_price_requests"] == 2 and rehearsal["actual_external_cost_usd"] == 0
    actual = subprocess.check_output(
        ["git", "-C", str(repo), "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True,
    ).splitlines()
    assert actual == [scenario["pins"][key] for key in ("head", "tree", "dist")]
    assert not subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain"])
    attempt = out.parent / f"paid-before-attempt.{digest(scenario_file)}"
    assert not attempt.exists()
    ready = out / "review-ready.json"
    deadline = time() + 100
    while not ready.is_file():
        if time() >= deadline:
            raise TimeoutError("No matching fresh native Before confirmation")
        sleep(0.2)
    assert not ready.is_symlink() and not attempt.exists()
    challenge = read(ready)
    assert challenge["mode"] == "live" and challenge["source_count"] == 1
    assert challenge["scenario"] == "kigu-before-seedream-edit"
    assert all(challenge[key] == scenario[key] for key in
               ("pins", "role", "stage", "model", "tier", "prompt_sha256",
                "after_source_sha256", "stage_one_receipt_sha256"))
    assert challenge["official_quote_sha256"] == digest(official) and Decimal(challenge["supplier_usd"]) == price
    assert all(re.fullmatch(r"[0-9a-f]{32}", challenge[key]) for key in ("nonce", "ask_id"))
    assert time() < challenge["expires_at"]
    temp = out / ".review-approved.tmp"
    with temp.open("xb") as output:
        output.write(ready.read_bytes())
        output.flush()
        os.fsync(output.fileno())
    os.link(temp, out / "release.json")
    temp.unlink()
    print(f"Released one native exact Before at USD {price}")


if __name__ == "__main__":
    main()
