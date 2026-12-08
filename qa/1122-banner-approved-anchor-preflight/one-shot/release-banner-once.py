"""Atomically release the one previously approved live Banner quote."""
from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import time

root = Path(__file__).parent
out = root / "live-01" / "0-start"
contract_path = root / "fixture" / "release-contract.json"
assert sha256(contract_path.read_bytes()).hexdigest()=="3a51dfcd7739c372a7af759f8b3a5e0150f5c404bdecbbdeb6cccbd1efd1d1c9"
assert os.environ.get("BANNER_LIVE_QUOTE_RELEASED")=="yes"
contract=json.loads(contract_path.read_bytes())
current=json.loads((out/"opening-wallet-verified.json").read_bytes())
assert current=={"matches_reconciled_opening":True,"mode":"live","prior_quote_sha256":contract["verified_official_cancel_receipt_sha256"],"price_usd":contract["expected_quote_usd"]}
raw=(out/"review-ready.json").read_bytes()
challenge=json.loads(raw)
assert challenge["mode"]=="live" and challenge["pins"]==dict(zip(("head","tree","dist"),contract["pins"],strict=True))
assert challenge["scenario_sha256"]==contract["scenario_sha256"]
assert challenge["source_sha256"]==contract["source_sha256"] and challenge["source_provider_task"]==contract["source_provider_task"]
assert challenge["source_count"]==1 and challenge["source_shape_id"].startswith("shape:") and challenge["allowed_usd"]==contract["expected_quote_usd"]
assert challenge["model"]==contract["model"] and challenge["size"]=="2048*1152" and challenge["tier"]==contract["expected_quote_input"]
assert challenge["official_cancel_sha256"]==contract["verified_official_cancel_receipt_sha256"] and challenge["prompt_sha256"]==contract["prompt_sha256"]
assert challenge["ask_id"] and challenge["nonce"] and time()<challenge["expires_at"]
prefix=root/f"banner-submit.{contract['scenario_sha256']}.live.json"
assert prefix.with_name(prefix.name+".price").exists()
assert not any(p.exists() for p in (prefix,*(prefix.with_name(prefix.name+suffix) for suffix in (".reprice",".upload",".uploaded",".attempt",".accepted"))))
dest=out/"release.json"
with NamedTemporaryFile(dir=out,delete=False) as staging:
    temp=Path(staging.name)
    staging.write(raw)
    staging.flush()
    os.fsync(staging.fileno())
try:
    os.link(temp,dest)
    fd=os.open(out,os.O_RDONLY|os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
finally:
    temp.unlink()
print(sha256(dest.read_bytes()).hexdigest())
