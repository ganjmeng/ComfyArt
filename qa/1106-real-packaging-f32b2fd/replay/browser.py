"""Frozen #30 browser workflow with the same audit callbacks in dry and live modes."""

import asyncio
from contextlib import suppress
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import asdict
from io import BytesIO
import json
import math
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urljoin, urlsplit

import aiohttp
from PIL import Image
from playwright.async_api import Error as PlaywrightError, async_playwright
import pytest

from authority import Authority, LOCAL, QuoteRow, SECRET_NAMES, digest, portable, require, reviewed_anchor, save
import loopback_fixture as frozen
from intake import SERUM, plan_choices, require_product_copy
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from ComfyArt.api import bot_turns, gen_ledger, mcp_commands, provider_admin, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot import llm_call_guard
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_e2e_comment_edit import app_url as repository_app


BASE = Path(__file__).resolve().parent
OUT = Path(os.environ["PACKAGING_QA_OUT"])
LEDGER = Path(os.environ["PACKAGING_CASE_LEDGER"])
CASE = json.loads(Path(os.environ["PACKAGING_CASE"]).read_text())
PIN = json.loads(Path(os.environ["PACKAGING_QA_PINS"]).read_text())
UPLOADED_FILE = Path(os.environ["PACKAGING_QA_ARCHIVE_DIR"]) / CASE["input_file"]
MODE = os.environ["PACKAGING_LIVE_MODE"]
SKILL, MODEL = "product-to-packaging", CASE["model"]
GROUPS = tuple(tuple(r["role"] for r in q["rows"]) for q in CASE["quotes"])
ROLES = GROUPS[0] + GROUPS[1]
LABELS = {
    "outer-box": r"外盒|包装盒|纸盒|outer box|carton",
    "label": r"瓶标|标签|label", "inner-tray": r"内托|内衬|承托|开箱|inner tray|insert",
}
PRICE = "/api/v3/model/price"
UPLOAD = "/api/v3/media/upload/binary"
WAVE_META = {"/api/v3/models", "/api/v3/balance"}
DEEPSEEK_META = {"/models", "/v1/models"}
DEEPSEEK_CHAT = {"/chat/completions", "/v1/chat/completions"}


def wire_body(kwargs):
    data = kwargs.get("json", kwargs.get("data"))
    return data if isinstance(data, dict) else json.loads(data) if isinstance(data, (str, bytes)) else {}


def pixel_info(raw, want):
    with Image.open(BytesIO(raw)) as im:
        w, h = im.size
        a, b = [int(n) for n in want.split(":")]
        require(abs((w / h) / (a / b) - 1) <= 0.01, "Provider original is outside the approved aspect ratio")
        extension = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}.get(im.format)
        require(extension, "Provider output was not a supported raster image")
        return {"pixels": [w, h], "extension": extension}


def filename(src):
    url = urlsplit(src)
    require(not url.netloc and url.path in {"/api/view", "/view"}, "Expected a local canvas file")
    return parse_qs(url.query)["filename"][0]


async def wallet_snapshot():
    key, _ = wavespeed.key_source()
    try:
        return {"usd": await wavespeed.fetch_balance(key)}
    except wavespeed.WaveSpeedError as error:
        return {"usd": None, "status": error.status}


class Audit:
    def __init__(self, monkeypatch):
        self.chat = None
        limit = os.environ.get("PACKAGING_MEDIA_LIMIT_USD")
        limit = float(limit) if limit else None
        require(limit is None or math.isfinite(limit) and limit > 0, "Invalid operator media amount")
        self.authority = Authority(MODEL, ROLES, CASE["input_sha256"], LEDGER, self.approved, usd_limit=limit)
        self.quotes, self.receipts, self.prices, self.wire, self.terminal, self.llm = [], [], [], [], [], []
        self._observe(monkeypatch)

    def approved(self, ask_id):
        if not self.chat:
            return False
        state = bot_turns.ACTIVE_TURNS.get(self.chat)
        blocks = frozen.block_list(self.chat) + list(state.blocks if state else ())
        return any(b.get("ask_id") == ask_id and b.get("kind") == "plan_quote"
                   and b.get("status") == "answered" and b.get("selected") == ["start"] for b in blocks)

    def _observe(self, monkeypatch):
        auth = self.authority
        upload_scope = ContextVar("packaging_qa_upload", default=False)
        quote_scope = ContextVar("packaging_qa_quote", default=None)
        raw_request, raw_init = aiohttp.ClientSession._request, aiohttp.ClientSession.__init__
        read_original, upload_original = wavespeed._download, wavespeed._upload
        quote_original, route_original = LocalLlmProvider._quote_steps, canvas.quote_route
        tool_original, broadcast_original = LocalLlmProvider._mcp_call_tool, bot_turns.broadcast

        def trust_proxy(session, *args, **kw):
            kw.setdefault("trust_env", MODE == "live")
            return raw_init(session, *args, **kw)

        async def request(session, method, url, *args, **kw):
            verb, endpoint = method.upper(), str(url)
            parsed = urlsplit(endpoint)
            host, path = parsed.hostname, parsed.path
            wave = urlsplit(wavespeed._base())
            is_wave = (parsed.scheme, parsed.netloc) == (wave.scheme, wave.netloc)
            kw["allow_redirects"] = False
            if endpoint in auth.outputs and verb == "GET":
                headers = {str(k).lower() for k in session.headers} | {str(k).lower() for k in (kw.get("headers") or {})}
                require(not headers.intersection({"authorization", "cookie"}), "Provider authorization cannot go to the output CDN")
                response = await raw_request(session, method, url, *args, **kw)
                if 200 <= response.status < 300:
                    role = auth.outputs[endpoint]
                    raw = await response.read()
                    info = pixel_info(raw, "3:4" if role == ROLES[0] else "4:3")
                    original = OUT / f"{role}-original.{info['extension']}"
                    with original.open("xb") as stream:
                        stream.write(raw)
                    auth.originals[role] = {**info, "file": original.name, "sha256": digest(raw), "bytes": len(raw)}
                return response
            if host in LOCAL and not (MODE == "dry" and is_wave):
                return await raw_request(session, method, url, *args, **kw)
            if host == "api.deepseek.com" and parsed.scheme == "https":
                require((verb == "GET" and path in DEEPSEEK_META) or (verb == "POST" and path in DEEPSEEK_CHAT),
                        "Unexpected DeepSeek endpoint")
                if verb == "POST":
                    require(wire_body(kw).get("model") == "deepseek-flash", "Unexpected planning model")
                response = await raw_request(session, method, url, *args, **kw)
                if verb == "POST" and 200 <= response.status < 300 and "json" in response.content_type:
                    payload = await response.json(content_type=None)
                    self.llm.append({"id": payload.get("id"), "usage": payload.get("usage"), "http": response.status})
                return response
            if MODE == "dry" and host == "llm.wavespeed.ai" and verb == "GET" and path == "/v1/models":
                return await raw_request(session, method, url, *args, **kw)
            require(is_wave, "Unexpected non-local provider destination")
            if verb == "GET" and path in WAVE_META:
                return await raw_request(session, method, url, *args, **kw)
            match = re.fullmatch(r"/api/v3/predictions/([A-Za-z0-9_-]+)/result", path)
            if verb == "GET" and match:
                require(match[1] in auth.tasks.values(), "Poll did not name an accepted task")
                response = await raw_request(session, method, url, *args, **kw)
                if 200 <= response.status < 300:
                    data = (await response.json(content_type=None)).get("data") or {}
                    require(data.get("id") == match[1], "Polling receipt changed the requested task ID")
                    self.wire.append({"kind": "poll", "data": data, "http": response.status})
                return response
            if verb == "POST" and path == PRICE:
                body = wire_body(kw)
                require(body.get("model_id") == MODEL, "Price did not name the frozen edit route")
                response = await raw_request(session, method, url, *args, **kw)
                if 200 <= response.status < 300:
                    self.prices.append({"input": body.get("input"), "reply": await response.json(content_type=None)})
                return response
            if verb == "POST" and path == UPLOAD:
                require(upload_scope.get(), "Binary upload did not follow verified reference admission")
                return await raw_request(session, method, url, *args, **kw)
            require(verb == "POST" and path == f"/api/v3/{MODEL}", "Unexpected WaveSpeed endpoint")
            role = auth.authorize_submit(MODEL, wire_body(kw))
            response = await raw_request(session, method, url, *args, **kw)
            data = (await response.json(content_type=None)).get("data") if 200 <= response.status < 300 else None
            self.wire.append({"kind": "submit", "role": role, "http": response.status, "data": data})
            if data and data.get("id"):
                auth.accepted(role, data["id"])
            return response

        async def upload(session, path, data=None, name=None):
            file_hash = digest(data if data is not None else Path(path).read_bytes())
            auth.check_upload(file_hash)
            token = upload_scope.set(True)
            try:
                url = await upload_original(session, path, data, name)
            finally:
                upload_scope.reset(token)
            auth.record_upload(url, file_hash)
            return url

        async def download(_session, task, index, url):
            role = auth.allow_output(task, index, url, dry=MODE == "dry")
            async with aiohttp.ClientSession() as cdn:
                file = await read_original(cdn, task, index, url)
            import folder_paths
            placed = Path(folder_paths.get_output_directory()) / file["subfolder"] / file["filename"]
            require(digest(placed.read_bytes()) == auth.originals[role]["sha256"], "Canvas file differs from provider original")
            auth.originals[role]["canvas_filename"] = file["filename"]
            return file

        def route(action, args, *xs, **kw):
            result = route_original(action, args, *xs, **kw)
            current = quote_scope.get()
            if current is not None:
                current.append({"action": action, "arguments": deepcopy(args), "routed": deepcopy(result)})
            return result

        async def quote(provider, steps, lang, *args, **kw):
            routes = []
            token = quote_scope.set(routes)
            try:
                result = await quote_original(provider, steps, lang, *args, **kw)
            finally:
                quote_scope.reset(token)
            if result is not None:
                self.quotes.append({
                    "routes": routes, "currency": result.currency, "total": result.total,
                    "lines": [{"text": ln.text, "units": ln.units,
                               "source": ln.source, "usd": ln.amount} for ln in result.lines],
                })
            return result

        async def tool(provider, session, endpoint, name, args):
            result = await tool_original(provider, session, endpoint, name, args)
            if name.rsplit("__", 1)[-1] == "wait_generation":
                try:
                    data = json.loads(result[0])
                except (ValueError, TypeError):
                    data = {}
                self.receipts.extend(data.get("results") or [])
            return result

        def broadcast(event, payload):
            if event == "turn_done" and payload.get("chat_id") == self.chat:
                self.terminal.append(payload.copy())
            return broadcast_original(event, payload)

        monkeypatch.setattr(aiohttp.ClientSession, "__init__", trust_proxy)
        monkeypatch.setattr(aiohttp.ClientSession, "_request", request)
        monkeypatch.setattr(wavespeed, "_upload", upload)
        monkeypatch.setattr(wavespeed, "_download", download)
        monkeypatch.setattr(canvas, "quote_route", route)
        monkeypatch.setattr(LocalLlmProvider, "_quote_steps", quote)
        monkeypatch.setattr(LocalLlmProvider, "_mcp_call_tool", tool)
        monkeypatch.setattr(bot_turns, "broadcast", broadcast)

    async def bind_shape(self, page, role, *, timeout=30):
        auth = self.authority
        if role in auth.placements:
            return
        for _ in range(timeout * 4):
            cs = auth.originals.get(role, {}).get("canvas_filename")
            receipt = next((row for row in self.receipts if row.get("placed") is True
                            and row.get("generation_succeeded") is True
                            and cs and cs in [filename(url) for url in row.get("urls") or []]), None)
            if receipt is not None:
                [shape] = receipt["shapes"]
                images = await frozen.canvas_images(page)
                item = next((i for i in images if i["id"] == shape), None)
                if item is not None:
                    require(filename(item["src"]) == cs, "Wait shape differs from the accepted task output")
                    response = await page.request.get(urljoin(page.url, item["src"]))
                    require(response.ok, "Could not download the placed canvas image")
                    auth.placed(role, shape, digest(await response.body()))
                    return
            await asyncio.sleep(.25)
        raise AssertionError(f"Wait and canvas did not bind an output for {role}")

    def prepare(self, stage, block):
        quote = self.quotes[stage]
        want = GROUPS[stage]
        auth = self.authority
        require(len(quote["routes"]) == len(quote["lines"]) == len(block["lines"]) == len(want)
                and quote["currency"] == "USD" and block["price_state"] == "quote",
                "Expected one official quote for this frozen stage")
        rows = []
        for role, route, line in zip(want, quote["routes"], quote["lines"], strict=True):
            args, (model, inputs) = route["arguments"], route["routed"]
            shows = inputs["prompt"].partition("\nThis image shows: ")[2]
            role_matches = not stage or re.search(LABELS[role], line["text"] + " " + shows, re.I)
            require(route["action"] == "generate_image" and args["skill"] == SKILL and model == MODEL
                    and line["source"] == "quote" and line["units"] == 1 and role_matches
                    and inputs.get("image_index") == ROLES.index(role) + 1
                    and inputs.get("image_role") == ("extension" if stage else "anchor") and inputs.get("resolution") == "2k"
                    and len(inputs.get("images") or []) == stage + 1,
                    "Quote row differs from the frozen role, provider, price or resolution")
            if MODE == "live" and stage == 0:
                require_product_copy(inputs["prompt"])
            amounts = [
                wavespeed._official_price_amount(price["reply"]) for price in self.prices
                if price["input"].get("aspect_ratio") == inputs["ratio"] and price["input"].get("resolution") == "2k"
                and len(price["input"].get("images") or []) == stage + 1
            ]
            require(any(amount is not None and math.isclose(amount, line["usd"], abs_tol=1e-8) for amount in amounts),
                    "Visible quote row did not match an observed official price for its provider inputs")
            rows.append(QuoteRow(role, inputs["ratio"], inputs["prompt"], tuple(args["refs"]), line["usd"]))
        auth.prepare(block["ask_id"], rows)


@pytest.fixture
async def real_host(monkeypatch, fresh_user_dir):
    from server import PromptServer
    async for url in repository_app.__wrapped__(None, monkeypatch):
        monkeypatch.setattr(PromptServer.instance, "port", urlsplit(url).port)
        yield url


@pytest.fixture(autouse=True)
def dry_script(monkeypatch):
    if MODE == "dry":
        import replay as original
        observed_name = {"observed": "observed-aqua-0.json", "observed-aqua-1": "observed-aqua-1.json"}.get(
            os.environ.get("PACKAGING_DRY_CARD"))
        if observed_name:
            observed = json.loads((BASE / observed_name).read_text())
            product_id, palette_id, scope_id = [q["id"] for q in observed]

            class ObservedCard(original.Packaging):
                extension_labels = ()

                def call(self, name, arguments):
                    if name == "ask_user":
                        arguments = {"questions": deepcopy(observed), "allow_skip": True}
                    return super().call(name, arguments)

                def arguments(self, index):
                    args = super().arguments(index)
                    if index and self.extension_labels:
                        args["prompt"] = f"{self.extension_labels[index - 1]}\n{args['prompt']}"
                    return args

                def quote(self, indices):
                    if not self.extension_labels or indices == [0]:
                        return super().quote(indices)
                    return self.call("quote_plan", {"steps": [
                        {"text": self.extension_labels[index - 1], "tool": "generate_image",
                         "arguments": self.arguments(index)}
                        for index in indices
                    ]})

                def respond(self, messages):
                    if self.phase == "generate_extensions" and not self.extension_labels:
                        refusal = None
                        with suppress(AssertionError):
                            refusal = frozen._last_tool_json(messages, "expected_rows")
                        if refusal and refusal.get("kind") == "confirmedIntakeRefused":
                            names = refusal["expected_rows"]
                            assert len(names) == 3
                            self.extension_labels = tuple(names)
                            return self.quote([1, 2, 3])
                    if self.phase != "answer":
                        return super().respond(messages)
                    received = frozen._last_tool_json(messages, "answers")["answers"]
                    assert received[product_id]["selected"] == [] and received[product_id]["other_text"] == SERUM
                    assert received[palette_id]["selected"] == ["A"] and received[scope_id]["selected"] == list("ABCD")
                    self.answer = received
                    self.phase = "quote_anchor"
                    return self.plan(0)

            script = ObservedCard
        else:
            script = original.Packaging
        monkeypatch.setattr(frozen, "Script", script, raising=False)
        monkeypatch.setattr(frozen, "mounted_result", original.mounted_result, raising=False)


async def answer_intake(page, chat, card, data):
    snapshot = await frozen.read_page(card)
    data["ask"] = snapshot
    await card.screenshot(path=str(OUT / "01-question.png"))
    require(snapshot["block_count"] == 3 and snapshot["selected"] == [0, 0, 0],
            "Expected one three-question, unselected intake")
    pending = [b for b in frozen.block_list(chat) if b.get("kind") == "question" and b.get("status") == "pending"]
    require(len(pending) == 1, "Native pending inquiry was missing or ambiguous")
    selections = plan_choices(pending[0]["questions"], snapshot["labels"])
    data["semantic_selections"] = [asdict(pick) for pick in selections]
    expected = {pick.question_id: pick.payload() for pick in selections}
    historical = {key: {"selected": value["selected"], "other_text": ""} for key, value in CASE["answers"].items()}
    data["inquiry_parity"] = {"lovart_letters": "A/A/A", "same_ask_ids_and_selections": expected == historical,
                              "validated_concepts": ["30ml skincare Serum", "warm ivory and amber brown", "anchor, outer box, label, inner tray"]}
    for pick in selections:
        if pick.other:
            other = card.locator(".ca-q__block").nth(pick.index).locator("input.ca-q__input")
            require(await other.count() == 1 and await other.is_enabled(),
                    "Native card offers no enabled custom input for the exact fallback")
            await other.fill(pick.other)
        for position in pick.positions:
            await frozen.select_on_block(card, pick.index, position)
    await card.get_by_test_id("question-body").evaluate("el => { el.scrollTop = el.scrollHeight }")
    await card.screenshot(path=str(OUT / "01-question-answered.png"))
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/answer")) as selecting:
        await card.get_by_role("button", name=re.compile("提交")).click()
    selected = await selecting.value
    data["answer"] = selected.request.post_data_json
    answers = {key: {"selected": item.get("selected", []), "other_text": item.get("other_text", "")}
               for key, item in data["answer"]["answers"].items()}
    require(selected.status == 202 and answers == expected, "The browser answer differs from the validated semantic choices")


async def workflow(app_url, ws_forward, monkeypatch):
    require(subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
            == [PIN[k] for k in ("head", "tree", "dist")], "Source, tree or front-end artifact differs from the approved pin")
    raw = UPLOADED_FILE.read_bytes()
    require(digest(raw) == CASE["input_sha256"], "Wrong original product artifact")
    settings = {"bot-provider": "local-llm", "enable-bot": True, "enable-mcp": True, "llm_mode": "official",
                "llm_provider": "deepseek", "bot-max-steps": 38, "agent-wall-time-min": 24,
                "agent-budget-loop": True, "memory-enabled": False, "proactive-memory": False,
                "proactive-skills": False, "proactive-review": False}
    if os.environ.get("PACKAGING_RUN_BUDGET_USD"):
        settings["agent-credits-usd"] = float(os.environ["PACKAGING_RUN_BUDGET_USD"])
    frozen.write_settings(**settings)
    require(provider_admin.llm_route().get("adapter") == "deepseek_official", "Official planning route is not installed")
    audit = Audit(monkeypatch)
    auth = audit.authority
    case_id = os.environ.get("PACKAGING_CASE_ID", "dry")
    data = {"pin": PIN, "case": CASE["user_text"], "case_id": case_id, "mode": MODE, "starts": [], "quote_cards": []}
    save(LEDGER / "case.json", {"pin": PIN, "mode": MODE, "case_id": case_id, "original": CASE["input_sha256"]}, create=True)
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path="/usr/bin/chromium")
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await ctx.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await ctx.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        try:
            await page.goto(app_url)
            await page.get_by_test_id("rail-skills").click()
            tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL}"]')
            await tile.scroll_into_view_if_needed()
            await tile.hover()
            await tile.get_by_test_id("skills-card-try").click()
            await page.get_by_test_id("composer-skill-chip").wait_for(timeout=15000)
            require(not await page.locator(f'[data-testid="skill-run-dialog"][data-skill="{SKILL}"]').count(),
                    "The plaza did not open the native composer")
            await frozen._bind_open_project(page)
            monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(UPLOADED_FILE))
            await page.locator('.ca-composer__chips [data-testid="user-ref-chip"]').wait_for(timeout=15000)
            [product] = await frozen.canvas_images(page)
            source = await page.request.get(urljoin(page.url, product["src"]))
            require(source.ok and await source.body() == raw, "Native upload lost original product bytes")
            auth.set_product(product["id"], digest(raw))
            composer = page.locator(".ca-composer__input")
            await composer.fill(CASE["user_text"])
            data["provider_wallet_before_run"] = await wallet_snapshot()
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as sending:
                await composer.press("Enter")
            sent = await sending.value
            audit.chat = urlsplit(sent.url).path.split("/")[-2]
            data["send"] = sent.request.post_data_json
            require(sent.status == 200 and data["send"]["text"] == CASE["user_text"]
                    and [r["id"] for r in data["send"]["refs"]] == [product["id"]], "Brief or initial reference changed")

            ask = await frozen.wait_dock(page, timeout=120000)
            require(not audit.prices and not auth.uploads and not auth.tasks, "Intake made an early supplier request")
            await answer_intake(page, audit.chat, ask, data)

            first = None
            for stage in (0, 1):
                if stage:
                    await audit.bind_shape(page, ROLES[0], timeout=1200 if MODE == "live" else 45)
                assert await frozen._wait(lambda: [q for q in frozen.pending_quote(audit.chat) if q["ask_id"] != first],
                                          timeout=120 if MODE == "live" else 25)
                [block] = [q for q in frozen.pending_quote(audit.chat) if q["ask_id"] != first]
                quote = page.get_by_test_id("chat-inline-planquote")
                await quote.wait_for(timeout=15000)
                await quote.screenshot(path=str(OUT / f"0{stage + 2}-quote.png"))
                if stage:
                    await page.screenshot(path=str(OUT / "03-anchor-and-quote.png"))
                visible = await quote.locator(".ca-keys__row:not(.ca-plan__head)").evaluate_all(
                    """rows => rows.map(row => ({text: row.querySelector('.ca-lib__name').textContent.trim(),
                    price: row.querySelector('.ca-panel__val').textContent.trim()}))""")
                total = await quote.locator(".ca-plan__head .ca-panel__val").text_content()
                data["quote_cards"].append({"ask_id": block["ask_id"], "roles": GROUPS[stage],
                                            "visible_rows": visible, "visible_total": total})
                require(len(auth.tasks) == stage and len(audit.quotes) == stage + 1,
                        "Unexpected number of quotes or early provider tasks")
                try:
                    require(visible == [{key: row[key] for key in ("text", "price")} for row in block["lines"]]
                            and total == block["total"], "Visible price rows differ from the pending native quote")
                    audit.prepare(stage, block)
                    if MODE == "live" and stage:
                        placement = auth.placements[ROLES[0]]
                        review_file = OUT / "anchor-visual-decision.json"
                        save(OUT / "anchor-visual-request.json", {
                            **placement, "file": auth.originals[ROLES[0]]["file"],
                        }, create=True)
                        require(await frozen._wait(review_file.exists, timeout=150),
                                "Anchor visual review did not finish before continuation")
                        data["anchor_visual_review"] = reviewed_anchor(
                            json.loads(review_file.read_text()), placement["sha256"])
                except Exception:
                    await quote.get_by_test_id("chat-inline-confirm-cancel").click()
                    raise
                data["starts"].append(await frozen.confirm(page, quote, block["ask_id"]))
                first = block["ask_id"]

            assert await frozen._wait(lambda: audit.terminal, timeout=2000 if MODE == "live" else 45)
            for role in ROLES:
                await audit.bind_shape(page, role)
            require(audit.terminal[-1].get("status") == "done" and len(auth.tasks) == len(ROLES)
                    and len(auth.placements) == len(ROLES), "Four independently approved pieces did not complete")
            require(len([r for r in frozen.block_list(audit.chat) if r.get("type") == "ask"]) == 3,
                    "Expected one intake card and exactly two confirmation cards")
            await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}) }")
            await page.screenshot(path=str(OUT / "04-final-canvas.png"))
            data["passed"] = True
        finally:
            if not data.get("passed"):
                with suppress(PlaywrightError):
                    await page.screenshot(path=str(OUT / "diagnostic.png"), timeout=5000)
            data["provider_wallet_after_run"] = await wallet_snapshot()
            data.update(quotes=audit.quotes, prices=audit.prices, tasks=auth.tasks, placements=auth.placements,
                        original_outputs=auth.originals, input_upload_hashes=list(auth.uploads.values()),
                        wave_ledger={role: gen_ledger.run(task) for role, task in auth.tasks.items()},
                        wave_failures=gen_ledger.failures(), wire=audit.wire, wait_receipts=audit.receipts,
                        terminal=audit.terminal, planner_http=audit.llm, planner_ledger=llm_call_guard.calls(),
                        transcript=frozen.block_list(audit.chat) if audit.chat else [])
            save(OUT / "evidence.json", data)
            await browser.close()


async def test_packaging_dry(local_app, scripted_llm, ws_forward, monkeypatch):
    require(MODE == "dry" and bool(os.environ.get("LD_PRELOAD"))
            and urlsplit(wavespeed._base()).hostname in LOCAL
            and os.environ.get("WAVESPEED_API_KEY") == "mock-not-a-real-key"
            and not any(os.environ.get(k) for k in SECRET_NAMES[2:])
            and os.environ.get("DEEPSEEK_API_KEY") == "mock-offline-not-a-key", "Dry mode must have no real keys")
    await workflow(local_app, ws_forward, monkeypatch)
    assert not scripted_llm[2], "Unexpected network attempt in dry mode"


async def test_packaging_live(real_host, ws_forward, monkeypatch):
    require(MODE == "live" and os.environ.get("PACKAGING_LIVE_AUTHORIZED") == "yes"
            and all(os.environ.get(k) for k in SECRET_NAMES[:2])
            and wavespeed._base() == "https://api.wavespeed.ai", "Live authority and official routes are required")
    await workflow(real_host, ws_forward, monkeypatch)
