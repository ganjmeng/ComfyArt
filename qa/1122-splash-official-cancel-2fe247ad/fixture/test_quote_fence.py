"""Zero-key tests exercise the supplier fence without opening sockets."""
from copy import deepcopy
import json

import aiohttp
import pytest

from splash_price_fence import BALANCE, MODELS, MODEL, PRICE, TARGET, SplashPriceFence

LOCAL = "http://127.0.0.1:8642"


class PriceResponse:
    status = 200
    def raise_for_status(self):
        return None
    async def json(self, **kwargs):
        return {"code": 200, "data": {"price": .03, "balance": 10}}


@pytest.fixture
def fence(tmp_path, monkeypatch):
    forwarded = []
    async def native(session, method, url, **kwargs):
        forwarded.append((method,url,kwargs))
        return PriceResponse()
    monkeypatch.setenv("WAVESPEED_BASE_URL",LOCAL)
    monkeypatch.setattr(aiohttp.ClientSession,"_request",native)
    guarded = SplashPriceFence(monkeypatch,tmp_path,tmp_path/"attempt.json",official=False,
                              case_sha="case",source_sha="approved source")
    return guarded,forwarded


@pytest.mark.parametrize("method,endpoint,body",[
    ("POST",PRICE,{"model_id":MODEL,"input":{"size":"1152*2048","images":["ref-1"]}}),
    ("POST",PRICE,{"model_id":MODEL,"input":{"size":"1080*1920","images":["ref-1","ref-2"]}}),
    ("POST",PRICE,{"model_id":"midjourney/edit","input":TARGET["input"]}),
    ("POST",PRICE,{"model_id":MODEL,"input":{"size":"1080*1920","images":["https://unapproved.test/source.png"]}}),
    ("POST",PRICE,{**TARGET,"image":"base64 image"}),
    ("POST","/api/v3/media/upload/binary",{}),
    ("POST","/api/v3/"+MODEL,{}),
    ("GET","/api/v3/predictions/foreign/result",None),
    ("GET",BALANCE,{"unrequested":"body"}),
    ("GET",MODELS + "?redirect=1",None),
])
async def test_quote_fence_blocks_unexpected_or_media_before_transport(fence,method,endpoint,body):
    guarded,forwarded=fence
    with pytest.raises(ValueError):
        await guarded.request(object(),method,LOCAL+endpoint,json=body)
    assert not forwarded and not guarded.attempts and not guarded.marker.exists()


async def test_one_exact_quote_has_a_durable_marker_and_blocks_repeat(fence):
    guarded,forwarded=fence
    payload=deepcopy(TARGET)
    await guarded.request(object(),"GET",LOCAL+MODELS)
    await guarded.request(object(),"POST",LOCAL+PRICE,json=payload)
    assert len(forwarded)==2 and all(options["allow_redirects"] is False for _,_,options in forwarded)
    record=json.loads(guarded.marker.read_bytes())
    assert record["payload"]==TARGET and record["source_sha256"]=="approved source"
    assert guarded.prices[0]["amount_usd"]=="0.03"
    with pytest.raises(ValueError):
        await guarded.request(object(),"POST",LOCAL+PRICE,json=payload)
    assert len(forwarded)==2 and guarded.attempts==["price"] and json.loads(guarded.marker.read_bytes())==record
