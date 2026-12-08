"""Native frozen input and separately named Flare, no official Start mode."""
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin,urlsplit

from PIL import Image,ImageDraw
from playwright.async_api import async_playwright
import pytest

import loopback_fixture as shared
from loopback_fixture import local_app,mock_ws,scripted_llm,ws_forward  # noqa:F401
from ComfyArt.api import gen_ledger
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.plan_quote import credits_label
from test_a_class_fullapp_e2e_911 import _attached,_cancel_asks
from contract import MODEL,TIER,PRICE_BODY,NAMING,PROMPT_SHA,MAXIMUM,FlareRelease,prior_cancel,price_only

CASE=json.loads((Path(__file__).resolve().parents[1]/"candidate.json").read_bytes())
BRIEF=CASE["brief"]["text"]
PROMPT=BRIEF.split("从描述直接出一张。",maxsplit=1)[0]
assert sha256(PROMPT.encode()).hexdigest()==PROMPT_SHA
PINS={key:CASE["currentComfyArt"][field] for key,field in (("head","commit"),("tree","tree"),("dist","dist"))}
SKILL=CASE["skill"]
OUT=Path(os.environ["FLARE_OUT"])
MODE=os.environ["FLARE_MODE"]
assert MODE in {"guarded-dry","official","simulate-start","live-start"}
OFFICIAL=MODE=="official"
START=MODE in {"simulate-start","live-start"}
LIVE=MODE=="live-start"
REPLAY_PAID=bool(os.environ.get("FLARE_REPLAY_PAID"))
assert not REPLAY_PAID or START and not LIVE and os.environ.get("GATE")=="1"


class SeparateNamedTurn:
    def __init__(self):
        self.phase=0
        self.issued=[]
        self.placed=None

    def call(self,name,args):
        self.issued.append(name)
        row=shared._calls((name,args))
        row["choices"][0]["message"]["tool_calls"][0]["id"]=f"flare-t{len(self.issued)}"
        return row

    def respond(self,messages):
        self.phase+=1
        user=[m for m in messages if m.get("role")=="user"]
        assert not _attached(messages) and BRIEF in shared._messages_text(user)
        latest=shared._messages_text(user[-1:])
        if NAMING not in latest:
            if "skill" not in self.issued:
                return self.call("skill",{"action":"read","name":SKILL})
            if "ask_user" not in self.issued:
                info=shared._last_tool_json(messages,"instructions")
                assert info and info["id"]==SKILL
                return self.call("ask_user",{"questions":[{"id":"naive_model","prompt":"这张线稿使用哪个文生图模型？",
                    "options":[{"id":"flare","label":"GPT Image 2.6 Flare，1K"},{"id":"auto","label":"自动选择"}],
                    "allow_other":True,"preselect":False}]})
            return shared._reply("已记录这张线稿要求。")
        if "generate_image" not in self.issued:
            return self.call("generate_image",{"skill":SKILL,"model":MODEL,"prompt":PROMPT,"ratio":"1:1",
                                              "resolution":"1k","count":1,"refs":[]})
        if START and "wait_generation" not in self.issued:
            ids=shared._all_ids(messages)
            assert len(ids)==1
            return self.call("wait_generation",{"ids":ids})
        if START:
            self.placed=shared._last_tool_json(messages,"results")
            if self.placed and self.placed["results"][0].get("placed"):
                return shared._reply("这一张已放到画布。")
        return shared._reply("查看了这一张的报价。")


def synthetic_png(task,ratio,index):
    assert START and not LIVE and task=="task1" and ratio=="1:1" and index==0
    if REPLAY_PAID:
        return replay_source()[0]
    image=Image.new("RGB",(1024,1024),(239,244,250))
    draw=ImageDraw.Draw(image)
    draw.rectangle((123,139,894,911),outline=(12,35,72),width=11)
    draw.text((170,190),"Synthetic transport control",fill=(12,35,72))
    buffer=BytesIO()
    image.save(buffer,format="PNG")
    return buffer.getvalue()


def replay_source():
    path=Path(os.environ["FLARE_REPLAY_PAID"])
    manifest=path.read_bytes()
    row=json.loads(manifest)
    assert row["pins"]==PINS and row["task"]=="888a300eb10f4afdb7058efa3213c619"
    assert row["model"]==MODEL and row["submitted_tier"]==TIER and row["native_canvas_bytes_match"]
    assert row["brief_sha256"]==sha256(BRIEF.encode()).hexdigest() and row["original"]["pixels"]==[1024,1024]
    assert row["original"]["filename"]=="supplier-original.png"
    original=path.with_name("supplier-original.png").read_bytes()
    expected="7afb9e7d6ebb198c53b552a3db1a0fd77570bb035bd323e0c8b8aee1def0cbf1"
    assert row["original"]["sha256"]==sha256(original).hexdigest()==expected
    return original,sha256(manifest).hexdigest()


@pytest.fixture(autouse=True)
def script_fixture(monkeypatch):
    monkeypatch.setattr(shared,"Script",SeparateNamedTurn,raising=False)
    monkeypatch.setattr(shared,"STILL",MODEL)
    if START:
        monkeypatch.setattr(shared,"SIZES",{"1:1":(1024,1024)})
        monkeypatch.setattr(shared,"mount_image",synthetic_png,raising=False)


async def send(page,text):
    field=page.locator(".ca-composer__input")
    await field.fill(text)
    assert await field.input_value()==text
    async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith("/send")) as request:
        await field.press("Enter")
    answer=await request.value
    body=answer.request.post_data_json
    assert answer.status==200 and body["text"]==text and not body.get("refs")
    return body,urlsplit(answer.url).path.split("/")[-2]


async def test_named_flare_quote(local_app,mock_ws,scripted_llm,ws_forward,monkeypatch):
    actual=subprocess.check_output(["git","rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines()
    assert actual==[PINS[k] for k in ("head","tree","dist")] and (OFFICIAL or LIVE) != (os.environ.get("GATE")=="1")
    script,attempts,blocked=scripted_llm
    release=None
    supplier_requests,rejected,wallet_local=[],[],[]
    if START:
        prior=prior_cancel(Path(os.environ["FLARE_CANCEL_RECEIPT"]),PINS,BRIEF)
        mock_ws["price"][MODEL]=float(prior["amount_usd"])
        release=FlareRelease(monkeypatch,OUT,PINS,prior,mock_ws,Path(os.environ["FLARE_START_MARKER"]),live=LIVE,
                             proxy=os.environ.get("HTTPS_PROXY"))
        release.opening=await release.balance()
        if LIVE:
            assert release.opening==Decimal(os.environ["FLARE_EXPECTED_OPENING_USD"]),"Exclusive opening balance differs"
    else:
        mock_ws["price"][MODEL]=0.05
        fence,supplier_requests,rejected,wallet_local=price_only(monkeypatch,OUT,PINS,OFFICIAL)

    terminal,computed=[],[]
    broadcast=shared.bot_turns.broadcast
    method=LocalLlmProvider._quote_steps

    def observe(event,payload):
        if event=="turn_done":
            terminal.append(payload.copy())
        return broadcast(event,payload)

    async def quote(provider,steps,*args,**kwargs):
        result=await method(provider,steps,*args,**kwargs)
        computed.append((steps,result))
        return result

    monkeypatch.setattr(shared.bot_turns,"broadcast",observe)
    monkeypatch.setattr(LocalLlmProvider,"_quote_steps",quote)
    shared.write_settings(**{"bot-provider":"local-llm","enable-bot":True,"enable-mcp":True,"llm_mode":"official",
                             "llm_provider":"deepseek","bot-max-steps":12,"agent-wall-time-min":3,"agent-budget-loop":True,
                             "agent-credits-usd":2.0,"memory-enabled":False,"proactive-memory":False,
                             "proactive-skills":False,"proactive-review":False})
    evidence={"verified":False,"mode":MODE,"pins":PINS,"brief_sha256":sha256(BRIEF.encode()).hexdigest(),
              "safe_setting_credits":0,"external_llm_requests":0,"source_count":0,"upstream_wallet_requests":None if LIVE else 0,
              "stock_auto_fix_qualified":False,"creative_output_reviewed":False}
    can_answer={"ask_id":None,"intake_ask_id":None}
    browser_jobs,browser_rejected=[],[]
    chat=None

    async with async_playwright() as playwright:
        browser=await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context=await browser.new_context(viewport={"width":1440,"height":900},locale="zh-CN",service_workers="block")
        host=urlsplit(local_app).netloc

        async def authorized(route):
            request=route.request
            address=urlsplit(request.url)
            if address.netloc!=host:
                return await route.abort()
            if request.method=="POST" and address.path.endswith("/answer"):
                intake=can_answer["intake_ask_id"]
                if intake and address.path.endswith(f"/{intake}/answer"):
                    if request.post_data_json.get("answers") == {"naive_model":{"selected":[]}}:
                        can_answer["intake_ask_id"]=None
                        return await route.fallback()
                    browser_rejected.append("unexpected first intake answer")
                    return await route.abort()
                selection="start" if START else "cancel"
                if (not can_answer["ask_id"] or not address.path.endswith(f"/{can_answer['ask_id']}/answer")
                        or request.post_data_json.get("selected")!=[selection]):
                    browser_rejected.append(address.path)
                    return await route.abort()
            if request.method=="POST" and address.path.endswith("/wavespeed/run") and START:
                inputs=request.post_data_json.get("inputs") or {}
                valid=(release.release and can_answer["ask_id"]==release.confirmation and not browser_jobs
                       and inputs.get("feature")=="text_to_image" and inputs.get("confirmed") is True
                       and inputs.get("model")==MODEL and [inputs.get("width"),inputs.get("height")]==[1024,1024]
                       and sha256(str(inputs.get("prompt") or "").encode()).hexdigest()==PROMPT_SHA
                       and not any(inputs.get(k) for k in ("image","images","base","refs","mask","controls")))
                if valid:
                    release.check_release(can_answer["ask_id"])
                    browser_jobs.append({"model":MODEL,"width":1024,"height":1024,"refs":0})
                    return await route.fallback()
            if request.method in {"POST","PUT","PATCH"} and ("/upload" in address.path or re.search(r"/wavespeed/(run|submit|generate)(?:/|$)",address.path)):
                browser_rejected.append(address.path)
                return await route.abort()
            return await route.fallback()

        await context.route(re.compile(r"^https?://"),authorized)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"),lambda ws:ws_forward.append(ws))
        page=await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(local_app)
            setting=await page.request.put(urljoin(local_app,"/comfyart/wavespeed/confirm"),data={"confirm_credits":0})
            assert setting.ok and (await setting.json())["confirm_credits"]==0
            await page.get_by_test_id("rail-skills").click()
            tile=page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            dialog=page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]')
            await dialog.locator('input[data-key="note"][data-type="text"]').fill(BRIEF)
            await dialog.screenshot(path=str(OUT/"01-native-locked-dialog.png"))
            await dialog.get_by_test_id("skill-run-go").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=12000)
            await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=12000)
            await shared._bind_open_project(page)
            monkeypatch.setattr(shared.mcp_commands,"_open_pages",lambda:dict(shared.mcp_commands._pages))
            draft=await page.locator(".ca-composer__input").input_value()
            assert draft=="补充描述: "+BRIEF
            first,chat=await send(page,BRIEF)
            assert first["skill"]=="稚拙手绘插画" and first["preset"]["id"]=="line"
            evidence["native_send"]=first
            question=await shared.wait_dock(page)
            await question.get_by_text("这张线稿使用哪个文生图模型？",exact=True).wait_for(timeout=10000)
            assert script.issued==["skill","ask_user"]
            assert not computed and not supplier_requests and not mock_ws["submits"]
            assert not await shared.canvas_images(page)
            await page.screenshot(path=str(OUT/"02-native-unchanged-brief.png"))
            [intake]=[b for b in shared.block_list(chat) if b.get("type")=="ask" and b.get("status")=="pending"]
            can_answer["intake_ask_id"]=intake["ask_id"]
            async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith(f"/{intake['ask_id']}/answer")) as halted:
                await question.locator(".ca-q__skip").click()
            stop=await halted.value
            assert stop.ok and await shared._wait(lambda:len(terminal)==1,timeout=25)
            assert not computed and not supplier_requests and not mock_ws["submits"]
            evidence["intake_skipped_before_pricing_http"]=stop.status
            named,again=await send(page,NAMING)
            assert again==chat and not named.get("refs")
            evidence["named_send"]=named
            card=await shared.wait_card(page,chat)
            [native]=shared.pending_quote(chat)
            [(steps,wanted)]=computed
            [prepared]=steps
            assert wanted.ask and wanted.units==1 and wanted.price_state=="quote"
            args=prepared["arguments"]
            assert [args[k] for k in ("model","width","height","ratio","count","refs")]==[MODEL,1024,1024,"1:1",1,[]]
            assert sha256(args["prompt"].encode()).hexdigest()==PROMPT_SHA
            title=await card.inner_text()
            assert "GPT Image 2.6 Flare" in title and "Auto" not in title,title
            evidence["native_quote"]=native
            evidence["named_model_price"]=str(wanted.total)
            await card.screenshot(path=str(OUT/"03-flare-quote-card.png"))
            await page.screenshot(path=str(OUT/"04-flare-quote-and-canvas.png"))
            if START:
                assert release.price_count==1 and Decimal(str(wanted.total))==release.amount<=MAXIMUM
                await release.await_release(native)
                can_answer["ask_id"]=native["ask_id"]
                start=await shared.confirm(page,card,native["ask_id"])
                assert start["status"]==202
                assert await shared._wait(lambda:len(terminal)==2,timeout=175 if LIVE else 60)
                assert terminal[-1]["status"]=="done" and len(browser_jobs)==1 and release.task and release.original
                assert LIVE or release.task=="task1"
                [shape]=await shared.canvas_images(page)
                [placed]=script.placed["results"]
                assert placed["placed"] and placed["shapes"]==[shape["id"]]
                result=await page.request.get(urljoin(local_app,shape["src"]))
                assert result.ok and await result.body()==(OUT/release.original["filename"]).read_bytes()
                if REPLAY_PAID:
                    original,replay_digest=replay_source()
                    assert await result.body()==original
                    evidence["paid_source_receipt_sha256"]=replay_digest
                    evidence["replayed_actual_original"]=True
                bill=release.amount if LIVE else Decimal(0)
                closing=await release.balance()
                for _ in range(10):
                    if release.opening-closing >= bill:
                        break
                    await page.wait_for_timeout(2000)
                    closing=await release.balance()
                assert release.opening-closing==bill and release.price_count==2 and len(mock_ws["submits"])==1
                [generated]=mock_ws["submits"]
                assert generated== (MODEL,{"prompt":PROMPT,**TIER})
                usage=gen_ledger.run(release.task)
                assert usage["status"]=="completed" and usage["outputs"]==1
                evidence.update(simulated=not LIVE,paid=LIVE,supplier_task=release.task,supplier_submits=1,original=release.original,
                                original_canvas_bytes_equal=True,native_start_http=start["status"],wallet_delta_usd=str(release.opening-closing),
                                application_usage=usage)
                await page.screenshot(path=str(OUT/"05-flare-one-output.png"))
                from board_price_only import reserve
                reserve(OUT/"wallet-closed.json",{"task":release.task,"paid":LIVE,"wallet_delta_usd":str(release.opening-closing),"usage":usage})
            else:
                [price]=fence.prices
                assert native["total"]==credits_label(float(price["amount_usd"]),"zh")
                assert Decimal(str(wanted.total))==Decimal(price["amount_usd"])
                assert not await shared.canvas_images(page) and supplier_requests==[PRICE_BODY]
                can_answer["ask_id"]=native["ask_id"]
                async with page.expect_response(lambda r:r.request.method=="POST" and r.url.endswith(f"/{native['ask_id']}/answer")) as wait:
                    await card.get_by_test_id("chat-inline-confirm-cancel").click()
                cancelled=await wait.value
                assert cancelled.status==202 and cancelled.request.post_data_json["selected"]==["cancel"]
                assert await shared._wait(lambda:len(terminal)==2,timeout=25)
                assert terminal[-1]["run"]["stop"]["code"]=="user_stop:quote_declined"
                assert not await shared.canvas_images(page) and not mock_ws["submits"] and not gen_ledger.pending()
                await page.get_by_text("已取消",exact=True).last.wait_for(timeout=8000)
                await page.screenshot(path=str(OUT/"05-flare-cancel-clear-canvas.png"))
                evidence.update(native_cancel_http=cancelled.status,cancel_stop=terminal[-1]["run"]["stop"]["code"],
                                supplier_price_receipts=fence.prices,supplier_submits=0,official_price=OFFICIAL)
            assert not any((rejected,browser_rejected,blocked,mock_ws["uploads"],mock_ws["denied"]))
            evidence.update(verified=True,supplier_uploads=0,price_request=PRICE_BODY,creative_brief_unchanged=True)
        finally:
            evidence.update(browser_write_rejected=browser_rejected,browser_jobs=browser_jobs,account_display_reads_local=wallet_local,
                            terminal=terminal,script_trace=script.issued,local_llm_calls=attempts,supplier_attempts=supplier_requests,
                            blocked_external_python=blocked,supplier_rejected=rejected,model_naming_message=NAMING)
            if release:
                evidence.update(supplier_events=release.audit,supplier_task=release.task,supplier_original=release.original)
            (OUT/"evidence.json").write_text(json.dumps(shared.compact(evidence),ensure_ascii=False,indent=2,default=str)+"\n")
            if not evidence["verified"]:
                await page.screenshot(path=str(OUT/"diagnostic.png"),timeout=5000)
            if chat:
                _cancel_asks(chat)
            await browser.close()
