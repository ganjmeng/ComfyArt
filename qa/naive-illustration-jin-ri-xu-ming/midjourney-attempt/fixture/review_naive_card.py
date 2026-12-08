"""Release the unique still-image card only after reviewing its rendered screenshot."""
import json
from hashlib import sha256
import os
from pathlib import Path
import re
import sys
from time import time

case = Path(__file__).resolve().parent
out = case/"live-start-01"
expected_head = "9db927553255a86a232e4efd698da977db7cac9e"
assert __debug__ and len(sys.argv) == 2
card = out/"04-native-quote-and-clear-canvas.png"
assert sha256(card.read_bytes()).hexdigest() == sys.argv[1], "Review the exact native quote screenshot first"
raw = (out/"review-ready.json").read_bytes()
challenge = json.loads(raw)
assert challenge["pins"]["head"] == expected_head
assert challenge["mode"] == "live" and challenge["scenario"] == "naive-coffee-cube-zh-v1-line"
assert challenge["stage"] == 1 and challenge["source_count"] == 0 and challenge["output_count"] == 1
assert challenge["model"] == "midjourney/text-to-image" and challenge["tier"] == {"aspect_ratio":"1:1"}
assert challenge["supplier_usd"] == "0.10" and challenge["prompt_sha256"] == "9eb4a7a319eb9926d12ee47c630ab516175deac64d989b6ca07b2c867557d2a9"
assert challenge["official_quote_sha256"] == "9c79a28d0133a10815842fd500a5e9b048c02d70424501f56121542bcc94c1f2"
assert re.fullmatch(r"[a-f0-9]{32}",challenge["ask_id"]) and time()+20 < challenge["expires_at"]
assert not (case/"naive-single-start-9db92755.json").exists()
assert not (case/"naive-single-start-9db92755.accepted.json").exists()
with os.fdopen(os.open(out/"release.json",os.O_WRONLY | os.O_CREAT | os.O_EXCL,0o600),"wb") as handle:
    handle.write(raw)
    handle.flush()
    os.fsync(handle.fileno())
print("Released one reviewed US$0.10 card",challenge["ask_id"])
