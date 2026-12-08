"""GET status and an already accepted job's exact asset. This script has no submit path."""
from decimal import Decimal
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from PIL import Image

root=Path(__file__).parent
assert os.environ.get("BANNER_RECOVERY_AUTHORIZED")=="yes"
assert os.environ.get("BANNER_WALLET_LANE_RELEASED")=="yes"
opening=Decimal(os.environ["BANNER_EXPECTED_OPENING_USD"])
assert opening.is_finite() and opening>=Decimal("0.04")
contract_raw=(root/"fixture"/"release-contract.json").read_bytes()
assert hashlib.sha256(contract_raw).hexdigest()=="3a51dfcd7739c372a7af759f8b3a5e0150f5c404bdecbbdeb6cccbd1efd1d1c9"
contract=json.loads(contract_raw)
prefix=root/f"banner-submit.{contract['scenario_sha256']}.live.json"
reservation=json.loads(prefix.read_bytes())
reprice=json.loads(prefix.with_name(prefix.name+".reprice").read_bytes())
assert reprice["event"]=="banner_post_start_reprice" and reprice["payload"]=={"model_id":contract["model"],"input":contract["expected_quote_input"]}
upload=json.loads(prefix.with_name(prefix.name+".uploaded").read_bytes())
attempt=json.loads(prefix.with_name(prefix.name+".attempt").read_bytes())
accepted=json.loads(prefix.with_name(prefix.name+".accepted").read_bytes())
assert accepted["event"]=="banner_generation_accepted" and accepted["mode"]=="live"
assert attempt["event"]=="banner_generation_attempt" and upload["event"]=="banner_upload_accepted"
for k in ("ask_id","source_sha256","model","prompt_sha256","scenario_sha256"):
    assert all(item[k]==accepted[k] for item in (reservation,reprice,upload,attempt))
assert accepted["model"]==contract["model"] and accepted["source_sha256"]==contract["source_sha256"]
task=accepted["task"]
assert re.fullmatch(r"[a-zA-Z0-9_-]{1,128}",task)
auth=Path(os.environ["XINGQIONG_AUTH_FILE"])
stat=auth.stat()
assert stat.st_uid==os.getuid() and stat.st_mode & 0o077==0
key=None
for line in auth.read_text().splitlines():
    name,separator,value=line.strip().removeprefix("export ").partition("=")
    if separator and name.strip()=="WAVESPEED_API_KEY":
        [key]=shlex.split(value,comments=True)
        break
assert key

class DenyRedirect(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None

client=build_opener(DenyRedirect())
origin="https://api.wavespeed.ai"
credentialed={"Authorization":"Bearer "+key,"Accept":"application/json"}
url=f"{origin}/api/v3/predictions/{task}/result"
with client.open(Request(url,method="GET",headers=credentialed),timeout=25) as response:
    assert response.status==200 and response.geturl()==url
    result=json.load(response)["data"]
assert result["id"]==task and result.get("model",accepted["model"])==accepted["model"]
receipt={"task":task,"status":result["status"],"model":accepted["model"],"source_sha256":accepted["source_sha256"],
         "recovered_by_read_only":True,"retried_generation":False}
if result["status"]=="completed":
    [asset]=result["outputs"]
    address=urlsplit(asset)
    assert address.scheme=="https" and address.hostname and address.port in {None,443}
    assert not(address.username or address.password or address.fragment)
    request=Request(asset,method="GET")
    assert not request.has_header("Authorization")
    with client.open(request,timeout=30) as response:
        assert response.status==200
        data=response.read(32*2**20+1)
    assert len(data)<=32*2**20
    with Image.open(BytesIO(data)) as image:
        assert image.format in {"JPEG","PNG"}
        pixels,kind=list(image.size),image.format
        image.verify()
    filename=f"same-task-supplier-original.{kind.lower()}"
    newest=root/"live-01"/"0-start"/filename
    if newest.exists():
        assert newest.read_bytes()==data
    else:
        with newest.open("xb") as output:
            output.write(data)
    receipt.update(file=filename,bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),pixels=pixels,
                   exact_pixels=(pixels==contract["target_pixels"]), png=(kind=="PNG"))
    # A queried price never substitutes for billing, only a settled observed wallet difference is recorded here.
    with client.open(Request(origin+"/api/v3/balance",method="GET",headers=credentialed),timeout=20) as response:
        assert response.status==200
        current=Decimal(str(json.load(response)["data"]["balance"]))
    receipt["wallet_delta_usd"]=str((opening-current).normalize())
print(json.dumps(receipt,ensure_ascii=False,indent=2))
