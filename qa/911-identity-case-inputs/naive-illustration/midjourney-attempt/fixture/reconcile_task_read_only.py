"""Reconcile the one accepted WaveSpeed task without any submit or price operation."""
from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

root=Path(__file__).resolve().parent
marker=root/"naive-single-start-9db92755.accepted.json"
accepted=json.loads(marker.read_bytes())
task=accepted["task"]
assert accepted["event"]=="supplier_task_accepted" and task=="590fb03297d74cbf9efe37ed80322981"
assert accepted["amount_usd"]=="0.10"
auth=Path(os.environ["NAIVE_AUTH_FILE"])
stat=auth.stat()
assert stat.st_uid==os.getuid() and stat.st_mode & 0o077==0
key=None
for raw in auth.read_text().splitlines():
    name,equals,value=raw.strip().removeprefix("export ").partition("=")
    if equals and name.strip()=="WAVESPEED_API_KEY":
        [key]=shlex.split(value,comments=True)
        break
assert key

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*_args,**_kwargs):
        raise ValueError("unexpected provider HTTP redirect")

opener=build_opener(NoRedirect())
base="https://api.wavespeed.ai"
read_status=f"/api/v3/predictions/{task}/result"
paths=(read_status,"/api/v3/balance")

def get(path):
    assert path in paths
    request=Request(base+path,headers={"Authorization":f"Bearer {key}","Accept":"application/json"},method="GET")
    try:
        with opener.open(request,timeout=25) as response:
            return response.status,json.load(response)
    except HTTPError as error:
        return error.code,json.loads(error.read().decode("utf-8"))

status_http,provider_status=get(read_status)
balance_http,provider_balance=get("/api/v3/balance")
data=provider_status.get("data") or {}
assert status_http==balance_http==200 and data.get("id")==task
now=Decimal(str(provider_balance["data"]["balance"]))
opening=Decimal(os.environ["NAIVE_EXPECTED_OPENING_USD"])
error=str(data.get("error") or "")
error=re.sub(r"(?i)(?:https?://[^\s<>]+|(?:(?:api[_-]?key|token|secret|authorization)\s*[:=]\s*)[^\s,;]+)", "[redacted]",error)[:500]
receipt={"task":task,"submitted_once":True,"reconciliation":"GET status and GET balance only","status_http":status_http,
         "balance_http":balance_http,"provider_status":data.get("status"),"provider_outputs":len(data.get("outputs") or []),
         "provider_error":error,"wallet_delta_usd":str(opening-now),"exclusive_wallet_window":True,
         "original_available":bool(data.get("outputs")),"price_quote_usd":"0.10",
         "status_response_sha256":sha256(json.dumps(provider_status,sort_keys=True).encode()).hexdigest()}
file=root/"live-start-01"/"same-task-reconciliation.json"
with os.fdopen(os.open(file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as output:
    json.dump(receipt,output,ensure_ascii=False,indent=2)
    output.write("\n")
    output.flush()
    os.fsync(output.fileno())
print(json.dumps(receipt,ensure_ascii=False,indent=2))
