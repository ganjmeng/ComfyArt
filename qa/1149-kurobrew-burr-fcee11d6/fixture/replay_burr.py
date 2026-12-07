"""Native KuroBrew one-row refinement with an authenticated supplier boundary."""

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
from ComfyArt.api import bot_turns, gen_ledger, mcp_commands, wavespeed
from ComfyArt.api.providers import ensure_run_store
from ComfyArt.bot.local_llm import LocalLlmProvider
from replay_offline import local_app, mock_ws, scripted_llm, ws_forward
from transport import SupplierFence, live_credential

OUT = Path(os.environ["KUROBREW_STAGE_ARTIFACTS"])
MODE = os.environ["KUROBREW_BURR_MODE"]
assert MODE in ("dry", "dry_cancel", "quote", "live")
CANCEL = MODE in ("dry_cancel", "quote")
OFFICIAL = MODE in ("quote", "live")
PIN = (
    "fcee11d612f474a4b8d862c7b3c6b27e6d2f5c95",
    "a82cf0f4c94a5c49f0f20e86d8dd33afb4f45b95",
    "c8dc779f88c58a2c8ba2d8fe1be2f6d8d3c937e6",
)
SOURCE_BASENAME = "04-grinder-vertical.png"
SOURCE_SHA = "b1f7b78da81ff1eaac44659a77e0259adf87e3b640a52438234ede1b29ccfd15"
PAID_SHA = "ecd2a2c97e3fffa97c0515f0f32bfdd3889bf4cc2a5699e716cd8589ac92a498"
RATIO = "1:1"
LABEL = "磨豆机刀盘及滚花特写（1:1）"
BRIEF = prior.LOCKED_BRIEF + (
    "\n只修正磨豆机细节。第一张（唯一一张）细节图用 1:1。使用附上的上轮磨豆机竖图保留同一机身、"
    "哑光黑材质和 KuroBrew 精确字标。只卸下底部接粉杯，倾斜机身，清楚露出底部金属锥形刀盘、"
    "切削齿和外环。在同一个三分之四低角度特写中同时看到刀盘、机身和字标。"
)
PROMPT = (
    "Square luxury macro photograph of the exact KuroBrew manual grinder in the reference. "
    "Keep its slim matte-black cylindrical body, knurled grip and small exact engraved ‘KuroBrew’ wordmark. "
    "Detach only the plain lower catch cup and tilt the intact grinder to clearly reveal the stainless steel "
    "conical burr, spiral cutting teeth and concentric toothed ring recessed in the underside. "
    "Three-quarter low-angle macro, underside cutter in focus and the knurling and legible wordmark "
    "in the same frame. Charcoal background, controlled raking light picks out the cutter teeth and matte finish. "
    "One grinder, one macro frame. No kettle, beans, added labels, cutaway, collage or diagram."
)


class GrinderDetail(prior.Script):
    source = ""
    paid_args = None

    def respond(self, messages):
        if self.phase == 2:
            assert self.source.startswith("shape:")
            self.paid_args = {
                "skill": prior.SKILL, "count": 1, "ratio": RATIO, "prompt": PROMPT,
                "refs": [self.source], "ref_modes": ["content"],
            }
            step = {"tool": "generate_image", "text": LABEL, "arguments": self.paid_args}
            self.phase = 3
            return self.command("quote_plan", {"steps": [step]})
        if self.phase == 3:
            self.phase = 4
            return self.command("generate_image", self.paid_args)
        if self.phase == 4:
            [holder] = prior._all_ids(messages)
            self.phase = 5
            self.awaiting_wait = [holder]
            return self.command("wait_generation", {"ids": [holder]})
        if self.phase == 5:
            wait = prior._last_tool_json(messages, "results")
            [row] = wait["results"]
            assert [row["id"]] == self.awaiting_wait and row["placed"], row
            self.placed = row
            self.phase = 6
            self.closed = 1
            return prior._reply("已完成一张 KuroBrew 磨豆机刀盘及滚花特写。")
        return super().respond(messages)


@pytest.fixture(autouse=True)
def grinder_replay(monkeypatch):
    source = Path(os.environ["KUROBREW_BURR_SOURCE"])
    assert source.name == SOURCE_BASENAME
    original = source.read_bytes()
    assert prior.sha256(original).hexdigest() == SOURCE_SHA
    with Image.open(io.BytesIO(original)) as image:
        assert image.format == "PNG" and image.size == (1440, 2560)
    paid_path = os.environ.get("KUROBREW_BURR_REPLAY_SOURCE")
    if paid_path:
        assert MODE == "dry"
        paid_dir = Path(paid_path)
        receipt = json.loads((paid_dir / "evidence.json").read_text())
        assert receipt["verified"] and receipt["wallet_delta_usd"] == 0.1035
        task = receipt["tasks"][RATIO]
        plate = receipt["outputs"][task]
        image_bytes = (paid_dir / "02-grinder-burr.png").read_bytes()
        assert len(image_bytes) == plate["bytes"]
        assert prior.sha256(image_bytes).hexdigest() == plate["sha256"] == PAID_SHA
        with Image.open(io.BytesIO(image_bytes)) as image:
            assert image.format == "PNG" and list(image.size) == plate["pixels"] == [1920, 1920]
        monkeypatch.setitem(prior.SIZES, RATIO, (1920, 1920))
        monkeypatch.setattr(prior, "mount_image", lambda task, ratio, index: image_bytes)
    else:
        mount = prior.mount_image
        monkeypatch.setattr(prior, "mount_image", lambda task, ratio, index: mount(task, ratio, index + 1))
    monkeypatch.setattr(prior, "SEED_BYTES", original)
    monkeypatch.setattr(prior, "SEED_SHA", SOURCE_SHA)
    monkeypatch.setattr(prior, "Script", GrinderDetail)


async def balance():
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{wavespeed._base()}/api/v3/balance") as response:
            assert response.ok
            return (await response.json())["data"]["balance"]


async def test_grinder_burr_one_native_row(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert tuple(subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True
    ).splitlines()) == PIN
    prior._add_flare_models(monkeypatch)
    script, _, offline_blocks = scripted_llm
    prior.write_settings(**{
        "bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True,
        "llm_mode": "official", "llm_provider": "deepseek", "agent-credits-usd": 2.0,
        "bot-max-steps": 18, "agent-wall-time-min": 20 if MODE == "live" else 4,
        "memory-enabled": False, "proactive-memory": False, "proactive-skills": False,
        "proactive-review": False,
    })
    if OFFICIAL:
        monkeypatch.setenv("WAVESPEED_BASE_URL", "https://api.wavespeed.ai")
    fence = SupplierFence(
        OUT, wavespeed._base(), prior.EDIT, (RATIO,), SOURCE_SHA,
        live_credential() if OFFICIAL else None, lambda: prior.block_list(fence.chat),
        price_only=CANCEL,
    )
    fence.install(monkeypatch)
    original_quote, broadcast = LocalLlmProvider._quote_steps, bot_turns.broadcast
    quote_results, terminal, browser_runs = [], [], []

    async def capture_quote(provider, steps, *args, **kwargs):
        quote = await original_quote(provider, steps, *args, **kwargs)
        if quote is not None:
            quote_results.append((steps, quote))
        return quote

    def capture_done(event, payload):
        if event == "turn_done" and payload.get("chat_id") == fence.chat:
            terminal.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(LocalLlmProvider, "_quote_steps", capture_quote)
    monkeypatch.setattr(bot_turns, "broadcast", capture_done)
    receipt = {"pin": PIN, "mode": MODE, "source_file": SOURCE_BASENAME, "source_sha256": SOURCE_SHA,
               "ratio": RATIO, "browser_run_status": browser_runs, "terminal": terminal}
    async with async_playwright() as play:
        browser = await play.chromium.launch(executable_path="/usr/bin/chromium")
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")

        def observe_browser(response):
            if response.request.method == "POST" and urlsplit(response.url).path.endswith("/wavespeed/run"):
                browser_runs.append(response.status)

        page.on("response", observe_browser)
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
                "name": SOURCE_BASENAME, "mimeType": "image/png", "buffer": prior.SEED_BYTES,
            })
            await page.get_by_test_id("user-ref-chip").wait_for(timeout=15000)
            [source] = await prior.canvas_images(page)
            native = await page.request.get(urljoin(page.url, source["src"]))
            assert native.ok and await native.body() == prior.SEED_BYTES
            script.source = source["id"]
            initial = receipt["wallet_before_usd"] = await balance()
            composer = page.locator(".ca-composer__input")
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sent:
                await composer.press("Enter")
            response = await sent.value
            fence.chat = urlsplit(response.url).path.split("/")[-2]
            assert response.status == 200
            assert [ref["id"] for ref in response.request.post_data_json["refs"]] == [script.source]

            question = await prior.wait_dock(page, timeout=30000)
            answers = await prior.read_page(question)
            assert answers["block_count"] == 3 and answers["selected"] == [0, 0, 0]
            for index, pick in enumerate((0, 1, 1)):
                await prior.select_on_block(question, index, pick)
            await question.get_by_test_id("question-body").evaluate("el => { el.scrollTop = el.scrollHeight }")
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as answered:
                await question.get_by_role("button", name=re.compile("提交")).click()
            answer = await answered.value
            assert answer.status == 202 and answer.request.post_data_json == prior.FROZEN["answer"]
            receipt["answer"] = answer.request.post_data_json

            card = await prior.wait_card(page, fence.chat)
            [pending] = prior.pending_quote(fence.chat)
            [(steps, quote)] = quote_results
            [line] = quote.lines
            assert pending["price_state"] == "quote" and len(pending["lines"]) == 1
            assert line.source == "quote" and line.units == 1 and quote.currency in ("", "USD")
            assert await prior.canvas_images(page) == [source] and not fence.attempts and not fence.uploads
            fence.stage(pending["ask_id"], steps, quote.lines, script.source)
            receipt["quote"] = pending
            await card.screenshot(path=str(OUT / "01-one-row-native-quote.png"))
            if CANCEL:
                async with page.expect_response(lambda r: r.request.method == "POST" and
                                                r.url.endswith(f"/{pending['ask_id']}/answer")) as cancelled:
                    await card.get_by_test_id("chat-inline-confirm-cancel").click()
                response = await cancelled.value
                assert response.status == 202 and response.request.post_data_json.get("selected") == ["cancel"]
                assert await prior._wait(lambda: bool(terminal), timeout=30)
                assert terminal[-1]["run"]["stop"]["code"] == "user_stop:quote_declined"
                assert not browser_runs and not fence.attempts and not fence.uploads and not fence.tasks
            else:
                await fence.release(initial)
                receipt["start"] = await prior.confirm(page, card, pending["ask_id"])
                assert await prior._wait(lambda: bool(terminal), timeout=850 if MODE == "live" else 75)
                assert terminal[-1]["status"] == "done", terminal
                assert len(browser_runs) == len(fence.uploads) == len(fence.tasks) == 1
                assert fence.attempts == [RATIO] and script.closed == 1 and script.placed
                [shape_id] = script.placed["shapes"]
                [asset] = [row for row in await prior.canvas_images(page) if row["id"] != script.source]
                assert shape_id == asset["id"]
                output = await page.request.get(urljoin(page.url, asset["src"]))
                body = await output.body()
                task = fence.tasks[RATIO]
                original = fence.originals[task]
                assert output.ok and original["sha256"] == prior.sha256(body).hexdigest()
                if os.environ.get("KUROBREW_BURR_REPLAY_SOURCE"):
                    assert original["sha256"] == PAID_SHA
                with Image.open(io.BytesIO(body)) as image:
                    pixels = list(image.size)
                    assert pixels == asset["pixels"] and abs(pixels[0] / pixels[1] - 1) <= 0.015
                    suffix = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}[image.format]
                path = OUT / f"02-grinder-burr.{suffix}"
                with path.open("xb") as file:
                    file.write(body)
                original.update(pixels=pixels, native_file=path.name)
                generation = gen_ledger.run(task)
                [usage] = [row for row in ensure_run_store().list_usage_events(run_id=f"ws:{task}")
                           if row["kind"] == "paid_call" and row["tool"] == "image_edit"]
                assert generation["model"] == prior.EDIT and generation["status"] == "completed"
                assert generation["quoted_usd"] == usage["amount_usd"] == fence.total and usage["status"] == "done"
                fence.record("task_accounting", ratio=RATIO, task=task, application_quote_usd=fence.total,
                             generation_status=generation["status"], usage_status=usage["status"])
                await page.evaluate("() => { window.__caEditor.zoomToFit({animation:{duration:0}}) }")
                await page.screenshot(path=str(OUT / "03-two-canvas-images.png"), mask=[page.get_by_test_id("ws-balance")])
            assert len([x for x in prior.block_list(fence.chat) if x.get("kind") == "plan_quote"]) == 1
            final = receipt["wallet_after_usd"] = await balance()
            delta = receipt["wallet_delta_usd"] = round(initial - final, 8)
            assert abs(delta - (fence.total if MODE == "live" else 0)) <= 0.0001
            assert not offline_blocks
            assert len(mock_ws["submits"]) == (1 if MODE == "dry" else 0)
            receipt["verified"] = True
        finally:
            receipt.update({"attempts": fence.attempts, "tasks": fence.tasks, "uploads": len(fence.uploads),
                            "outputs": fence.originals, "confirmed_usd": fence.total})
            prior.save("evidence.json", receipt)
            await browser.close()
