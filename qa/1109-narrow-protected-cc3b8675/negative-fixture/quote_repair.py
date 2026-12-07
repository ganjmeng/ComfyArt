"""Native SONA intake and Cancel, with exact quote-only WaveSpeed boundary."""

from hashlib import sha256
from io import BytesIO
from PIL import Image
from decimal import Decimal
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
assert SUPPLY == "start-dry" and FAULT in {"control", "wrong-task", "unavailable-canvas"}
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
            if FAULT == "wrong-task":
                assert result["placement_verified"] is False and result["placed"] is False
                assert not result["shapes"]
            else:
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

        async def change_proof(route):
            if route.request.method != "POST":
                return await route.continue_()
            body = route.request.post_data_json
            result = body.get("result") or {}
            if FAULT == "wrong-task" and body.get("action") == "wait_generation" and isinstance(result.get("results"), list):
                for row in result["results"]:
                    if row.get("placed") and row.get("placed_task_id"):
                        row["placed_task_id"] = "ws:unrelated-local-task"
                        fault_events.append("changed_reported_task_before_server_validation")
                        return await route.continue_(post_data=json.dumps(body))
            if FAULT == "unavailable-canvas" and body.get("action") == "get_canvas" and isinstance(result.get("shapes"), list):
                body["result"].pop("shapes")
                fault_events.append("omitted_canvas_snapshot_from_browser_reply")
                return await route.continue_(post_data=json.dumps(body))
            await route.continue_()

        if FAULT != "control":
            await page.route("**/comfyart/mcp_command_result", change_proof)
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
                assert await shared._wait(lambda: bool(terminal), timeout=850)
                done = terminal[-1]
                if FAULT == "control":
                    assert done["status"] == "done" and not fault_events
                else:
                    assert fault_events and done["run"]["status"] == "paused"
                    assert done["run"]["stop"]["code"] == "stuck:self_check_failed"
                    check = done["self_check"]
                    assert [check[k] for k in ("expected", "generated", "placed", "missing")] == [1, 1, 0, 1]
                assert wire_counts() == [2, 1, 1] and len(app_jobs) == 1 and not blocked_hosts
                [kept, added] = await shared.canvas_images(page)
                assert kept == source
                if FAULT != "wrong-task":
                    assert added["id"] == script.delivered
                assert paid.original["pixels"] == added["pixels"] == frozen_meta["pixels"]
                served = await page.request.get(urljoin(page.url, added["src"]))
                assert served.ok and sha256(await served.body()).hexdigest() == paid.original["sha256"] == frozen_meta["sha256"]
                ledger = gen_ledger.run(paid.task)
                [usage] = [row for row in ensure_run_store().list_usage_events(run_id=f"ws:{paid.task}")
                           if row["kind"] == "paid_call"]
                assert ledger["status"] == "completed" and ledger["quoted_usd"] == float(paid.amount)
                assert usage["status"] == "done" and usage["amount_usd"] == float(paid.amount)
                delta = round(opening - await balance(), 8)
                assert abs(delta - (float(paid.amount) if OFFICIAL else 0)) <= 0.0001
                await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}); }")
                await page.screenshot(path=str(OUT / "03-final-canvas.png"), mask=[page.get_by_test_id("ws-balance")])
                disposition = "placed_one_specification" if FAULT == "control" else "paused_unverified_placement"
                receipt.update(verified=True, disposition=disposition, wallet_delta_usd=delta,
                               supplier_uploads=1, supplier_submits=1,
                               delivered={**paid.original, "shape": added["id"], "usage_usd": usage["amount_usd"]})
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
