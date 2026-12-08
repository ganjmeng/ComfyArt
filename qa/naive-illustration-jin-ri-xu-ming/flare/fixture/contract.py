"""The independent, explicitly named Flare alternative for the same locked art."""
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.parse import urlsplit
from xml.etree.ElementTree import parse

from aiohttp import ClientSession
from ComfyArt.api import wavespeed
from board_price_only import reserve
from release import NaiveRelease, PROMPT_SHA
from released_one_image import ReleasedOneImage
import transport

MODEL = "openai/gpt-image-2.6-flare/text-to-image"
TIER = {"aspect_ratio":"1:1","resolution":"1k"}
PRICE_BODY = {"model_id":MODEL,"input":TIER}
NAMING = "本次明确使用 GPT Image 2.6 Flare（openai/gpt-image-2.6-flare/text-to-image），1K、1:1，只做一张文生图。仍按上一条原文。等我在报价卡确认后再开始生成。"
MAXIMUM = Decimal("0.045")


def price_only(monkeypatch, out, pins, official):
    local_base=wavespeed._base()
    local_http=ClientSession._request
    monkeypatch.setattr(transport,"MODEL",MODEL)
    monkeypatch.setattr(transport,"TIER",TIER)
    monkeypatch.setattr(transport,"PRICE_BODY",PRICE_BODY)
    fence,requests,rejected=transport.install(monkeypatch,out,pins,official)
    checked=ClientSession._request
    wallet_local=[]
    vendor=urlsplit(wavespeed._base()).netloc

    async def no_wallet(session,method,uri,*args,**kwargs):
        address=urlsplit(str(uri))
        if official and (address.scheme,address.netloc,method.upper(),address.path)==("https",vendor,"GET","/api/v3/balance"):
            assert not address.query and not address.username
            wallet_local.append("browser header to local dummy")
            kwargs["allow_redirects"]=False
            kwargs.pop("proxy",None)
            return await local_http(session,method,local_base+"/api/v3/balance",*args,**kwargs)
        return await checked(session,method,uri,*args,**kwargs)

    monkeypatch.setattr(ClientSession,"_request",no_wallet)
    return fence,requests,rejected,wallet_local


def prior_cancel(path,pins,brief):
    original=path.read_bytes()
    row=json.loads(original)
    [test]=parse(path.with_name("browser.xml")).getroot().findall("testsuite")
    assert test.get("tests")=="1" and all(test.get(k)=="0" for k in ("failures","errors","skipped"))
    assert row["mode"]=="official" and row["verified"] and row["pins"]==pins and row["native_send"]["text"]==brief
    assert row["named_send"]["text"]==NAMING and row["native_send"]["preset"]["id"]=="line"
    assert row["native_cancel_http"]==202 and row["price_request"]==PRICE_BODY
    assert row["supplier_uploads"]==row["supplier_submits"]==row["external_llm_requests"]==0
    assert row["upstream_wallet_requests"]==0 and not row["browser_write_rejected"]
    [price]=row["supplier_price_receipts"]
    assert price["http"]==200 and price["model"]==MODEL and price["parameters"]==TIER
    return {"sha256":sha256(original).hexdigest(),"amount_usd":price["amount_usd"],"native_total_label":row["native_quote"]["total"]}


class FlareRelease(NaiveRelease):
    def __init__(self,monkeypatch,out,pins,quote,mirror,marker,*,live,proxy=None):
        assert __debug__ and not marker.exists() and not marker.with_suffix(".accepted.json").exists()
        assert 0 < Decimal(quote["amount_usd"]) <= MAXIMUM
        scenario={"pins":pins,"scenario":"naive-coffee-cube-zh-v1-line-explicit-flare-1k","stage":1,
                  "role":"生成图像","model":MODEL,"tier":TIER,"prompt_sha256":PROMPT_SHA}
        ReleasedOneImage.__init__(self,monkeypatch,out,scenario,quote,mirror,live=live,marker=marker,
                                  maximum=MAXIMUM,proxy=proxy)

    def reserve(self):
        assert self.confirmation and self.release
        reserve(self.marker,{"event":"one_flare_submit_reserved" if self.live else "one_flare_transport_simulation",
                             "price_request":PRICE_BODY,"challenge":self.release,"source_count":0,"output_count":1})

    def reserve_accepted(self):
        assert self.task and self.confirmation and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",self.task)
        assert self.live or self.task=="task1"
        reserve(self.marker.with_suffix(".accepted.json"),{"event":"one_flare_task_accepted" if self.live else "one_flare_task_simulation",
                    "task":self.task,"model":MODEL,"exact_head":self.scenario["pins"]["head"],"ask_id":self.confirmation,
                    "amount_usd":str(self.amount),"prompt_sha256":PROMPT_SHA})
