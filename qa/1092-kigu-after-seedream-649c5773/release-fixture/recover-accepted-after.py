"""Read the exact already accepted provider task and preserve its original response asset."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shlex
import sys
from urllib.parse import urlsplit

from PIL import Image
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


opener = build_opener(NoRedirect)


def credential():
    credential_path=Path("/workspace/.comfyart-private/providers.env")
    st=credential_path.stat()
    assert st.st_uid==os.getuid() and st.st_mode&0o077==0
    for line in credential_path.read_text().splitlines():
        name, sep, value=line.strip().removeprefix("export ").partition("=")
        if sep and name.strip()=="WAVESPEED_API_KEY":
            return shlex.split(value, comments=True)[0]
    raise ValueError("WaveSpeed credential absent")


def main():
    live=Path(sys.argv[1])
    entries=[json.loads(line) for line in (live/"supplier-ledger.jsonl").read_text().splitlines()]
    [accepted]=[row for row in entries if row["event"]=="generation_accepted"]
    task=accepted["task"]
    assert task=="fafceac9e98b4fc5bc3ce6c503a0b5c9" and re.fullmatch(r"[0-9a-f]{32}",task)
    history=live/"read-only-recovery.json"
    history_pending=live/".read-only-recovery.json"
    try:
        request=Request(f"https://api.wavespeed.ai/api/v3/predictions/{task}/result",
                        headers={"Authorization":f"Bearer {credential()}"})
        with opener.open(request, timeout=20) as status:
            assert status.status==200
            result=json.loads(status.read(1024*1024))["data"]
        assert result["id"]==task
        evidence={"task":task,"status":result["status"],"read_only":True,
                  "supplier_generation_submits":0,"supplier_uploads":0,"stage_two_quotes":0,
                  "native_initial_delivery":"failed_before_verified_placement"}
        if result["status"]=="completed":
            [asset]=result["outputs"]
            address=urlsplit(asset)
            assert address.hostname and address.scheme=="https" and not (address.username or address.password or address.fragment)
            assert address.port in {443, None}
            maximum=32*1024*1024
            with opener.open(Request(asset),timeout=26) as media:
                assert media.status==200
                data=media.read(maximum+1)
                assert len(data)<=maximum
            with Image.open(BytesIO(data)) as image:
                fmt=image.format
                pixels=list(image.size)
                assert fmt in {"PNG","JPEG","WEBP"}
                image.verify()
            ext={"PNG":"png","JPEG":"jpg","WEBP":"webp"}[fmt]
            name=f"supplier-recovered-original.{ext}"
            file=live/name
            if file.exists():
                assert file.read_bytes()==data
            else:
                with file.open("xb") as written:
                    written.write(data)
            evidence.update(supplier_original=name,format=fmt,pixels=pixels,sha256=sha256(data).hexdigest(),
                            bytes=len(data),physical_dimensions_match=pixels==[2048,2048])
        elif result["status"]=="failed":
            evidence.update(provider_returned_media=False)
        history_pending.write_text(json.dumps(evidence,indent=2)+"\n")
        history_pending.replace(history)
        print(json.dumps(evidence))
    except URLError:
        raise RuntimeError("Read-only WaveSpeed recovery request failed") from None


if __name__=="__main__":
    main()
