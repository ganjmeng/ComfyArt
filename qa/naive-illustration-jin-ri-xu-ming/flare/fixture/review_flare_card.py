"""Release one reviewed explicitly selected Flare card after the exclusive wallet gate."""
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from time import time

directory=Path(__file__).resolve().parent
out=directory/"live-start-01"
assert __debug__ and len(sys.argv)==2
raw=(out/"review-ready.json").read_bytes()
challenge=json.loads(raw)
assert sha256((out/"04-flare-quote-and-canvas.png").read_bytes()).hexdigest()==sys.argv[1]
official=(directory/"official-cancel-01"/"evidence.json").read_bytes()
official_receipt=json.loads(official)
assert challenge["official_quote_sha256"]==sha256(official).hexdigest()
assert challenge["pins"]["head"]=="9db927553255a86a232e4efd698da977db7cac9e"
assert challenge["mode"]=="live" and challenge["scenario"]=="naive-coffee-cube-zh-v1-line-explicit-flare-1k"
assert challenge["stage"]==1 and challenge["source_count"]==0 and challenge["output_count"]==1
assert challenge["model"]=="openai/gpt-image-2.6-flare/text-to-image"
assert challenge["tier"]=={"aspect_ratio":"1:1","resolution":"1k"}
assert 0<Decimal(challenge["supplier_usd"])==Decimal(official_receipt["supplier_price_receipts"][0]["amount_usd"])<=Decimal(".045")
assert challenge["prompt_sha256"]=="9eb4a7a319eb9926d12ee47c630ab516175deac64d989b6ca07b2c867557d2a9"
assert re.fullmatch(r"[a-f0-9]{32}",challenge["ask_id"]) and time()+20<challenge["expires_at"]
assert not (directory/"naive-single-flare-9db92755.json").exists()
assert not (directory/"naive-single-flare-9db92755.accepted.json").exists()
with os.fdopen(os.open(out/"release.json",os.O_WRONLY | os.O_CREAT | os.O_EXCL,0o600),"wb") as handle:
    handle.write(raw)
    handle.flush()
    os.fsync(handle.fileno())
print("Released reviewed Flare card",challenge["ask_id"],challenge["supplier_usd"])
