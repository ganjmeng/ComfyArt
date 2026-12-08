"""One reference-bound native Banner release at the verified provider price."""
import asyncio
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from time import monotonic, time
from urllib.parse import urlsplit
from uuid import uuid4

import aiohttp
from ComfyArt.api import chat_store
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from quote_transport import PRICE
from released_one_image import ReleasedOneImage
from derivative_price_fence import write_once

CONTRACT_PATH = Path(__file__).with_name("release-contract.json")
CONTRACT = json.loads(CONTRACT_PATH.read_bytes())
SOURCE_SHA = CONTRACT["source_sha256"]
MODEL = CONTRACT["model"]
TARGET = {"model_id": MODEL, "input": CONTRACT["expected_quote_input"]}
SIZE = TARGET["input"]["size"]
EXPECTED_USD = Decimal(CONTRACT["expected_quote_usd"])
CONTRACT_SHA = "3a51dfcd7739c372a7af759f8b3a5e0150f5c404bdecbbdeb6cccbd1efd1d1c9"


def prior_quote(path, case_sha):
    raw = path.read_bytes()
    assert sha256(CONTRACT_PATH.read_bytes()).hexdigest() == CONTRACT_SHA
    assert sha256(raw).hexdigest() == CONTRACT["verified_official_cancel_receipt_sha256"]
    receipt = json.loads(raw)
    assert receipt["verified"] and receipt["mode"] == "official" and receipt["pins"] == CONTRACT["quote_candidate_pins"]
    assert CONTRACT["scenario_sha256"] == case_sha and receipt["scenario_sha256"] == CONTRACT["historical_quote_scenario_sha256"]
    assert receipt["source_sha256"] == SOURCE_SHA and receipt["source_provider_task"] == CONTRACT["source_provider_task"]
    assert receipt["brief_sha256"] == CONTRACT["brief_sha256"] and receipt["prompt_sha256"] == CONTRACT["prompt_sha256"]
    assert receipt["lovart_banner_sha256"] == CONTRACT["lovart_banner_sha256"]
    assert receipt["target_pixels"] == [2048,1152] and receipt["copy"] == CONTRACT["expected_editable_copy"]
    assert receipt["cold_quote_catalog_reads"] == 1 and receipt["catalog"]["exact_submit_size"] == SIZE
    assert receipt["official_wallet_observed"] is False and receipt["price_attempts"] == 1
    assert receipt["browser_generations"] == receipt["external_media_uploads"] == receipt["external_media_submits"] == receipt["later_quotes"] == 0
    assert receipt["stop"] == "user_stop:quote_declined" and Decimal(receipt["spend_usd"]) == 0
    quoted = receipt["provider_price"]
    assert quoted["model_id"] == MODEL and quoted["input"] == TARGET["input"] and quoted["http"] == 200
    assert Decimal(quoted["amount_usd"]) == EXPECTED_USD
    assert receipt["cancel"]["ask_id"] == receipt["native_quote"]["ask_id"] and receipt["cancel"]["selected"] == ["cancel"]
    return {"sha256": CONTRACT["verified_official_cancel_receipt_sha256"], "amount_usd": str(EXPECTED_USD),
            "native_total_label": receipt["native_quote"]["total"]}


class BannerLiveFence(ReleasedOneImage):
    def __init__(self, monkeypatch, out, scenario, prior, mirror, *, live, marker, proxy):
        super().__init__(monkeypatch,out,scenario,prior,mirror,live=live,marker=marker,maximum=EXPECTED_USD,proxy=proxy)
        self.upload_url = self.source_shape = self.poll_deadline = None
        self.preflight_marker = marker.with_name(marker.name + ".price")
        self.reprice_marker = marker.with_name(marker.name + ".reprice")
        self.upload_attempt = marker.with_name(marker.name + ".upload")
        self.upload_accepted = marker.with_name(marker.name + ".uploaded")
        self.submit_attempt = marker.with_name(marker.name + ".attempt")
        self.submit_accepted = marker.with_name(marker.name + ".accepted")
        assert not any(p.exists() for p in (
            self.preflight_marker,self.reprice_marker,self.upload_attempt,self.upload_accepted,self.submit_attempt,self.submit_accepted))
        self.catalog_gets = 0
        self.wait_started = self.delay_released = None
        if not live:
            renew = SqliteRunStore.renew_lease

            def track(store, run_id, owner, ttl, **kwargs):
                held = renew(store,run_id,owner,ttl,**kwargs)
                if self.wait_started is not None and self.delay_released is None:
                    self.record("lease_renewal",held=held,ttl_seconds=ttl,
                                waited_seconds=round(monotonic()-self.wait_started,3))
                return held

            monkeypatch.setattr(SqliteRunStore,"renew_lease",track)

    def identity(self):
        return {"model": MODEL, "size": SIZE, "source_sha256": SOURCE_SHA, "source_shape_id": self.source_shape,
                "source_provider_task": CONTRACT["source_provider_task"], "scenario_sha256": self.scenario["scenario"],
                "official_cancel_sha256": self.historical_quote["sha256"], "prompt_sha256": CONTRACT["prompt_sha256"],
                "ask_id": self.confirmation, "mode": "live" if self.live else "dry"}

    async def await_release(self, pending):
        [native] = [block for message in chat_store.list_messages(self.quote_chat) for block in message.get("blocks", [])
                    if block.get("kind")=="plan_quote" and block.get("status")=="pending"]
        assert pending["ask_id"]==native["ask_id"] and self.price_count==1 and self.source_shape
        assert self.opening>=self.amount and native["total"]==self.historical_quote["native_total_label"]
        challenge = {**self.identity(),"ask_id":native["ask_id"],"nonce":uuid4().hex,"pins":self.scenario["pins"],
                     "source_count":1,"tier":TARGET["input"],"allowed_usd":str(self.amount),
                     "expires_at":min(time()+210,native["expires_at"])}
        assert time()<challenge["expires_at"]
        write_once(self.out/"review-ready.json",challenge)
        if self.live:
            release=self.out/"release.json"
            while not release.is_file():
                assert time()<challenge["expires_at"], "Banner quote expired before release"
                await asyncio.sleep(.2)
            assert not release.is_symlink() and json.loads(release.read_bytes())==challenge
        self.release=challenge
        self.check_release(native["ask_id"])
        self.record("verified_release" if self.live else "simulated_release",**challenge)

    def reserve(self):
        assert self.confirmation
        write_once(self.marker,{"event":"banner_reservation",**self.identity()})

    async def request(self, session, method, url, *args, **kwargs):
        address=urlsplit(str(url))
        endpoint=f"{address.scheme}://{address.netloc}"
        verb,path=method.upper(),address.path
        if endpoint!=self.destination or verb!="POST":
            if endpoint==self.destination and verb=="GET" and path=="/api/v3/models":
                self.catalog_gets+=1
            if endpoint==self.destination and verb=="GET" and path==f"/api/v3/predictions/{self.task}/result":
                assert self.task and monotonic()<self.poll_deadline, "Banner poll window ended. Recover the accepted task read-only."
                if not self.live and self.delay_released is None:
                    delay=CONTRACT["long_wait_seconds"]
                    if self.wait_started is None:
                        self.wait_started=monotonic()
                        self.record("result_wait_started",seconds=delay,task=self.task)
                    await asyncio.sleep(max(0,self.wait_started+delay-monotonic()))
                    if self.delay_released is None:
                        self.delay_released=monotonic()
                        self.record("result_wait_completed",seconds=round(self.delay_released-self.wait_started,3),task=self.task)
            return await super().request(session,method,url,*args,**kwargs)
        assert not (address.query or address.fragment or address.username or address.password)
        if path==PRICE:
            assert kwargs.get("json")==TARGET
            write_once(self.preflight_marker,{"event":"banner_new_native_price",**self.identity(),"payload":TARGET})
            return await super().request(session,method,url,*args,**kwargs)
        assert self.confirmation and not self.task
        self.check_release(self.confirmation)
        kwargs.update(self.request_options())
        record=self.identity()
        if path=="/api/v3/media/upload/binary":
            assert self.price_count==1 and self.upload_url is None and not self.marker.exists()
            assert isinstance(kwargs.get("data"),aiohttp.FormData)
            [(field,headers,data)]=kwargs["data"]._fields
            assert field.get("name")=="file" and headers.get("Content-Type")=="image/png"
            assert isinstance(data,bytes) and sha256(data).hexdigest()==SOURCE_SHA
            write_once(self.reprice_marker,{"event":"banner_post_start_reprice","payload":TARGET,**record})
            quote=await self.upstream(session,"POST",self.destination+PRICE,json=TARGET,**self.request_options())
            async with quote:
                await self.record_price(quote)
            self.check_release(self.confirmation)
            write_once(self.upload_attempt,{"event":"banner_upload_attempt","source_bytes":len(data),**record})
            response=await self.upstream(session,method,url,*args,**kwargs)
            assert response.status==200
            self.upload_url=(await response.json())["data"]["download_url"]
            target=urlsplit(self.upload_url)
            assert not (target.username or target.password or target.fragment)
            if self.live:
                assert target.scheme=="https" and target.hostname and target.port in {None,443}
            else:
                assert f"{target.scheme}://{target.netloc}"==self.destination and target.path=="/cdn/up.png"
            write_once(self.upload_accepted,{"event":"banner_upload_accepted",**record})
            self.record("sole_source_upload_confirmed",**record)
            return response
        if path=="/api/v3/"+MODEL:
            assert self.price_count==2 and self.reprice_marker.exists() and self.upload_url and self.upload_accepted.exists()
            body=kwargs.get("json")
            if body is None:
                body=json.loads(kwargs["data"])
            assert set(body)=={"size","images","prompt","output_format"}
            assert body["size"]==SIZE and body["images"]==[self.upload_url] and body["output_format"]=="png"
            prompt=body["prompt"]
            assert sha256(prompt.encode()).hexdigest()==CONTRACT["prompt_sha256"]
            assert len(prompt.encode())<=3000 and not any(x in prompt for x in ("http://","https://","data:image"))
            self.reserve()
            self.check_release(self.confirmation)
            write_once(self.submit_attempt,{"event":"banner_generation_attempt",**record})
            self.record("generation_attempt",**record)
            response=await self.upstream(session,method,url,*args,**kwargs)
            assert response.status==200
            self.task=(await response.json())["data"]["id"]
            assert self.task and 1<=len(self.task)<=128 and all(c.isalnum() or c in "-_" for c in self.task)
            write_once(self.submit_accepted,{"event":"banner_generation_accepted","task":self.task,**record})
            if self.live:
                self.mirror["submits"].append((MODEL,{"source_sha256":SOURCE_SHA,"size":SIZE}))
            self.record("generation_accepted",task=self.task,**record)
            self.poll_deadline=monotonic()+185
            return response
        raise ValueError("unexpected supplier media POST")
