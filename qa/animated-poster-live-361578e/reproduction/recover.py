"""Separate motion-only approval on the genuine saved #45 project, never a still resend."""
import asyncio
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from urllib.parse import urlencode, urljoin, urlsplit

from playwright.async_api import async_playwright
import pytest

from replay import (
    AUTH_MAX, MEDIA_RESERVE, MODE, OUT, PRIOR_MEDIA, SECONDS, LiveAudit, app_settings, asks,
    check_pins, digest, portable, repository_app, route_value, save, save_canvas, wavespeed, ws_forward,
)
from test_a_class_fullapp_e2e_911 import _bind_open_project
from ComfyArt.api import mcp_commands
from ComfyArt.bot import run_store

FIRST = Path(os.environ["POSTER_PAID_STILL_DIR"])
STATE = FIRST/"pytest/test_poster_live0"
EVIDENCE = json.loads((FIRST/"live-evidence.json").read_text())
LINEAGE = json.loads((FIRST/"verified-still-lineage.json").read_text())
TASK = EVIDENCE["provider_tasks"]["still"]
PROJECT = "81bc799b"
ORIGINAL_CHAT = "b13d9cb0d15e4c33929932e122323eaa"
RUN = "run-5487e95bda6c446d"
STILL_SHAPE = "shape:biiopcsy37bd7CBxIz6s4"
STILL_ASSET = "asset:tluQQC_MMs-e4Qh0SUGjl"
DELIVERY = "ws_4767d104f903_0.png"
STILL_SRC = "/api/view?filename=" + DELIVERY + "&subfolder=wavespeed&type=output"
MODEL = "bytedance/seedance-2.0/image-to-video"
EXPECTED_PRICE = 1.296
PROMPT = (
    "只把当前选中的「桐灯」海报做成一个 6 秒、3:4 的无声短循环。"
    "保留这张静帧，首尾帧都用这一张，不重做、不编辑静帧，也不要用其它参考。"
    "暖雾缓慢飘移为主，玻璃瓶身反光与「桐灯」「一室暖光」文字的轻微呼吸为辅，保持构图和文字锐利。"
    "固定镜头，不推镜、不变焦、不加品牌蓝或水印。"
    "请先给单条视频的报价，待我确认后只生成这条视频，完成后放在原静帧旁。"
)


def verify_saved():
    assert SECONDS==6
    assert set(EVIDENCE["provider_tasks"])=={"still"}
    assert not (FIRST/"motion-attempt.json").exists()
    assert EVIDENCE.get("source_uploads")==[]
    assert LINEAGE["exact_bytes"] and LINEAGE["exact_decoded_pixels"]
    original=FIRST/"still-original.png"
    placed=STATE/"output"/"wavespeed"/DELIVERY
    assert digest(original.read_bytes())==LINEAGE["provider_sha256"]
    assert digest(placed.read_bytes())==LINEAGE["delivered_sha256"]
    source=STATE/"user/__comfyart/data.db"
    with sqlite3.connect(f"file:{source}?mode=ro",uri=True) as db:
        [snapshot]=db.execute("select snapshot from comfyart_projects where id=?",(PROJECT,)).fetchone()
        assert STILL_SHAPE in snapshot and STILL_ASSET in snapshot and DELIVERY in snapshot
        status,state=db.execute("select status,state from agent_runs where id=?",(RUN,)).fetchone()
        assert status=="paused"
        paid=json.loads(state)["paid"]
        [still,motion]=[paid[k] for k in sorted(paid)]
        assert still["status"]=="done" and still["placed_output"]["shape_id"]==STILL_SHAPE
        assert motion["status"]=="failed" and motion["ids"]==[]
        ledger=db.execute("select status,amount_usd from agent_usage_events where kind='paid_call' and tool='animate_image'").fetchall()
        assert ledger==[("failed",0.0)]
    return source,placed


@pytest.fixture
async def saved_host(monkeypatch,fresh_user_dir):
    import folder_paths
    from server import PromptServer
    source,placed=verify_saved()
    target=fresh_user_dir/"user/__comfyart"
    target.mkdir(parents=True)
    with sqlite3.connect(f"file:{source}?mode=ro",uri=True) as src, sqlite3.connect(target/"data.db") as dst:
        src.backup(dst)
    (fresh_user_dir/"output/wavespeed").mkdir(parents=True)
    shutil.copyfile(placed,fresh_user_dir/"output/wavespeed"/DELIVERY)
    monkeypatch.setitem(folder_paths.STATE,"base",fresh_user_dir)
    run_store.set_run_store(None)
    async for url in repository_app.__wrapped__(None,monkeypatch):
        monkeypatch.setattr(PromptServer.instance,"port",urlsplit(url).port)
        yield url


async def restore_browser(p,url,ws_forward,monkeypatch):
    browser=await p.chromium.launch(executable_path="/usr/bin/chromium")
    context=await browser.new_context(viewport={"width":1440,"height":900},locale="zh-CN")
    await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"),lambda route:route.abort())
    await context.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
    page=await context.new_page()
    await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
    await page.goto(url+"?"+urlencode({"project":PROJECT,"mode":"agent"}))
    await page.wait_for_function("id => Boolean(window.__caEditor?.getShape(id))",arg=STILL_SHAPE,timeout=25000)
    await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=10000)
    await _bind_open_project(page)
    monkeypatch.setattr(mcp_commands,"_open_pages",lambda:dict(mcp_commands._pages))
    canvas=await page.evaluate("""id => {
      const s=window.__caEditor.getShape(id),a=window.__caEditor.getAsset(s.props.assetId);
      window.__caEditor.select(id);
      window.__caEditor.zoomToFit({animation:{duration:0}});
      return {shape:s.id,asset:a.id,src:a.props.src,pixels:[a.props.w,a.props.h]};
    }""",STILL_SHAPE)
    assert canvas["shape"]==STILL_SHAPE and canvas["asset"]==STILL_ASSET
    assert DELIVERY in canvas["src"] and canvas["pixels"]==[1536,2048]
    actual=await page.request.get(urljoin(url,canvas["src"]))
    assert actual.ok and digest(await actual.body())==LINEAGE["delivered_sha256"]
    await page.locator('.ca-composer__chips [data-testid="user-ref-chip"]').wait_for(timeout=10000)
    assert not await page.get_by_test_id("composer-skill-chip").count(), "The original package skill must not arm a new package."
    assert await page.evaluate("() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='video').length")==0
    return browser,page,canvas


async def test_recovery_preflight(saved_host,ws_forward,monkeypatch):
    assert MODE=="dry"
    app_settings()
    pin=check_pins()
    async with async_playwright() as p:
        browser,page,canvas=await restore_browser(p,saved_host,ws_forward,monkeypatch)
        try:
            await page.locator(".ca-composer__input").fill(PROMPT)
            await page.screenshot(path=str(OUT/"recovery-preflight.png"))
            save("recovery-preflight.json",{"pin":pin,"canvas":canvas,"lineage":LINEAGE,
                 "original_still_task":TASK,"motion_status":"original paid row failed, zero charged",
                 "quote":0,"send":0,"provider_calls":0})
        finally:
            await browser.close()


def validate_video_only(priced):
    [step]=priced["steps"]
    [row]=priced["rows"]
    assert step["tool"]=="animate_image" and row["role"]=="motion"
    assert row["source_step"] is None and row["units"]==1 and row["price_source"]=="quote"
    assert row["model"]==MODEL and row["usd"]==EXPECTED_PRICE
    args=step["arguments"]
    assert args.get("id")==STILL_SHAPE
    assert route_value(args,"ratio")=="3:4" and route_value(args,"duration")==6 and args.get("generate_audio") is False
    assert args.get("loop") is True or args.get("last_frame")==STILL_SHAPE
    assert args.get("last_frame",STILL_SHAPE)==STILL_SHAPE
    assert not any(args.get(key) for key in ("refs","reference_images","reference_videos","reference_audio"))
    return {"motion":row}


async def test_recovery_live(saved_host,ws_forward,monkeypatch):
    assert MODE=="live" and os.environ.get("POSTER_LIVE_AUTHORIZED")=="yes"
    assert PRIOR_MEDIA==.09 and abs(MEDIA_RESERVE-EXPECTED_PRICE)<1e-9 and AUTH_MAX==2.00
    assert os.environ.get("DEEPSEEK_API_KEY") and wavespeed.key_source()[0]
    app_settings()
    pin=check_pins()
    with (OUT/"recovery-session.json").open("x") as latch:
        json.dump({"pins":pin,"prior_still_task":TASK,"source_shape":STILL_SHAPE,"source_sha256":LINEAGE["delivered_sha256"]},latch)
    original={**EVIDENCE["originals"]["still"],"placed_sha256":LINEAGE["delivered_sha256"]}
    audit=LiveAudit(monkeypatch, existing_still={"task":TASK,"originals":original})
    data={"pins":pin,"mode":"separate video-only recovery","source_lineage":LINEAGE,"input":PROMPT}
    wallet,_=wavespeed.key_source()
    async with async_playwright() as p:
        browser,page,canvas=await restore_browser(p,saved_host,ws_forward,monkeypatch)
        data["recovered_canvas"]=canvas
        try:
            data["wallet_before"]=await wavespeed.fetch_balance(wallet)
            composer=page.locator(".ca-composer__input")
            await composer.fill(PROMPT)
            async with page.expect_response(lambda r:r.request.method=="POST" and urlsplit(r.url).path.endswith("/send")) as sent:
                await composer.press("Enter")
            started=await sent.value
            chat=urlsplit(started.url).path.split("/")[-2]
            assert started.status==200 and chat!=ORIGINAL_CHAT, "The recovery must enter a new standalone video turn."
            send=started.request.post_data_json
            assert send["text"]==PROMPT and not send.get("skill")
            assert [ref["id"] for ref in send["refs"]]==[STILL_SHAPE]
            data["send"]=send
            quote=page.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=100000)
            await quote.screenshot(path=str(OUT/"recovery-one-video-quote.png"))
            [pending]=[block for block in asks(chat) if block.get("kind")=="plan_quote" and block.get("status")=="pending"]
            data["visible_quote"]=pending
            assert not (OUT/"motion-attempt.json").exists() and len(audit.quotes)==1
            assert len(pending["lines"])==1 and pending["price_state"]=="quote"
            try:
                expected=validate_video_only(audit.quotes[0])
                assert EXPECTED_PRICE+PRIOR_MEDIA+audit.llm_cost_usd+audit.unresolved_llm_usd<=AUTH_MAX
            except Exception:
                await quote.get_by_test_id("chat-inline-confirm-cancel").click()
                raise
            save("video-only-approval.json",{"ask_id":pending["ask_id"],"row":expected,"source":canvas})
            audit.approved=expected
            async with page.expect_response(lambda r:r.request.method=="POST" and urlsplit(r.url).path.endswith(f"/{pending['ask_id']}/answer")) as action:
                await quote.get_by_test_id("chat-inline-confirm-ok").click()
            started=await action.value
            assert started.status==202 and started.request.post_data_json["selected"]==["start"]
            data["start"]={"http":started.status,"ask_id":pending["ask_id"]}
            for _ in range(1440):
                if audit.terminal:
                    break
                await asyncio.sleep(.75)
            assert audit.terminal, "Video processing has not emitted a terminal receipt; do not resubmit."
            assert audit.terminal[-1]["status"]=="done"
            assert len(asks(chat))==1 and not (OUT/"still-attempt.json").exists()
            data["canvas"]=await save_canvas(page,saved_host,audit,still_path=FIRST/"still-original.png")
            response=await page.request.get(urljoin(saved_host,"/comfyart/usage?page=1&page_size=30&include_unknown=1"))
            if response.ok:
                data["usage_in_saved_project"]=await response.json()
            data["observed"]=True
        finally:
            try:
                data["wallet_after"]=await wavespeed.fetch_balance(wallet)
                if "wallet_before" in data:
                    data["wallet_delta_usd"]=data["wallet_before"]-data["wallet_after"]
            except Exception as error:
                data["wallet_delta_error"]=type(error).__name__
            save("video-recovery-evidence.json",{**data,**audit.evidence()})
            if not data.get("observed"):
                await page.screenshot(path=str(OUT/"video-recovery-diagnostic.png"),timeout=6000)
            await browser.close()
