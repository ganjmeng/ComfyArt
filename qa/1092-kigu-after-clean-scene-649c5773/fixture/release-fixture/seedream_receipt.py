"""Read a pinned and cancelled Seedream quote for guarded one-image replay."""

from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import sys

OFFICIAL_SHA256 = "8666a991ac2c7f253b8cfd01dcf5fcbad01a6e982b93ec16499efd09dac9180c"


def verify(path, scenario):
    raw = path.read_bytes()
    assert sha256(raw).hexdigest() == OFFICIAL_SHA256
    receipt = json.loads(raw)
    assert receipt["verified"] and receipt["supplier_mode"] == "official" and receipt["official_price"]
    assert receipt["mode"] == "cancel-official"
    assert all(receipt[key] == scenario[key] for key in
               ("pins", "stage", "role", "model", "tier", "brief_sha256", "prompt_sha256", "intake_answers"))
    assert receipt["expected_model"] == scenario["model"] == "bytedance/seedream-v4.5"
    assert receipt["expected_price_input"] == scenario["tier"] == {"size": "2048*2048"}
    assert all(receipt[key] == 0 for key in ("native_starts", "confirmed_job_posts", "supplier_uploads",
                                            "supplier_submits", "uploaded_refs", "source_count", "canvas_images", "stage_two_quotes"))
    assert not any(receipt[key] for key in ("supplier_blocked", "browser_jobs", "fallback_blocks"))
    assert receipt["price_attempts"] == 1 and Decimal(receipt["wallet_delta_usd"]) == 0
    quote, cancel = receipt["native_quote"], receipt["cancel"]
    assert quote["status"] == "pending" and quote["price_state"] == "quote" and len(quote["lines"]) == 1
    assert cancel == {"ask_id": quote["ask_id"], "http": 202, "selected": ["cancel"]}
    [price] = receipt["prices"]
    assert price["http"] == 200 and price["model"] == scenario["model"] and price["parameters"] == scenario["tier"]
    amount = Decimal(price["amount_usd"])
    assert amount.is_finite() and amount > 0 and amount == Decimal(receipt["quote_total_usd"])
    return {"sha256": OFFICIAL_SHA256, "amount_usd": str(amount), "native_total_label": quote["total"],
            "expires_at": quote["expires_at"]}


if __name__ == "__main__":
    scenario, receipt = map(Path, sys.argv[1:])
    print(verify(receipt, json.loads(scenario.read_bytes()))["amount_usd"])
