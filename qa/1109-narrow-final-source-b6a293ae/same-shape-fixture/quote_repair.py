"""Native SONA intake and Cancel, with exact quote-only WaveSpeed boundary."""

from hashlib import sha256
from io import BytesIO
from PIL import Image
from decimal import Decimal
import asyncio
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import aiohttp
from playwright.async_api import async_playwright

import replay as prior
from replay import local_app, mock_ws, scripted_llm, seed_local_replay, ws_forward  # noqa: F401
from ComfyArt.api import gen_ledger, wavespeed
from ComfyArt.api.providers import ensure_run_store
from ComfyArt.bot.local_llm import LocalLlmProvider
from live_transport import SingleSpecEdit
from quote_transport import BALANCE, ORIGIN, QuoteFence

OUT, PIN, MODE = prior.OUT, prior.PINS, prior.MODE
SUPPLY = os.environ["SONA_PROVIDER_MODE"]
OFFICIAL = SUPPLY in {"official", "live"}
START = SUPPLY in {"start-dry", "live"}
FAULT = os.environ.get("SONA_PROOF_FAULT", "control")
assert SUPPLY == "start-dry" and FAULT in {"control", "same-shape-replace"}
EXPECT_LEGACY = os.environ.get("SONA_EXPECT_LEGACY") == "yes"
assert not EXPECT_LEGACY or FAULT == "same-shape-replace"
assert MODE == "uploaded"
plan = json.loads(Path(__file__).with_name("plan.json").read_text())
BRIEF = prior.BRIEF = plan["brief"]
prior.SEED_PATH = Path(os.environ["SONA_REPAIR_REFERENCE_PNG"])
prior.SEED = prior.SEED_PATH.read_bytes()
prior.SEED_SHA = sha256(prior.SEED).hexdigest()
assert prior.SEED_SHA == plan["reference_sha256"]
prior.SECTIONS = ((plan["role"], plan["prompt"]),)
shared = prior.shared


class OneSpec(prior.Sona):
    def respond(self, messages):
        if self.phase in (0, 2):
            return super().respond(messages)
        if self.phase == 1:
            context = shared._messages_text(messages)
            phrases = ("product-website", "quote_plan", "conceptual example data")
            if not all(value in context for value in phrases):
                return super().respond(messages)
            self.phase = 2
            return super().respond(messages)
        assert START, "The quote-only planner cannot generate an image"
        if self.phase == 6:
            [step] = self.followup
            self.phase = 7
            return self.command("generate_image", step["arguments"])
        if self.phase == 7:
            [holder] = shared._all_ids(messages)
            self.phase = 8
            return self.command("wait_generation", {"ids": [holder]})
        assert self.phase == 8 or (FAULT != "control" and self.phase == 9)
        if self.phase == 8:
            [result] = shared._last_tool_json(messages, "results")["results"]
            assert result["placed"]
            [self.delivered] = result["shapes"]
            self.phase = 9
        return shared._reply("规格对比板已放上画布。")


prior.Sona = OneSpec

FROZEN_REPAIR = Path(os.environ['SONA_SPEC_RAW_MANIFEST'])
frozen_meta = json.loads(FROZEN_REPAIR.read_text())
frozen_path = FROZEN_REPAIR.parent / frozen_meta['file']
assert frozen_path.parent == FROZEN_REPAIR.parent and frozen_path.name == 'supplier-specifications.png'
bits = frozen_path.read_bytes()
assert sha256(bits).hexdigest() == frozen_meta['sha256']
with Image.open(BytesIO(bits)) as image:
    assert image.format == 'PNG' and list(image.size) == frozen_meta['pixels']


def repaired_output(task, ratio, index):
    assert SUPPLY == 'start-dry' and task == 'task1' and ratio == '16:9' and index == 0
    return bits


prior.image_fixture = repaired_output



async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(wavespeed._base() + BALANCE) as response:
            assert response.ok
            return (await response.json())["data"]["balance"]


async def test_sona_quote_only(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert pins == [PIN[k] for k in ("head", "tree", "dist")]
    shared._add_flare_models(monkeypatch)
    script, _, blocked_hosts = scripted_llm
    shared.write_settings(**{
        "bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
        "llm_mode": "official", "llm_provider": "deepseek", "agent-credits-usd": 2.0,
        "bot-max-steps": 26, "agent-wall-time-min": 19 if START else 4, "memory-enabled": False,
        "proactive-memory": False, "proactive-skills": False, "proactive-review": False,
    })
    if OFFICIAL:
        monkeypatch.setenv("WAVESPEED_BASE_URL", ORIGIN)
    ratio, model = "16:9", shared.EDIT
    quotes, terminal, app_jobs = [], [], []
    chat = None
    if START:
        paid = SingleSpecEdit(monkeypatch, OUT, PIN, plan, lambda: shared.block_list(chat), SUPPLY == "live")
    else:
        fence = QuoteFence(OUT, wavespeed._base(), official=OFFICIAL, model=model, ratio=ratio, refs=True)
        fence.install(monkeypatch)
    opening = await balance()

    def wire_counts():
        if START:
            return paid.counts()
        return [len(mock_ws[k]) for k in ("quotes", "submits", "uploads")]

    script.wire_counts = wire_counts
    real_quote, broadcast = LocalLlmProvider._quote_steps, shared.bot_turns.broadcast

    async def capture_quote(provider, steps, *args, **kwargs):
        quote = await real_quote(provider, steps, *args, **kwargs)
        if quote is not None:
            quotes.append((steps, quote))
        return quote

    def capture_done(event, payload):
        if event == "turn_done" and payload.get("chat_id") == chat:
            terminal.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(LocalLlmProvider, "_quote_steps", capture_quote)
    monkeypatch.setattr(shared.bot_turns, "broadcast", capture_done)
    ready_to_replace = asyncio.get_running_loop().create_future()
    replaced = asyncio.Event()
    wait_stage = LocalLlmProvider._wait_stage_done

    async def hold_after_verified_wait(provider, *arguments, **kwargs):
        raw = await wait_stage(provider, *arguments, **kwargs)
        if not ready_to_replace.done():
            data = json.loads(raw)
            [result] = data["results"]
            assert result["placed"] is True
            [placed_shape] = result["shapes"]
            ready_to_replace.set_result(placed_shape)
            await asyncio.wait_for(replaced.wait(), timeout=30)
        return raw

    if FAULT == "same-shape-replace":
        monkeypatch.setattr(LocalLlmProvider, "_wait_stage_done", hold_after_verified_wait)
    receipt = {"pins": PIN, "official_price": OFFICIAL, "lane": MODE, "brief": BRIEF,
               "planner": "one fully specified section", "browser_job_posts": app_jobs,
               "confirmed_current_cells": plan["current_cells"], "footnote": plan["footnote"]}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def capture_job(request):
            if request.method == "POST" and urlsplit(request.url).path.endswith("/wavespeed/run"):
                app_jobs.append("wavespeed/run")

        page.on("request", capture_job)
        fault_events = []
        receipt["fault"] = FAULT
        receipt["fault_events"] = fault_events

        def observe_canvas(request):
            if request.method != "POST" or not urlsplit(request.url).path.endswith("/comfyart/mcp_command_result"):
                return
            body = request.post_data_json
            if body.get("action") == "get_canvas" and replaced.is_set():
                shapes = (body.get("result") or {}).get("shapes") or []
                if any(shape.get("id") == receipt["replacement"]["shape"]
                       and shape.get("url") == receipt["replacement"]["replacement_url"] for shape in shapes):
                    fault_events.append("actual_canvas_reported_same_shape_with_new_media")

        page.on("request", observe_canvas)
        try:
            await prior.open_skill(page, local_app, script)
            monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
            [source] = await shared.canvas_images(page)
            raw = await page.request.get(urljoin(page.url, source["src"]))
            assert raw.ok and sha256(await raw.body()).hexdigest() == prior.SEED_SHA
            assert source["pixels"] == [2224, 1664]
            receipt["reference"] = {"sha256": prior.SEED_SHA, "canvas_shape": source["id"], "pixels": source["pixels"]}
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as posted:
                await composer.press("Enter")
            send = await posted.value
            chat = urlsplit(send.url).path.split("/")[-2]
            assert send.status == 200 and send.request.post_data_json["text"] == BRIEF
            refs = send.request.post_data_json["refs"]
            assert len(refs) == 1 and refs[0]["id"] == source["id"]
            card = page.get_by_test_id("chat-inline-planquote")
            assert await shared._wait(lambda: shared.pending_quote(chat) or terminal, timeout=40)
            assert not terminal, [item.get("status") for item in terminal]
            await card.wait_for(timeout=12000)
            [pending] = shared.pending_quote(chat)
            [(steps, quote)] = quotes
            assert pending["price_state"] == "quote" and quote.ask
            originals = prior.SECTIONS
            assert len(steps) == len(quote.lines) == len(pending["lines"]) == len(originals) == 1
            role_digests = []
            for step, line, (title, prompt) in zip(steps, quote.lines, originals, strict=True):
                args = step["arguments"]
                assert step["tool"] == "generate_image" and step["text"] == title
                assert args["skill"] == prior.SKILL and args["count"] == 1 and args["ratio"] == ratio
                assert args["prompt"] == prompt and line.source == "quote" and line.units == 1
                wire_amount = paid.prices[0] if START else fence.prices[0]["amount_usd"]
                assert float(wire_amount) == line.amount
                assert args["refs"] == [source["id"]] and args["ref_modes"] == ["content"]
                role_digests.append({"role": title, "prompt_sha256": sha256(prompt.encode()).hexdigest(),
                                     "row_usd": line.amount, "ratio": ratio})
            assert wire_counts() == ([1, 0, 0] if START or not OFFICIAL else [0, 0, 0]) and not app_jobs
            if not START:
                assert len(fence.prices) == 1 and not fence.blocked
            assert abs(sum(row["row_usd"] for row in role_digests) - quote.total) < 1e-7
            receipt.update(native_quote=pending, planned_rows=role_digests, model=model,
                           confirmed_quote_usd=quote.total, wallet_covers_quote=opening >= quote.total)
            await card.screenshot(path=str(OUT / "02-native-quote.png"))
            if START:
                await paid.stage(pending, Decimal(str(opening)))
                receipt["start"] = [await shared.confirm(page, card, pending["ask_id"])]
                if FAULT == "same-shape-replace":
                    shape_id = await asyncio.wait_for(ready_to_replace, timeout=25)
                    [before] = [s for s in await shared.canvas_images(page) if s["id"] == shape_id]
                    original = await page.request.get(urljoin(page.url, before["src"]))
                    assert original.ok and sha256(await original.body()).hexdigest() == frozen_meta["sha256"]
                    await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
                    point = await page.evaluate("""id => {
                      const editor = window.__caEditor;
                      const box = editor.getShapePageBounds(id);
                      return editor.pageToScreen({x: box.x + box.w / 2, y: box.y + box.h / 2});
                    }""", shape_id)
                    await page.mouse.click(point["x"], point["y"], button="right")
                    menu = page.get_by_role("menuitem", name="替换", exact=True)
                    try:
                        await menu.wait_for(timeout=5000)
                    except Exception:
                        await page.screenshot(path=str(OUT / "menu-diagnostic.png"))
                        raise
                    async with page.expect_file_chooser() as chooser:
                        await menu.click()
                    await (await chooser.value).set_files({"name": "native-replacement-anchor.png", "mimeType": "image/png",
                                                         "buffer": prior.SEED})
                    await page.wait_for_function("""([id, old]) => {
                       const editor = window.__caEditor;
                       const shape = editor.getShape(id);
                       const src = shape && editor.getAsset(shape.props.assetId)?.props.src;
                       return src && src !== old;
                    }""", arg=[shape_id, before["src"]], timeout=10000)
                    [after] = [s for s in await shared.canvas_images(page) if s["id"] == shape_id]
                    actual = await page.request.get(urljoin(page.url, after["src"]))
                    assert actual.ok and sha256(await actual.body()).hexdigest() == prior.SEED_SHA
                    receipt["replacement"] = {"shape": shape_id, "original_url": before["src"],
                                              "original_sha256": frozen_meta["sha256"],
                                              "replacement_url": after["src"], "replacement_sha256": prior.SEED_SHA}
                    replaced.set()
                assert await shared._wait(lambda: bool(terminal), timeout=850)
                done = terminal[-1]
                check = done["self_check"]
                if FAULT == "control" or EXPECT_LEGACY:
                    assert done["status"] == "done"
                    assert bool(fault_events) == EXPECT_LEGACY
                    assert [check[k] for k in ("expected", "generated", "placed", "missing")] == [1, 1, 1, 0]
                else:
                    assert fault_events and done["run"]["status"] == "paused"
                    assert done["run"]["stop"]["code"] == "stuck:self_check_failed"
                    assert [check[k] for k in ("expected", "generated", "placed", "missing")] == [1, 1, 0, 1]
                assert wire_counts() == [2, 1, 1] and len(app_jobs) == 1 and not blocked_hosts
                [kept, added] = await shared.canvas_images(page)
                assert kept == source
                assert added["id"] == script.delivered
                assert paid.original["pixels"] == frozen_meta["pixels"]
                served = await page.request.get(urljoin(page.url, added["src"]))
                assert paid.original["sha256"] == frozen_meta["sha256"]
                expected_canvas_sha = prior.SEED_SHA if FAULT == "same-shape-replace" else frozen_meta["sha256"]
                assert served.ok and sha256(await served.body()).hexdigest() == expected_canvas_sha
                ledger = gen_ledger.run(paid.task)
                [usage] = [row for row in ensure_run_store().list_usage_events(run_id=f"ws:{paid.task}")
                           if row["kind"] == "paid_call"]
                assert ledger["status"] == "completed" and ledger["quoted_usd"] == float(paid.amount)
                assert usage["status"] == "done" and usage["amount_usd"] == float(paid.amount)
                delta = round(opening - await balance(), 8)
                assert abs(delta - (float(paid.amount) if OFFICIAL else 0)) <= 0.0001
                await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
                await page.screenshot(path=str(OUT / "03-final-canvas.png"), mask=[page.get_by_test_id("ws-balance")])
                disposition = "placed_one_specification" if FAULT == "control" else (
                    "legacy_counted_replacement" if EXPECT_LEGACY else "paused_unverified_placement")
                receipt.update(verified=True, disposition=disposition, wallet_delta_usd=delta,
                               supplier_uploads=1, supplier_submits=1,
                               supplier_original=paid.original, canvas_sha256=expected_canvas_sha,
                               usage_usd=usage["amount_usd"])
                return
            async with page.expect_response(lambda r: r.request.method == "POST" and
                                            r.url.endswith(f"/{pending['ask_id']}/answer")) as cancelled:
                await card.get_by_test_id("chat-inline-confirm-cancel").click()
            response = await cancelled.value
            assert response.status == 202 and response.request.post_data_json["selected"] == ["cancel"]
            assert await shared._wait(lambda: bool(terminal), timeout=25)
            assert terminal[-1]["run"]["stop"]["code"] == "user_stop:quote_declined"
            assert not app_jobs and not mock_ws["submits"] and not mock_ws["uploads"] and not fence.blocked and not blocked_hosts
            assert [source] == await shared.canvas_images(page)
            assert (not mock_ws["quotes"]) == OFFICIAL
            receipt["wallet_delta_usd"] = round(opening - await balance(), 8)
            assert receipt["wallet_delta_usd"] == 0
            receipt.update(verified=True, disposition="cancelled_native_quote", supplier_uploads=0, supplier_submits=0)
        finally:
            if START:
                receipt.update(traffic=paid.audit, wire_counts=wire_counts(), supplier_task=paid.task)
            else:
                receipt.update(prices=fence.prices, supplier_blocked=fence.blocked)
            receipt.update(terminal=terminal, fallback_blocked_hosts=blocked_hosts)
            shared.save("evidence.json", receipt)
            await browser.close()
