"""Single released native edit after exact KIGU dry and official quote proofs."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path

from qwen_transport import MODEL, PIXELS, SIZE, SupplierFence, usd

SCOPE = "KIGU standalone logo refinement, one Qwen edit, exact 2048×2048, complete mark with outer margins"


class LiveSupplierFence(SupplierFence):
    allow_live = True

    def __init__(self, out, origin, model, ratios, source_sha, key, blocks, *, price_only, skill, pins):
        assert os.environ["KIGU_QWEN_LIVE_APPROVED"] == "yes" and key and not price_only
        super().__init__(out, origin, model, ratios, source_sha, key, blocks, price_only=False, skill=skill)
        self.cap = usd(os.environ["KIGU_QWEN_LIVE_MAX_USD"])
        self.attempt_dir = Path(os.environ["KIGU_QWEN_LIVE_ATTEMPT_DIR"])
        self.pins = list(pins)
        dry = json.loads(Path(os.environ["KIGU_QWEN_DRY_RECEIPT"]).read_bytes())
        official_raw = Path(os.environ["KIGU_QWEN_OFFICIAL_RECEIPT"]).read_bytes()
        self.official = official = json.loads(official_raw)
        self.official_sha256 = sha256(official_raw).hexdigest()
        for receipt in (dry, official):
            assert receipt["pins"] == self.pins and receipt["verified"] is True
            assert receipt["supplier_model"] == MODEL and receipt["expected_supplier_size"] == SIZE
            assert receipt["source"]["sha256"] == source_sha and receipt["wallet_delta_usd"] == 0
            assert receipt["quote"]["price_state"] == "quote"
            assert len(receipt["quote"]["lines"]) == 1 and receipt["quote"]["lines"][0]["source"] == "quote"
        assert dry["mode"] == "dry" and dry["start"]["selected"] == ["start"]
        assert dry["actual_output_pixels"] == list(PIXELS) and dry["output_size_matches_requested"] is True
        assert dry["supplier_uploads"] == 1 and dry["supplier_attempts"] == ["1:1"]
        assert official["mode"] == "quote" and official["disposition"] == "cancelled_native_quote"
        assert official["supplier_uploads"] == 0 and not official["supplier_tasks"] and not official["supplier_attempts"]
        assert official["effective_prompt_sha256"] == dry["effective_prompt_sha256"]
        assert 0 < usd(official["supplier_quote_usd"]) <= self.cap

    def stage(self, ask, steps, lines, source_shape):
        [step], [line] = steps, lines
        prompt = step["arguments"]["prompt"]
        assert sha256(prompt.encode()).hexdigest() == self.official["effective_prompt_sha256"]
        assert usd(line.amount) == usd(self.official["supplier_quote_usd"]), "Live price changed after official review"
        super().stage(ask, steps, lines, source_shape)

    def challenge(self):
        return {**super().challenge(), "pins": self.pins, "scope": SCOPE,
                "official_quote_receipt_sha256": self.official_sha256}

    async def release(self, balance):
        approval = self.out / "release.json"
        clock = asyncio.get_running_loop().time
        deadline = clock() + 240
        while not approval.is_file():
            remaining = deadline - clock()
            assert remaining > 0, "Live authorization was not received"
            await asyncio.sleep(min(0.2, remaining))
        assert json.loads(approval.read_bytes()) == self.challenge(), "Release did not match the exact reviewed quote"
        await super().release(balance)
