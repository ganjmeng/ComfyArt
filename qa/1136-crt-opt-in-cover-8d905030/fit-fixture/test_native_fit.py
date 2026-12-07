"""Native one-still acceptance for a no-upload, parameterized case."""
import asyncio
from io import BytesIO
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace
import re
import sys
from urllib.parse import urljoin, urlsplit

import aiohttp

from PIL import Image, ImageDraw
from playwright.async_api import async_playwright
import pytest

import single_still as supplier
import replay as shared
from ask_card_pages import is_submit_label, read_page, wait_dock
from ComfyArt.api import bot_turns, mcp_commands, provider_admin, wavespeed
from ComfyArt.api.image_delivery import RATIO_COVER
from test_a_class_fullapp_e2e_911 import _all_ids, _bind_open_project, _calls, _reply, local_agent
from test_e2e_comment_edit import app_url, mock_ws
from test_skill_e2e_portrait_studio import ws_forward
from replay import real_host

ROOT = Path(os.environ["CRT_ARCHIVE"])
CASE = json.loads((ROOT / "CASE.json").read_text())
COMBINED_PIN = json.loads(Path(os.environ["CRT_COMBINED_PIN"]).read_text())
HISTORICAL_PIN = {name: CASE[name] for name in ("head", "tree", "dist")}
OUT = shared.OUT
SPEC = CASE["output"]
ROUTES = SPEC["routes"]
LOCK = tuple(SPEC["pixels"])
QUESTIONS = CASE["questions"]
ATTEMPTED = ROOT / "media-attempted.json"
UNSET_REFS = ("image", "images", "refs", "base", "reference_images", "video", "mask", "mask_image")


@pytest.fixture
def pins(monkeypatch):
    monkeypatch.setattr(shared, "CASE", COMBINED_PIN)
    actual = shared.check_pins()
    original = Path(os.environ["CRT_LOVART_ORIGINAL"]).read_bytes()
    assert shared.digest(original) == CASE["lovart"]["sha256"]
    with Image.open(BytesIO(original)) as img:
        assert {"pixels": list(img.size), "format": img.format, "dpi": img.info.get("dpi")} == {
            key: CASE["lovart"][key] for key in ("pixels", "format", "dpi")
        }
    return actual


def prompt_digest(prompt):
    assert isinstance(prompt, str) and all(re.search(expr, prompt, re.I | re.S) for expr in SPEC["prompt_checks"]), (
        "The prompt must carry every frozen brand and interface requirement."
    )
    return shared.digest(prompt.encode())


def wire_guard(model, body, approved):
    assert model == approved["model"] and model in ROUTES
    tier = approved["price_input"]
    assert tier == ROUTES[model]["price_input"] and set(body) == set(tier) | {"prompt"}
    assert all(body[key] == value for key, value in tier.items())
    assert prompt_digest(body.get("prompt")) == approved["prompt_sha256"]


def validate_quote(observed, pending, price_receipts):
    [step], [row], [authority] = observed["steps"], observed["rows"], observed["authority"]
    model, price = row["model"], row["usd"]
    assert model in ROUTES and model == authority["model"]
    assert step["tool"] == "generate_image" and row["role"] == "still"
    assert row["price_source"] == authority["source"] == observed["state"] == pending["price_state"] == "quote"
    assert row["units"] == 1 and not row["unpriced"] and observed["currency"] == "USD"
    assert type(price) in (float, int) and math.isfinite(price) and 0 < price == observed["total_usd"] == authority["usd"]
    [pending_line] = pending["lines"]
    assert pending_line["source"] == "quote" and pending_line["text"] == row["text"]
    args = step["arguments"]
    assert args.get("ratio", args.get("aspect_ratio")) == SPEC["ratio"]
    assert (args.get("width"), args.get("height")) == LOCK
    assert args.get("count", 1) == 1 and not any(args.get(key) for key in UNSET_REFS)
    tier = ROUTES[model]["price_input"]
    assert any(record["model"] == model and record["input"] == tier
               and record["amount_usd"] == price and record["http"] == 200 for record in price_receipts)
    return {"model": model, "price_input": tier, "units": 1, "usd": price, "prompt_sha256": prompt_digest(args["prompt"])}


def topic(prompt, labels):
    candidates = {role for role, spec in QUESTIONS.items() if re.search(spec["topic"], prompt, re.I)}
    if len(candidates) != 1:
        choices = {role for role, spec in QUESTIONS.items()
                   if any(re.search(spec["choice"], label, re.I) for label in labels)}
        candidates = candidates & choices if candidates else choices
    assert len(candidates) == 1, f"Unclear frozen intake role: {prompt!r}"
    return candidates.pop()


async def open_skill(p, host, ws_forward, monkeypatch):
    browser = await p.chromium.launch(executable_path="/usr/bin/chromium")
    try:
        context = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="zh-CN")
        await context.route(re.compile(r"^https?://(?!127\.0\.0\.1(:|/))"), lambda route: route.abort())
        await context.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
        page = await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await page.goto(host + "?view=skills")
        tile = page.locator(f'[data-testid="skills-wall-card"][data-skill="{CASE["skill"]}"]')
        await tile.scroll_into_view_if_needed()
        await tile.click()
        chip = page.get_by_test_id("composer-skill-chip")
        await chip.wait_for(timeout=20000)
        assert CASE["chip"] in await chip.inner_text()
        assert not await page.get_by_test_id("skill-run-dialog").count()
        await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for(timeout=20000)
        await _bind_open_project(page)
        monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
        return browser, page
    except BaseException:
        await browser.close()
        raise


async def send_brief(page):
    composer = page.locator(".ca-composer__input")
    await composer.fill(CASE["BRIEF"])
    async with page.expect_response(lambda r: r.request.method == "POST" and urlsplit(r.url).path.endswith("/send")) as req:
        await composer.press("Enter")
    res = await req.value
    body = res.request.post_data_json
    assert res.status == 200 and body["text"] == CASE["BRIEF"] and not body.get("refs")
    return urlsplit(res.url).path.split("/")[-2]


async def answer_intake(page, chat):
    dock = await wait_dock(page, timeout=120000)
    snapshot = await read_page(dock)
    [ask] = [item for item in shared.asks(chat) if item.get("kind") == "question" and item.get("status") == "pending"]
    wire_questions = ask["questions"]
    rendered_prompts = await dock.locator(".ca-q__prompt").evaluate_all("""nodes => nodes.map(node => {
      const prompt = node.cloneNode(true);
      prompt.querySelector('.ca-q__hint')?.remove();
      return prompt.textContent.trim();
    })""")
    assert [item["prompt"].strip() for item in wire_questions] == rendered_prompts
    assert snapshot["block_count"] == len(QUESTIONS) and all(snapshot["placeholders"])
    assert snapshot["selected"] == [0] * len(QUESTIONS)
    assert snapshot["scroll_card"] is not None and not await dock.locator(".ca-q__rec").count()
    await dock.screenshot(path=OUT / "question.png")
    selected = {}
    expected = {}
    for index, question in enumerate(snapshot["prompts"]):
        labels = snapshot["labels"][index]
        role = topic(question, labels)
        assert role not in selected
        spec = QUESTIONS[role]
        block = dock.locator(".ca-q__block").nth(index)
        await block.evaluate("el => el.scrollIntoView({block:'nearest'})")
        options = block.locator("button.ca-q__opt")
        matches = [n for n, label in enumerate(labels[:await options.count()]) if re.search(spec["choice"], label, re.I)]
        wire_question = wire_questions[index]
        if len(matches) == 1:
            pick = matches[0]
            await options.nth(pick).click()
            selected[role] = {"option": labels[pick]}
            [wire_option] = [option for option in wire_question["options"] if option["label"] == labels[pick]]
            expected[wire_question["id"]] = {"selected": [wire_option["id"]]}
        else:
            await block.locator("input.ca-q__input").fill(spec["answer"])
            selected[role] = {"other_text": spec["answer"]}
            expected[wire_question["id"]] = {"selected": [], "other_text": spec["answer"]}
    blocks = dock.locator(".ca-q__block")
    for index in range(len(QUESTIONS)):
        await blocks.nth(index).locator(".ca-q__opt[data-on]").wait_for(timeout=5000)
    await dock.screenshot(path=OUT / "question-answered.png")

    # As in answer_scroll_card, reveal the footer by scrolling question-body.
    # Wait on native Submit by name, since the generic footer button can
    # change from Next to Submit between checking its label and clicking it.
    body = dock.get_by_test_id("question-body")
    before_reveal = await dock.locator(".ca-q__submit").inner_text()
    await body.evaluate("el => el.scrollTo({top: el.scrollHeight, behavior:'instant'})")
    submit = dock.get_by_role("button", name=re.compile(r"提交|submit", re.I))
    await submit.wait_for(timeout=5000)
    final_label = await submit.inner_text()
    assert is_submit_label(final_label) and await submit.is_enabled()
    assert await dock.get_attribute("data-scroll-card") is not None and await blocks.count() == len(QUESTIONS)

    def submits_this_ask(response):
        return response.request.method == "POST" and urlsplit(response.url).path.endswith(f"/asks/{ask['ask_id']}/answer")

    async with page.expect_response(submits_this_ask) as answered:
        await submit.click()
    res = await answered.value
    payload = res.request.post_data_json
    assert res.status == 202 and payload["answers"] == expected
    return {"topics": selected, "native_answer": payload, "http": res.status, "initial": snapshot,
            "scroll_submit": {"before": before_reveal, "submit": final_label}}


async def native_quote(page, chat):
    card = page.get_by_test_id("chat-inline-planquote")
    await card.wait_for(timeout=130000)
    rows = await card.locator(".ca-keys__row:not(.ca-plan__head)").all_inner_texts()
    assert len(rows) == 1
    [quote] = [ask for ask in shared.asks(chat) if ask.get("kind") == "plan_quote" and ask.get("status") == "pending"]
    assert len(quote["lines"]) == 1
    await card.screenshot(path=OUT / "quote.png")
    return card, quote, rows


async def start_native(page, card, quote):
    async with page.expect_response(lambda r: r.request.method == "POST"
            and urlsplit(r.url).path.endswith(f"/{quote['ask_id']}/answer")) as started:
        await card.get_by_test_id("chat-inline-confirm-ok").click()
    res = await started.value
    assert res.status == 202 and res.request.post_data_json["selected"] == ["start"]
    return {"http": res.status, "ask_id": quote["ask_id"]}


def existing_start(chat, ask_id):
    return any(a.get("ask_id") == ask_id and a.get("status") == "answered" and a.get("selected") == ["start"]
               for a in shared.asks(chat))


async def canvas_image(page, host):
    await page.wait_for_function("() => window.__caEditor.getCurrentPageShapes().some(s=>s.type==='image')", timeout=170000)
    [shape] = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').map(s=>{
      const a=window.__caEditor.getAsset(s.props.assetId);
      return {shape:s.id, asset:a?.id, src:a?.props.src, width:a?.props.w, height:a?.props.h};
    })""")
    asset_path = shared.output_path(shape)
    parsed_asset = urlsplit(asset_path)
    assert not parsed_asset.netloc and parsed_asset.path == "/api/view"
    result = await page.request.get(urljoin(host, asset_path), max_redirects=0)
    assert result.ok
    raw = await result.body()
    assert (shape["width"], shape["height"]) == image_evidence(raw)["pixels"]
    await page.evaluate("() => { window.__caEditor.selectNone(); window.__caEditor.zoomToFit({animation:{duration:0}}); }")
    await page.screenshot(path=OUT / "canvas.png", mask=[page.get_by_test_id("ws-balance")], mask_color="#fff")
    (OUT / "canvas-delivered.png").write_bytes(raw)
    return shape, raw


def image_evidence(raw):
    with Image.open(BytesIO(raw)) as img:
        img.load()
        return {"pixels": img.size, "format": img.format, "sha256": shared.digest(raw), "bytes": len(raw)}


def normalized_landing(raw, delivered, shape):
    original, canvas = image_evidence(raw), image_evidence(delivered)
    return {"shape": shape, "provider_original": original, "canvas": canvas,
            "byte_identical": original["sha256"] == canvas["sha256"],
            "provider_exact_target": original["pixels"] == LOCK,
            "canvas_exact_target": canvas["pixels"] == LOCK}


@pytest.mark.parametrize("expected_model", ROUTES, ids=[route["label"] for route in ROUTES.values()])
async def test_native_dry(pins, app_url, mock_ws, local_agent, ws_forward, monkeypatch, expected_model):
    image = Image.new("RGB", LOCK, (24, 40, 25))
    ImageDraw.Draw(image).text((100, 100), "OFFLINE LOOPBACK PLACEHOLDER", fill="white")
    content = BytesIO()
    image.save(content, "PNG")
    await replay_loopback(
        pins, app_url, mock_ws, local_agent, ws_forward, monkeypatch,
        expected_model, CASE["fixture"]["prompts"][expected_model], content.getvalue(), LOCK,
    )


async def test_native_paid_replay(pins, app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    assert os.environ.get("STILL_OFFLINE_CASE") == "replay"
    archived = json.loads((ROOT / "PAID_REPLAY.json").read_text())
    source = json.loads((ROOT / archived["source_receipt"]).read_text())
    model = archived["model"]
    assert source["pin"] == HISTORICAL_PIN and source["model"] == model
    assert source["provider_tasks"] == {"still": archived["provider_task"]}
    [prepared] = source["quotes"]
    [step] = prepared["steps"]
    prompt = step["arguments"]["prompt"]
    assert prompt_digest(prompt) == archived["prompt_sha256"]
    original = (ROOT / archived["provider_original"]).read_bytes()
    media = {**archived["media"], "pixels": tuple(archived["media"]["pixels"])}
    assert image_evidence(original) == media
    assert media["pixels"] != LOCK and source["landing"]["byte_identical"] and source["landing"]["canvas"]["sha256"] == media["sha256"]
    await replay_loopback(
        pins, app_url, mock_ws, local_agent, ws_forward, monkeypatch,
        model, prompt, original, media["pixels"], source_artifact=archived,
    )


async def replay_loopback(pins, app_url, mock_ws, local_agent, ws_forward, monkeypatch,
                          expected_model, prompt, original, expected_pixels, *, source_artifact=None):
    assert shared.MODE == "dry" and not any(shared.SECRETS)
    expected_route = ROUTES[expected_model]
    route_out = OUT / expected_route["label"]
    route_out.mkdir()
    monkeypatch.setattr(sys.modules[__name__], "OUT", route_out)
    monkeypatch.setattr(shared, "OUT", route_out)
    import test_e2e_comment_edit as fixture
    provider_catalog = [row for row in fixture.MODELS if row["model_id"] not in ROUTES]
    monkeypatch.setattr(fixture, "MODELS", provider_catalog + [fixture.FIXTURE[model] for model in ROUTES])
    monkeypatch.setattr(fixture, "RESULT", original)
    mock_ws["price"].update({model: route["observed_quote_usd"] for model, route in ROUTES.items()})
    args = {"skill": CASE["skill"], "prompt": prompt, "ratio": SPEC["ratio"], "count": 1}

    terminal = []
    delivery_audits = []
    broadcast = bot_turns.broadcast
    audit_locked_files = wavespeed._audit_locked_files

    def observe_terminal(event, payload):
        if event == "turn_done":
            terminal.append(payload.copy())
        return broadcast(event, payload)

    monkeypatch.setattr(bot_turns, "broadcast", observe_terminal)

    def observe_audit(job, refs):
        measured = audit_locked_files(job, refs)
        if measured and measured.get("provider_output"):
            delivery_audits.append({
                "size_mode": job.get("size_mode"),
                **{key: measured[key] for key in ("match", "requested", "provider_output", "delivered", "crop_px")},
                "original_ref": refs[0]["metadata"]["original"],
                "original_on_disk": image_evidence(wavespeed._ref_bytes(refs[0]["metadata"]["original"])),
                "derivative_ref": refs[0]["filename"],
            })
        return measured

    monkeypatch.setattr(wavespeed, "_audit_locked_files", observe_audit)
    tools = []

    def respond(messages, index):
        if index == 0:
            return _calls(("skill", {"action": "read", "name": CASE["skill"]}))
        if not tools:
            questions = CASE["fixture"]["questions"]
            tools.append("ask_user")
            return _calls(("ask_user", {"questions": questions, "page_count": 1}))
        if tools[-1] == "ask_user":
            tools.append("quote_plan")
            return _calls(("quote_plan", {"steps": [{"text": CASE["fixture"]["row"], "tool": "generate_image", "arguments": args}]}))
        if tools[-1] == "quote_plan":
            tools.append("generate_image")
            return _calls(("generate_image", args))
        if tools[-1] == "generate_image":
            tools.append("wait_generation")
            ids = _all_ids(messages)
            assert len(ids) == 1
            return _calls(("wait_generation", {"ids": ids}))
        assert tools[-1] == "wait_generation"
        return _reply(CASE["fixture"]["complete"])

    local_agent[1]["respond"] = respond
    async with async_playwright() as p:
        browser, page = await open_skill(p, app_url, ws_forward, monkeypatch)
        try:
            chat = await send_brief(page)
            intake = await answer_intake(page, chat)
            assert not is_submit_label(intake["scroll_submit"]["before"])
            assert intake["topics"]["modules"] == {"other_text": QUESTIONS["modules"]["answer"]}
            card, quote, rows = await native_quote(page, chat)
            assert not mock_ws["submits"]
            assert any(r["model_id"] == expected_model and r["input"] == expected_route["price_input"]
                       for r in mock_ws["quotes"])
            start = await start_native(page, card, quote)
            assert existing_start(chat, quote["ask_id"])
            await page.get_by_text(CASE["fixture"]["complete"], exact=True).wait_for(timeout=25000)
            [(model, payload)] = mock_ws["submits"]
            wire_guard(model, payload, {"model": expected_model, "price_input": expected_route["price_input"],
                                        "prompt_sha256": prompt_digest(args["prompt"])})
            shape, delivered = await canvas_image(page, app_url)
            landing = normalized_landing(original, delivered, shape)
            assert landing["provider_original"]["pixels"] == expected_pixels
            assert landing["canvas_exact_target"] and landing["canvas"]["pixels"] == LOCK
            assert landing["byte_identical"] == landing["provider_exact_target"]
            [actual_audit] = delivery_audits
            assert actual_audit["size_mode"] == RATIO_COVER and actual_audit["match"]
            assert actual_audit["original_on_disk"] == landing["provider_original"]
            assert actual_audit["original_ref"]["filename"] != actual_audit["derivative_ref"]
            assert landing["canvas"]["sha256"] == "0fefe71c9b170448ed8d1091f39bad5502343454d3a8b536cd26431352b5f5a7"
            assert actual_audit["provider_output"] == dict(zip(("width", "height"), expected_pixels))
            assert actual_audit["requested"] == actual_audit["delivered"] == {"width": 2048, "height": 1536}
            assert actual_audit["crop_px"] == {"width": 5, "height": 0}
            for _ in range(50):
                if terminal:
                    break
                await asyncio.sleep(.1)
            [done] = terminal
            assert done["chat_id"] == chat and done["status"] == "done" and not done["error"]
            counts = done["self_check"]
            assert tuple(counts[field] for field in ("expected", "generated", "placed", "missing")) == (1, 1, 1, 0)
            evidence = {
                "pin": pins, "case_file_sha256": shared.digest((ROOT / "CASE.json").read_bytes()),
                "mode": "replay_paid_bytes" if source_artifact else "dry", "provider_requests": 0, "loopback_submits": 1,
                "network": "loopback_only", "output": SPEC, "intake": intake, "start": start, "rows": rows, "model": model,
                "wire": payload, "wire_quotes": mock_ws["quotes"], "landing": landing, "delivery_audit": actual_audit,
                "terminal": done, "external_charges_usd": 0,
            }
            if source_artifact:
                evidence["historical_provenance"] = source_artifact
                evidence["historical_pin"] = HISTORICAL_PIN
                shared.save("paid-original-replay-evidence.json", evidence)
            else:
                shared.save(f"dry-evidence-{expected_route['label']}.json", evidence)
        finally:
            await browser.close()


def approval_fixture(model):
    tier = ROUTES[model]["price_input"]
    prompt = CASE["fixture"]["prompts"][model]
    return {"model": model, "price_input": tier, "units": 1, "usd": ROUTES[model]["observed_quote_usd"],
            "prompt_sha256": prompt_digest(prompt)}, {**tier, "prompt": prompt}


@pytest.mark.parametrize("model", ROUTES, ids=[route["label"] for route in ROUTES.values()])
def test_paid_boundary(model):
    approved, valid = approval_fixture(model)
    wire_guard(model, valid, approved)
    other_model, = set(ROUTES) - {model}
    reroute = {**ROUTES[other_model]["price_input"], "prompt": valid["prompt"]}
    for requested, body in [(other_model, reroute), (model + "/edit", valid),
                            (model, {**valid, "aspect_ratio": "16:9"}),
                            (model, {**valid, "resolution": "4k"}), (model, {**valid, "image": "reference"}),
                            (model, {**valid, "prompt": valid["prompt"] + " unapproved revision"})]:
        with pytest.raises(AssertionError):
            wire_guard(requested, body, approved)

    price, tier = approved["usd"], approved["price_input"]
    line = {"text": "PULSE-84 4:3", "source": "quote"}
    inputs = {"ratio": SPEC["ratio"], "width": LOCK[0], "height": LOCK[1], "prompt": valid["prompt"]}
    prepared = {
        "state": "quote", "currency": "USD", "total_usd": price,
        "steps": [{"tool": "generate_image", "arguments": inputs}],
        "rows": [{**approved, "role": "still", "text": line["text"], "price_source": "quote", "unpriced": False}],
        "authority": [{"model": model, "source": "quote", "usd": price}],
    }
    pending = {"price_state": "quote", "lines": [line]}
    official = {"model": model, "input": tier, "http": 200, "amount_usd": price}
    assert validate_quote(prepared, pending, [official]) == approved
    for records in ([], [{**official, "model": other_model}], [{**official, "amount_usd": price + .01}],
                    [{**official, "http": 504}]):
        with pytest.raises(AssertionError):
            validate_quote(prepared, pending, records)


@pytest.mark.parametrize("model", ROUTES, ids=[route["label"] for route in ROUTES.values()])
async def test_transport_latch(tmp_path, monkeypatch, model):
    calls = []
    approved, valid = approval_fixture(model)
    approved["ask_id"] = "exact-start"
    pending = {"started": False}

    class Accepted:
        ok = True
        status = 200

        async def json(self, **_):
            return {"data": {"id": "test-task", "status": "created"}}

    async def recorded_transport(_session, method, url, **options):
        calls.append((method, url, options))
        return Accepted()

    def validate(requested, body, challenge):
        assert challenge == approved and pending["started"]
        wire_guard(requested, body, challenge)

    monkeypatch.setattr(shared, "AUTH_MAX", .35)
    monkeypatch.setattr(supplier, "RAW_REQUEST", recorded_transport)
    audit = SimpleNamespace(approved={"still": {"model": model, "units": 1, "usd": approved["usd"]}},
                            llm_cost_usd=.002, unresolved_llm_usd=0, tasks={})
    latch = tmp_path / "attempt.json"
    authorize, submissions = supplier.install_write_guard(
        monkeypatch, audit, head=CASE["head"], attempt_path=latch, validate=validate
    )

    async def submit(requested, body):
        target = f"https://api.wavespeed.ai/api/v3/{requested}"
        return await aiohttp.ClientSession._request(None, "POST", target, json=body)

    with pytest.raises(AssertionError):
        await submit(model, valid)
    authorize(approved)
    with pytest.raises(AssertionError):
        await submit(model, valid)
    pending["started"] = True
    other_model, = set(ROUTES) - {model}
    reroute = {**ROUTES[other_model]["price_input"], "prompt": valid["prompt"]}
    for requested, body in ((other_model, reroute), ("media/upload/binary", valid),
                            (model, {**valid, "prompt": valid["prompt"] + " modified"})):
        with pytest.raises(AssertionError):
            await submit(requested, body)
    audit.approved["still"]["usd"] += .01
    with pytest.raises(AssertionError):
        await submit(model, valid)
    audit.approved["still"]["usd"] = approved["usd"]
    assert calls == [] and not latch.exists()
    assert (await submit(model, valid)).status == 200
    assert audit.tasks == {"still": "test-task"}
    assert len(submissions) == len(calls) == 1
    assert json.loads(latch.read_text())["approval"] == approved and not calls[0][2]["allow_redirects"]
    with pytest.raises(AssertionError):
        await submit(model, valid)
    assert len(calls) == 1


async def test_native_live(pins, real_host, ws_forward, monkeypatch):
    assert shared.MODE == "live" and os.environ.get("STILL_LIVE_AUTHORIZED") == "yes"
    assert all(shared.SECRETS[:2]) and not ATTEMPTED.exists()
    dry_dir = Path(os.environ["STILL_DRY_EVIDENCE"])
    for model, spec in ROUTES.items():
        label = spec["label"]
        dry = json.loads((dry_dir / label / f"dry-evidence-{label}.json").read_text())
        assert dry["pin"] == pins and dry["output"] == SPEC and dry["mode"] == "dry" and dry["model"] == model
        assert dry["case_file_sha256"] == shared.digest((ROOT / "CASE.json").read_bytes())
        assert dry["provider_requests"] == 0 and dry["loopback_submits"] == 1
        assert dry["start"]["http"] == 202 and dry["landing"]["canvas_exact_target"]
    assert 0 < shared.MEDIA_RESERVE < shared.AUTH_MAX
    shared.app_settings()
    route = provider_admin.llm_route()
    assert route and route.get("provider") == "deepseek" and route.get("adapter") == "deepseek_official"

    def validate_actual_wire(model, body, approved):
        assert existing_start(approved["chat"], approved["ask_id"])
        wire_guard(model, body, approved)

    async def reject_upload(*args, **kwargs):
        raise AssertionError("The frozen brief has no source uploads.")

    audit = supplier.capture_quotes(monkeypatch)
    authorize, submissions = supplier.install_write_guard(
        monkeypatch, audit, head=pins["head"], attempt_path=ATTEMPTED, validate=validate_actual_wire
    )
    monkeypatch.setattr(wavespeed, "_upload", reject_upload)

    result = {"pin": pins, "brief": CASE["BRIEF"], "state": "incomplete"}
    wallet, _ = wavespeed.key_source()
    async with async_playwright() as p:
        browser, page = await open_skill(p, real_host, ws_forward, monkeypatch)
        try:
            before = await wavespeed.fetch_balance(wallet)
            chat = await send_brief(page)
            result["chat"] = chat
            result["intake"] = await answer_intake(page, chat)
            card, quote, result["quote_ui_rows"] = await native_quote(page, chat)
            [observed] = audit.quotes
            selected = validate_quote(observed, quote, audit.price_http)
            result["model"] = selected["model"]
            assert not submissions and not ATTEMPTED.exists()
            assert selected["usd"] + audit.llm_cost_usd + audit.unresolved_llm_usd <= shared.AUTH_MAX
            challenge = {
                "head": pins["head"], "dist": pins["dist"], "chat": chat, "ask_id": quote["ask_id"],
                "aspect_ratio": SPEC["ratio"], **selected,
            }
            shared.save("approval-ready.json", {"exact_browser_release_challenge": challenge, "quote": observed,
                        "intake": result["intake"], "preconfirm_paid_requests": 0, "planner_usd": audit.llm_cost_usd})
            print(f"Native quote ready. Review {OUT / 'approval-ready.json'}.", flush=True)
            await supplier.await_approval(OUT / "allow-start.json", challenge)
            audit.approved = {"still": selected}
            authorize(challenge)
            result["start"] = await start_native(page, card, quote)

            for _ in range(950):
                if audit.terminal:
                    break
                await asyncio.sleep(0.5)
            assert len(submissions) == 1 and set(audit.tasks) == {"still"}
            shape, delivered = await canvas_image(page, real_host)
            original = (OUT / "still-original.png").read_bytes()
            result["landing"] = normalized_landing(original, delivered, shape)
            result["state"] = "landed"
            assert result["landing"]["provider_original"]["sha256"] == audit.originals["still"]["sha256"]
            assert result["landing"]["provider_exact_target"] and result["landing"]["canvas_exact_target"]
            assert result["landing"]["byte_identical"]
            [done] = audit.terminal
            counts = done["self_check"]
            assert tuple(counts[field] for field in ("expected", "generated", "placed", "missing")) == (1, 1, 1, 0)
            assert done["status"] == "done" and done["run"]["stop"]["code"] == "done" and not done["error"]
            assert len([ask for ask in shared.asks(chat) if ask.get("kind") == "plan_quote"]) == 1
            result["state"] = "delivered"
        finally:
            if "before" in locals():
                try:
                    result["wallet_delta_usd"] = round(before - await wavespeed.fetch_balance(wallet), 9)
                except Exception as exc:
                    result["wallet_observer"] = type(exc).__name__
            shared.save("live-evidence.json", {**result, **audit.evidence(), "provider_generation_requests": len(submissions)})
            await browser.close()
