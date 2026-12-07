"""KuroBrew stage two using the historical anchor through the native attachment path."""
import io
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urljoin, urlsplit

import aiohttp
from PIL import Image
from playwright.async_api import async_playwright
import pytest

import replay_offline as prior
from ComfyArt.api import bot_asks, bot_turns, gen_ledger, mcp_commands, wavespeed
from ComfyArt.api.providers import ensure_run_store
from ComfyArt.bot.local_llm import LocalLlmProvider
from replay_offline import local_app, mock_ws, scripted_llm, ws_forward
from transport import SupplierFence

OUT = Path(os.environ["KUROBREW_STAGE_ARTIFACTS"])
LIVE = PRICE_ONLY = CANCEL_QUOTE = False
PRODUCT_PIN = json.loads(Path(os.environ["KUROBREW_PRODUCT_PIN"]).read_text())
RATIOS = ("4:5", "1:1", "16:9", "9:16")
OUTPUT_NAMES = ("01-kettle-hero", "02-grinder-detail", "03-pour-over", "04-grinder-vertical")
BRIEF = prior.LOCKED_BRIEF + (
    "\n已附上上一轮已完成的 KuroBrew 双产品原图。以这张现有画布图片作为唯一内容参考，只续做四张；"
    "不要重新生成锚点。四张依次为 4:5 温控壶主图、1:1 磨豆机刀盘及滚花细节、16:9 手冲注水场景和 9:16 磨豆机竖图。"
    "保持同一温控壶和磨豆机的产品形态、材质，以及 KuroBrew 品牌字标。"
)


class Continuation(prior.Script):
    """Replay the archived planner's four roles, changing only the real reference ID."""

    source = ""

    def respond(self, messages):
        if self.phase == 2:
            assert self.source.startswith("shape:")
            for row in self.followup["steps"]:
                row["arguments"]["refs"] = [self.source]
            self.phase = 6
            return self.command("quote_plan", self.followup)
        if self.phase == 6 and self.frames_dispatched == len(RATIOS) and self.replayed_row:
            self.phase = 7
            self.final_ids = prior._all_ids(messages)
            assert len(self.final_ids) == len(RATIOS), self.final_ids
            self.awaiting_wait = self.final_ids[:1]
            return self.command("wait_generation", {"ids": self.awaiting_wait})
        return super().respond(messages)


@pytest.fixture(autouse=True)
def imported_replay(monkeypatch):
    for attr, key in (("HEAD", "head"), ("SOURCE", "tree"), ("DIST", "dist")):
        monkeypatch.setattr(prior, attr, PRODUCT_PIN[key])
    make_image = prior.mount_image
    monkeypatch.setattr(prior, "mount_image", lambda task, ratio, index: make_image(task, ratio, index + 1))
    monkeypatch.setattr(prior, "Script", Continuation)
    monkeypatch.setattr(prior, "PLAN_MODE", "none")
    monkeypatch.setattr(prior, "WAIT_MODE", "individual")
    monkeypatch.setattr(prior, "PROBE_REPLAY", True)


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{wavespeed._base()}/api/v3/balance") as response:
            assert response.ok
            return (await response.json())["data"]["balance"]


async def test_imported_kurobrew_four_extensions(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True
    ).splitlines() == [prior.HEAD, prior.SOURCE, prior.DIST]
    assert prior.sha256(prior.SEED_BYTES).hexdigest() == prior.SEED_SHA
    prior._add_flare_models(monkeypatch)
    script, planner, offline_blocks = scripted_llm
    prior.write_settings(**{
        "bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
        "llm_mode": "official", "llm_provider": "deepseek", "agent-credits-usd": 2.0,
        "bot-max-steps": 30, "agent-wall-time-min": 20 if LIVE else 4, "agent-budget-loop": True,
        "memory-enabled": False, "proactive-memory": False, "proactive-skills": False, "proactive-review": False,
    })
    assert urlsplit(wavespeed._base()).hostname == "127.0.0.1"
    fence = SupplierFence(
        OUT, wavespeed._base(), prior.EDIT, RATIOS, prior.SEED_SHA,
        None, lambda: prior.block_list(fence.chat),
        price_only=CANCEL_QUOTE,
    )
    fence.install(monkeypatch)
    quote_steps = LocalLlmProvider._quote_steps
    broadcast = bot_turns.broadcast
    rated, browser_posts, terminal = [], [], []

    async def observe_quote(provider, steps, *args, **kwargs):
        quote = await quote_steps(provider, steps, *args, **kwargs)
        if quote is not None:
            rated.append((steps, quote))
        return quote

    def observe_done(event, payload):
        if event == "turn_done" and payload.get("chat_id") == fence.chat:
            terminal.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(LocalLlmProvider, "_quote_steps", observe_quote)
    monkeypatch.setattr(bot_turns, "broadcast", observe_done)
    receipt = {"pin": prior.HEAD, "source_tree": prior.SOURCE, "dist_tree": prior.DIST,
               "mode": "price_only" if PRICE_ONLY else "dry_cancel" if CANCEL_QUOTE else "live" if LIVE else "dry",
               "browser_posts": browser_posts, "terminal": terminal}
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda request: request.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def capture(response):
            path = urlsplit(response.url).path
            if response.request.method == "POST" and re.search(r"/(?:send|answer|upload/image|wavespeed/run)$", path):
                browser_posts.append({"path": path, "status": response.status})

        page.on("response", capture)
        try:
            await page.goto(local_app)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{prior.SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=15000)
            await prior._bind_open_project(page)
            monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
            await page.locator(".ca-composer__foot input[type=file]").set_input_files({
                "name": "kurobrew-approved-anchor.png", "mimeType": "image/png", "buffer": prior.SEED_BYTES,
            })
            await page.get_by_test_id("user-ref-chip").wait_for(timeout=15000)
            [source] = await prior.canvas_images(page)
            served = await page.request.get(urljoin(page.url, source["src"]))
            assert served.ok and await served.body() == prior.SEED_BYTES
            script.source = source["id"]
            receipt["source"] = {**source, "sha256": prior.SEED_SHA}
            initial_balance = await balance()
            receipt["wallet_before_usd"] = initial_balance
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            response = await sent.value
            fence.chat = urlsplit(response.url).path.split("/")[-2]
            assert response.status == 200
            assert [ref["id"] for ref in response.request.post_data_json["refs"]] == [script.source]

            question = await prior.wait_dock(page, timeout=30000)
            read = await prior.read_page(question)
            assert read["block_count"] == 3 and read["selected"] == [0, 0, 0]
            for index, pick in enumerate((0, 1, 1)):
                await prior.select_on_block(question, index, pick)
            await question.get_by_test_id("question-body").evaluate("el => { el.scrollTop = el.scrollHeight }")
            await question.screenshot(path=str(OUT / "01-intake.png"))
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as answered:
                await question.get_by_role("button", name=re.compile("提交")).click()
            answer = await answered.value
            assert answer.status == 202 and answer.request.post_data_json == prior.FROZEN["answer"]
            receipt["answer"] = answer.request.post_data_json

            card = await prior.wait_card(page, fence.chat)
            [pending] = prior.pending_quote(fence.chat)
            [(_, quote)] = rated
            assert pending["price_state"] == "quote" and len(pending["lines"]) == len(RATIOS)
            assert await prior.canvas_images(page) == [source]
            assert not fence.attempts and not fence.uploads
            for line in quote.lines:
                assert line.source == "quote" and line.units == 1
            assert quote.currency in ("", "USD")
            receipt["quote"] = pending
            receipt["brief"] = BRIEF
            receipt["expected_ratios"] = list(RATIOS)
            receipt["quote_rows"] = [
                {"label": native["text"], "amount_usd": line.amount, "source": line.source,
                 "approval_ratio": json.loads(line.key[2]).get("ratio")}
                for native, line in zip(pending["lines"], quote.lines, strict=True)
            ]
            receipt["free_price_wire_before_start"] = [
                {"model": body.get("model_id"), "ratio": body["input"].get("aspect_ratio"),
                 "resolution": body["input"].get("resolution"), "references": body["input"].get("images")}
                for body in mock_ws["quotes"]
            ]
            await card.screenshot(path=str(OUT / "02-four-frame-quote.png"))
            expected_wire = [{"model": prior.EDIT, "ratio": ratio, "resolution": "2k", "references": ["ref-1"]}
                             for ratio in RATIOS]
            assert receipt["free_price_wire_before_start"] == expected_wire, (
                "Compact ordered ratios changed before native Start", receipt["free_price_wire_before_start"])
            assert [line["approval_ratio"] for line in receipt["quote_rows"]] == list(RATIOS), receipt["quote_rows"]
            fence.stage(pending["ask_id"], script.followup["steps"], quote.lines, script.source)
            if CANCEL_QUOTE:
                async with page.expect_response(lambda r: r.request.method == "POST"
                                                and r.url.endswith(f"/{pending['ask_id']}/answer")) as cancelled:
                    await card.get_by_test_id("chat-inline-confirm-cancel").click()
                cancellation = await cancelled.value
                assert cancellation.status == 202 and cancellation.request.post_data_json.get("selected") == ["cancel"]
                assert await prior._wait(lambda: bool(terminal), timeout=30)
                assert terminal[-1]["run"]["stop"]["code"] == "user_stop:quote_declined"
                assert not any(post["path"].endswith("/wavespeed/run") for post in browser_posts)
                assert not fence.attempts and not fence.uploads
                receipt["wallet_after_usd"] = await balance()
                receipt["wallet_delta_usd"] = round(initial_balance - receipt["wallet_after_usd"], 8)
                assert receipt["wallet_delta_usd"] == 0
                assert not offline_blocks
                receipt["verified"] = True
                return
            await fence.release(initial_balance)
            receipt["start"] = await prior.confirm(page, card, pending["ask_id"])

            assert await prior._wait(lambda: bool(terminal), timeout=850 if LIVE else 75)
            assert terminal[-1]["status"] == "done", terminal
            assert len([x for x in prior.block_list(fence.chat) if x.get("kind") == "plan_quote"]) == 1
            assert len([x for x in browser_posts if x["path"].endswith("/wavespeed/run")]) == 4
            assert fence.attempts == list(RATIOS) and len(fence.uploads) == 1
            assert script.replayed_row and script.closed == 1
            assert {x["ratio"] for x in fence.originals.values()} == set(RATIOS)
            canvas = [row for row in await prior.canvas_images(page) if row["id"] != script.source]
            assert len(canvas) == len(RATIOS) and script.placed is not None
            placed = {row["id"]: row for row in canvas}
            for ratio, name, wait in zip(RATIOS, OUTPUT_NAMES, script.placed, strict=True):
                [shape] = wait["shapes"]
                asset = placed[shape]
                result = await page.request.get(urljoin(page.url, asset["src"]))
                body = await result.body()
                assert result.ok
                original = fence.originals[fence.tasks[ratio]]
                assert prior.sha256(body).hexdigest() == original["sha256"]
                with Image.open(io.BytesIO(body)) as image:
                    assert list(image.size) == asset["pixels"]
                    original["pixels"] = list(image.size)
                    suffix = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[image.format]
                original["native_file"] = f"{name}.{suffix}"
                expected = prior.SIZES[ratio]
                assert abs(asset["pixels"][0] / asset["pixels"][1] / (expected[0] / expected[1]) - 1) <= 0.015
            store = ensure_run_store()
            accepted = {}
            for ratio, task in fence.tasks.items():
                generation = gen_ledger.run(task)
                [usage] = [row for row in store.list_usage_events(run_id=f"ws:{task}")
                           if row["kind"] == "paid_call" and row["tool"] == "image_edit"]
                amount = float(fence.rows[ratio]["usd"])
                assert generation and generation["model"] == prior.EDIT and generation["status"] == "completed"
                assert generation["quoted_usd"] == amount
                assert usage["amount_usd"] == amount and usage["status"] == "done"
                accepted[ratio] = {"task": task, "generation_ledger": generation, "usage": usage}
                fence.record("task_accounting", ratio=ratio, task=task, application_quote_usd=amount,
                             generation_status=generation["status"], usage_status=usage["status"])
            receipt["task_accounting"] = accepted
            final_balance = await balance()
            receipt["wallet_after_usd"] = final_balance
            receipt["wallet_delta_usd"] = round(initial_balance - final_balance, 8)
            assert abs(receipt["wallet_delta_usd"] - (fence.total if LIVE else 0)) <= 0.0001
            assert not offline_blocks
            if LIVE:
                assert not mock_ws["submits"] and not mock_ws["uploads"] and not mock_ws["quotes"]
            else:
                assert len(mock_ws["submits"]) == 4
            await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / "03-five-canvas-images.png"), mask=[page.get_by_test_id("ws-balance")])
            receipt["verified"] = True
        finally:
            receipt.update({"attempts": fence.attempts, "tasks": fence.tasks, "uploads": len(fence.uploads),
                            "outputs": fence.originals, "planner_requests": planner, "confirmed_usd": fence.total})
            receipt["external_request_attempts"] = len(offline_blocks)
            prior.save("evidence.json", receipt)
            if fence.chat and (active := bot_turns.ACTIVE_TURNS.get(fence.chat)):
                active.handle.stop_requested = True
                bot_asks.cancel_chat_asks(fence.chat)
                await prior._wait(lambda: fence.chat not in bot_turns.ACTIVE_TURNS, timeout=5)
            await browser.close()
