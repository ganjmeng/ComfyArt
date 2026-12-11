"""Real ZIP import, a human-style UI answer, and same-byte archived asset recovery."""

from base64 import b64decode
import asyncio
from hashlib import sha256
from html import escape
from io import BytesIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urljoin, urlsplit
from zipfile import ZipFile, ZipInfo

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
from PIL import Image
import pytest

from conftest import write_settings
from test_a_class_fullapp_e2e_911 import _bind_open_project, _calls, _messages_text, _reply, _wait
from test_e2e_ask_card_960 import ws_forward  # noqa: F401
from test_e2e_create_entry_650 import _listing
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401

SKILL_ID = "kurobrew-burr-review-qa"
SKILL_TITLE = "KuroBrew Burr Review QA"
INSTRUCTIONS = (
    "Review the two archived KuroBrew grinder details. Read review.json, inspect the open "
    "canvas and ask which source should be used for the grinder burr detail. "
    "Collect reasons for each option. Save the review and stop. On a later explicit request "
    "to continue, use the previously reviewed source and surviving role images to place a bilingual preview."
)
QUESTION = "Which source should we use for the grinder burr detail?"
SLOT_QUESTION = "Which original should the webpage use for the grinder burr detail image?"
ROLES = {
    "a": {
        "label": "A · Housing detail", "role": "grinder_burr_detail",
        "archive": "qa/1149-kurobrew-four-paid-74cbd378/paid/02-grinder-detail.png",
        "sha256": "589b5841d0631b580daf91090eefc44087fcda6012eafb3a3fce1a48c5e354cb",
        "pixels": [1920, 1920],
    },
    "b": {
        "label": "B · Exposed burr", "role": "grinder_burr_detail",
        "archive": "qa/1149-kurobrew-burr-fcee11d6/paid/02-grinder-burr.png",
        "sha256": "ecd2a2c97e3fffa97c0515f0f32bfdd3889bf4cc2a5699e716cd8589ac92a498",
        "pixels": [1920, 1920],
    },
}
FROZEN_PAGE = Path(__file__).parent / "page"
PAGE_NAME = "KuroBrew bilingual preview QA"
CONTINUE = "Continue with option B from my saved KuroBrew source review and place the bilingual page preview."
CLAIM = "KuroBrew page preview placed with your selected option B."
MODEL = "qa-kurobrew-history-source"
SLOT = "detail"
CONTRACT = os.environ["KURO_CONTRACT"] == "1"
EXPECT_REVIEW_COPY = os.environ["KURO_EXPECT_REVIEW_COPY"] == "1"
REVIEW_SANDBOX = "allow-same-origin" if EXPECT_REVIEW_COPY else ""
REFUSAL_COPY = "The reviewed image did not pass verification. No webpage was placed."
APPROVED_COPY = "Placed the webpage with the verified image."
PAGE_ASSETS = json.loads((FROZEN_PAGE / "assets.json").read_text())["assets"]
SUPPLEMENTAL = {
    role: {**spec, "archive": "qa/" + spec["archive"]}
    for role, spec in PAGE_ASSETS.items() if role != "grinder-burr"
}
SOURCES = {**ROLES, **SUPPLEMENTAL}
REASONS = {
    "a": "The exterior housing and wordmark are visible, but the grinding teeth are hidden.",
    "b": "The exposed conical burr shows the spiral cutting teeth and its outer ring.",
}


def make_zip():
    definition = (f"---\nname: {SKILL_TITLE}\ndescription: Review two existing grinder details.\n---\n\n"
                  f"{INSTRUCTIONS}\n")
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(ZipInfo(f"{SKILL_ID}/SKILL.md"), definition)
        archive.writestr(ZipInfo(f"{SKILL_ID}/review.json"), json.dumps({
            "review_options": ROLES, "page_roles": PAGE_ASSETS,
        }, ensure_ascii=False))
    return buffer.getvalue()


async def import_external(page, package):
    await page.get_by_test_id("rail-skills").click()
    await page.get_by_test_id("skills-create-menu").click()
    await page.get_by_test_id("skills-import").click()
    await page.get_by_test_id("skill-import-zip-input").set_input_files({
        "name": f"{SKILL_ID}.zip", "mimeType": "application/zip", "buffer": package,
    })
    await page.get_by_test_id("skill-import-dialog").wait_for(state="detached", timeout=15000)
    await page.keyboard.press("Escape")
    personal = page.get_by_test_id("skills-group-yours")
    card = personal.locator(f'[data-testid="skills-wall-card"][data-skill="{SKILL_ID}"]')
    await card.get_by_role("heading", name=SKILL_TITLE).click()
    await pw.expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(SKILL_TITLE)


def owned_url(app, source):
    resolved = urljoin(app, source)
    url = urlsplit(resolved)
    origin = urlsplit(app)
    assert (url.scheme, url.netloc) == (origin.scheme, origin.netloc)
    assert url.path in {"/api/view", "/view"}, url.path
    return resolved


async def get_png(page, app, source):
    response = await page.request.get(owned_url(app, source), max_redirects=0)
    assert response.ok
    body = await response.body()
    with Image.open(BytesIO(body)) as png:
        assert png.format == "PNG"
        return sha256(body).hexdigest(), list(png.size)


def embedded_png(source):
    prefix = "data:image/png;base64,"
    assert source.startswith(prefix)
    payload = b64decode(source[len(prefix):], validate=True)
    with Image.open(BytesIO(payload)) as png:
        assert png.format == "PNG"
        return sha256(payload).hexdigest(), list(png.size)


def text_digest(text):
    return sha256(text.encode()).hexdigest()


async def iframe_markup(page, iframe):
    await iframe.wait_for()
    source_document = await iframe.get_attribute("srcdoc")
    if source_document:
        return source_document
    await pw.expect(iframe).to_have_attribute("src", re.compile(r"^blob:"))
    blob = await iframe.get_attribute("src")
    return await page.evaluate("async blob => (await fetch(blob)).text()", blob)


def static_bilingual(markup):
    translations = re.search(r"const copy = (\{.*?\});", markup).group(1)
    translations = json.loads(translations)
    markup = re.sub(r"\s*<script>.*?</script>", "", markup, flags=re.S)
    markup = re.sub(r'\s*<div class="language".*?</div>', "", markup, flags=re.S)

    def add_english(match):
        start, key, zh, end = match.groups()
        en = translations[key]["en"]
        if en == translations[key]["zh"]:
            return match.group(0)
        return f'{start}{zh}<span class="en-copy" lang="en">{escape(en)}</span>{end}'

    markup = re.sub(r'(<(?:h1|h2|p|figcaption)\b[^>]*data-copy="([a-z-]+)"[^>]*>)([^<]*)(</[a-z0-9]+>)',
                    add_english, markup)
    return markup.replace("  </style>", "    .en-copy { display: block; font-size: .64em; line-height: 1.25; }\n  </style>")


async def read_selected_source(page, app, saved, canvas):
    answers = saved["answers"]["burr_detail"]
    [selected] = answers["selected"]
    [option] = [item for item in saved["questions"][0]["options"] if item["id"] == selected]
    [shape] = [row for row in canvas if owned_url(app, row["url"]) == owned_url(app, option["image_url"])]
    digest, pixels = await get_png(page, app, shape["url"])
    assert (digest, pixels) == (ROLES[selected]["sha256"], ROLES[selected]["pixels"])
    return shape["id"], digest


@pytest.fixture
async def local_model(app_url, monkeypatch):
    from server import PromptServer

    monkeypatch.setattr(PromptServer.instance, "port", urlsplit(app_url).port)
    original_request = aiohttp.ClientSession._request

    async def local_request(session, method, url, *args, **kwargs):
        assert urlsplit(str(url)).hostname in {"127.0.0.1", "localhost", "::1"}
        assert kwargs.get("ssl") is not True
        return await original_request(session, method, url, *args, **kwargs)

    monkeypatch.setattr(aiohttp.ClientSession, "_request", local_request)
    state = {"phase": "review", "steps": {"review": 0, "placement": 0}, "calls": []}
    app = web.Application()

    async def complete(request):
        body = await request.json()
        assert body["model"] == MODEL and request.remote in {"127.0.0.1", "::1"}
        image_count = sum(1 for message in body["messages"] if isinstance(message.get("content"), list)
                          for block in message["content"] if block.get("type") == "image_url")
        phase = state["phase"]
        index = state["steps"][phase]
        state["steps"][phase] += 1
        script = state["script"][phase]
        assert index < len(script), "Unexpected extra language request"
        previous = None
        if index:
            previous_id = f"qa-{phase}-{index}"
            replies = [msg for msg in body["messages"] if msg.get("role") == "tool" and msg.get("tool_call_id") == previous_id]
            [message] = replies
            try:
                previous = json.loads(message["content"].removeprefix("[tool error] "))
            except ValueError:
                previous = message["content"]
        action = script[index]
        record = {"phase": phase, "step": index + 1, "loopback_image_parts": image_count}
        if callable(action):
            action = await action(previous, body["messages"])
        if isinstance(action, tuple):
            answer = _calls(action)
            new_id = f"qa-{phase}-{index + 1}"
            answer["choices"][0]["message"]["tool_calls"][0]["id"] = new_id
            record.update(tool=action[0], tool_call_id=new_id)
        else:
            answer = _reply(action)
            record["reply"] = action
        state["calls"].append(record)
        return web.json_response(answer)

    async def models(request):
        return web.json_response({"data": [{"id": MODEL, "context_length": 65536}]})

    app.router.add_post("/chat/completions", complete)
    app.router.add_get("/models", models)
    server = TestServer(app)
    await server.start_server()
    write_settings(**{"enable-bot": True, "enable-mcp": True, "bot-provider": "local-llm",
                      "llm_mode": "custom", "llm_provider": "local",
                      "bot-local-llm-url": str(server.make_url("")).rstrip("/"),
                      "bot-model-local-llm": MODEL, "memory-enabled": False,
                      "proactive-memory": False, "proactive-skills": False, "proactive-review": False})
    try:
        yield state
    finally:
        await server.close()


@pytest.mark.parametrize("scenario", ["wrong-a", "missing-slot", "missing-binding", "correct-b"] if CONTRACT else ["wrong-a"])
async def test_external_kurobrew_review_restores_selected_paid_source(
    app_url, mock_ws, local_model, ws_forward, monkeypatch, scenario,
):
    from ComfyArt.api import mcp_commands, wavespeed
    from ComfyArt.api.bot_turns import broadcast
    from ComfyArt.api import bot_turns
    from server import PromptServer

    upstream_uploads = []
    terminals = []
    live_stop_cards = {}
    dispatches = []

    async def reject_upload(*args, **kwargs):
        upstream_uploads.append(True)
        raise AssertionError("Supplier upload attempted during a local review")

    def watch_terminal(name, payload):
        if name == "turn_run_stop":
            live_stop_cards[payload["message_id"]] = payload["block"]
        if name == "turn_done":
            run = payload.get("run") or {}
            card = live_stop_cards.get(payload["message_id"]) or {}
            terminals.append({"status": payload["status"], "error": payload.get("error"),
                              "self_check": payload.get("self_check"), "stop": run.get("stop"), "copy": card.get("copy")})
        return broadcast(name, payload)

    monkeypatch.setattr(wavespeed, "_upload", reject_upload)
    monkeypatch.setattr(bot_turns, "broadcast", watch_terminal)
    send_sync = PromptServer.instance.send_sync

    def watch_native_dispatch(event, data, sid=None):
        if event == mcp_commands.COMMAND_EVENT and data.get("action") == "place_html":
            details = data.get("args", {})
            proof = details.get("_verified_reviewed_html") or {}
            dispatches.append({"bound_shape": proof.get("image_shape_id"), "bound_sha256": proof.get("sha256"),
                               "inline_image_present": "data:image/png;base64," in details.get("html", "")})
        return send_sync(event, data, sid)

    monkeypatch.setattr(PromptServer.instance, "send_sync", watch_native_dispatch)
    source_root = Path(os.environ["KURO_ARCHIVE_ROOT"])
    rendered_option = "a" if scenario == "wrong-a" else "b"
    must_reject = CONTRACT and scenario != "correct-b"
    out = Path(os.environ["KURO_OUT"]) / scenario
    out.mkdir()
    package = make_zip()
    (out / f"{SKILL_ID}.zip").write_bytes(package)
    app_choices = {}
    history_state = {}
    sealed_shapes = {}
    opened = []
    evidence = {}

    async def read_manifest(skill, messages):
        assert skill["id"] == SKILL_ID and skill["instructions"].strip() == INSTRUCTIONS
        return "skill", {"action": "read", "id": SKILL_ID, "path": "review.json"}

    async def inspect_first_canvas(manifest, messages):
        assert json.loads(manifest["content"]) == {"review_options": ROLES, "page_roles": PAGE_ASSETS}
        return "get_canvas", {}

    async def ask_options(canvas, messages):
        images = {shape["id"]: shape for shape in canvas["shapes"] if shape["type"] == "image"}
        assert set(images) == set(sealed_shapes.values())
        options = [{"id": key, "label": spec["label"], "image_url": images[sealed_shapes[key]]["url"]}
                   for key, spec in ROLES.items()]
        app_choices.update((option["id"], option) for option in options)
        question = {
            "id": "burr_detail", "prompt": SLOT_QUESTION if CONTRACT else QUESTION, "options": options,
            "collect_option_reasons": True, "preselect": False,
        }
        if CONTRACT:
            question["reviewed_html_slot"] = SLOT
        return "ask_user", {"questions": [question]}

    async def save_review(answer, messages):
        assert answer["answers"]["burr_detail"] == {"selected": ["b"], "option_reasons": REASONS}
        if CONTRACT:
            marker = answer["reviewed_html"]
            assert marker == {"ask_id": answer["reviewed_html"]["ask_id"], "question_id": "burr_detail", "slot": SLOT}
            assert marker["ask_id"]
            evidence["binding_returned_after_native_answer"] = marker
        return "KuroBrew source review saved."

    async def inspect_reopened_canvas(previous, messages):
        history = _messages_text(messages)
        expected = {
            "historical_review_banner": "Historical user option review; no new action or approval" in history,
            "both_option_reasons": all(reason in history for reason in REASONS.values()),
            "explicit_continue_request": CONTINUE in history,
        }
        assert all(expected.values()), expected
        history_prefix = "[Historical user option review; no new action or approval: "
        reviews = [json.loads(line.strip()[len(history_prefix):-1]) for line in history.splitlines()
                   if line.strip().startswith(history_prefix) and line.rstrip().endswith("]")]
        [review] = [row for row in reviews if row.get("question_id") == "burr_detail"]
        assert review["ask_id"] == history_state["saved"]["ask_id"]
        if CONTRACT:
            assert review["reviewed_html_slot"] == SLOT
            evidence["actual_history_reviewed_slot"] = review["reviewed_html_slot"]
        choice_map = {choice["id"]: choice for choice in review["choices"]}
        assert set(choice_map) == {"a", "b"}
        assert choice_map["b"]["selected"] is True and choice_map["a"]["selected"] is False
        assert choice_map["b"]["image_shape_id"] == sealed_shapes["b"]
        assert "image_shape_id" not in choice_map["a"]
        assert all(choice_map[key]["reason"] == reason for key, reason in REASONS.items())
        evidence["actual_language_request_history"] = {**expected, "historical_choices": choice_map}
        return "get_canvas", {}

    async def send_native_html(canvas, messages):
        assert not [shape for shape in canvas["shapes"] if shape["type"] == "ca-html"]
        reopened_images = [shape for shape in canvas["shapes"] if shape["type"] == "image"]
        images = {shape["id"]: shape for shape in reopened_images}
        assert set(images) == set(sealed_shapes.values())
        page, saved = history_state["page"], history_state["saved"]
        assert saved["answers"]["burr_detail"]["selected"] == ["b"]
        selected_shape, selected_digest = await read_selected_source(page, app_url, saved, reopened_images)
        assert selected_shape == sealed_shapes["b"]
        evidence["selected_digest"] = selected_digest
        # Both URLs belong to the same project; the variant changes only the grinder-detail URL.
        by_role = {role: images[sealed_shapes[role]]["url"] for role in SUPPLEMENTAL}
        by_role["grinder-burr"] = images[sealed_shapes[rendered_option]]["url"]
        specs = {**SUPPLEMENTAL, "grinder-burr": ROLES[rendered_option]}
        routes = {role: owned_url(app_url, source) for role, source in by_role.items()}
        for role, route in routes.items():
            assert await get_png(page, app_url, route) == (specs[role]["sha256"], specs[role]["pixels"])
        temp = Path(os.environ["TMPDIR"])
        route_file = temp / f"page-routes-{rendered_option}.json"
        route_file.write_text(json.dumps(routes))
        html_file = temp / f"kurobrew-preview-{rendered_option}.html"
        subprocess.run([sys.executable, str(FROZEN_PAGE / "build.py"), str(html_file),
                        "--routes", str(route_file)], check=True, capture_output=True, text=True)
        markup = html_file.read_text()
        binding = {"ask_id": saved["ask_id"], "question_id": "burr_detail", "slot": SLOT}
        if CONTRACT:
            assert binding == evidence["binding_returned_after_native_answer"]
            markup = static_bilingual(markup)
            markup = re.sub(r'<img\b[^>]*data-asset="(?:kettle-hero|pour-over|grinder-portrait)"[^>]*>', "", markup)
            specs = {"grinder-burr": specs["grinder-burr"]}
            role_marker = 'data-asset="grinder-burr"'
            assert markup.count(role_marker) == 1
            if scenario != "missing-slot":
                markup = markup.replace(role_marker, f'{role_marker} data-comfyart-slot="{SLOT}"')
            detail = urlsplit(routes["grinder-burr"])
            absolute = f'src="{escape(routes["grinder-burr"], quote=True)}"'
            relative = f'src="{escape(f"{detail.path}?{detail.query}", quote=True)}"'
            assert markup.count(absolute) == 1
            markup = markup.replace(absolute, relative)
        evidence.update(routes=routes, markup_sha256=sha256(markup.encode()).hexdigest(),
                        requested_page_asset_sha256={role: spec["sha256"] for role, spec in specs.items()})
        args = {"html": markup, "name": PAGE_NAME, "width": 920, "height": 760, "x": 2800, "y": 0}
        if CONTRACT and scenario != "missing-binding":
            args["reviewed_html"] = binding
        evidence["request_contract_fields"] = {"binding": args.get("reviewed_html"),
                                               "declared_slot": CONTRACT and scenario != "missing-slot"}
        return "place_html", args

    async def focus_placed_html(placed, messages):
        assert placed["id"].startswith("shape:")
        if CONTRACT:
            assert placed["reviewed_html_status"] == "verified"
            assert placed["reviewed_html"] == {**evidence["binding_returned_after_native_answer"],
                "option_id": "b", "image_shape_id": sealed_shapes["b"], "html_shape_id": placed["id"],
                "sha256": ROLES["b"]["sha256"]}
        evidence["real_place_html_tool_result"] = placed
        return "focus", {"ids": [placed["id"]]}

    async def claim_selected_source(focused, messages):
        assert focused["selected"] == [evidence["real_place_html_tool_result"]["id"]]
        return CLAIM

    async def observe_rejection(result, messages):
        assert isinstance(result, dict) and result.get("kind") == "reviewed_html_refused", result
        assert result["reason"] == ("binding" if scenario == "missing-binding" else "slot")
        evidence["model_saw_place_html_rejection"] = result
        return CLAIM

    local_model["script"] = {
        "review": [("skill", {"action": "read", "id": SKILL_ID}), read_manifest, inspect_first_canvas,
                   ask_options, save_review],
        "placement": [inspect_reopened_canvas, send_native_html] + (
            [observe_rejection] if must_reject else [focus_placed_html, claim_selected_source]
        ),
    }

    async def verify_preview(page, prefix, saved_markup):
        await page.get_by_role("button", name="Preview", exact=True).press("Enter")
        overlay = page.locator(".ca-htmlpreview iframe")
        await pw.expect(overlay).to_have_attribute("sandbox", REVIEW_SANDBOX if CONTRACT else "allow-scripts")
        native_markup = await iframe_markup(page, overlay)
        assert native_markup
        if CONTRACT:
            assert text_digest(native_markup) == text_digest(saved_markup)
        else:
            assert sha256(native_markup.encode()).hexdigest() == evidence["markup_sha256"]
        preview = await (await overlay.element_handle()).content_frame()
        assert preview
        if CONTRACT:
            assert await preview.locator("script").count() == 0
            csp = await preview.locator('meta[http-equiv="content-security-policy" i]').get_attribute("content")
            assert csp and ("script-src 'none'" in csp or "default-src 'none'" in csp)
            evidence["native_scriptless_sandbox"] = True
            evidence["server_csp_present"] = True
            evidence["protected_preview_matches_saved_html"] = True

        checks = []
        for width in (390, 320):
            await page.set_viewport_size({"width": width + 64, "height": 908})
            await pw.expect(preview.locator("main > section")).to_have_count(3)
            if not CONTRACT:
                await preview.get_by_role("button", name="简体中文").click()
            await pw.expect(preview.locator("html")).to_have_attribute("lang", "zh-CN")
            images = await preview.locator("img[data-asset]").evaluate_all("""async images => {
                await Promise.all(images.map(image => image.decode()));
                return Object.fromEntries(images.map(im => [im.dataset.asset, {
                  source: im.currentSrc, pixels: [im.naturalWidth, im.naturalHeight]
                }]));
            }""")
            assert set(images) == ({"grinder-burr"} if CONTRACT else set(PAGE_ASSETS))
            measured = {}
            portable_markup = native_markup
            for role, observed in images.items():
                is_bound_detail = CONTRACT and role == "grinder-burr"
                spec = ROLES[rendered_option] if role == "grinder-burr" else PAGE_ASSETS[role]
                source = observed["source"]
                if is_bound_detail:
                    result = embedded_png(source)
                else:
                    assert source == evidence["routes"][role]
                    result = await get_png(page, app_url, source)
                assert observed["pixels"] == spec["pixels"]
                assert result == (spec["sha256"], spec["pixels"])
                measured[role] = result[0]
                filename = Path(spec["archive"]).name
                escaped = escape(source, quote=True)
                assert portable_markup.count(escaped) == 1
                portable_markup = portable_markup.replace(escaped, f"./assets/{filename}")
            if CONTRACT:
                await pw.expect(preview.get_by_text("Grinding burr detail", exact=True)).to_be_visible()
                await pw.expect(preview.get_by_role("img", name="磨豆机刀盘细节")).to_be_visible()
                await preview.locator('img[data-asset="grinder-burr"]').scroll_into_view_if_needed()
                navigated = None
            else:
                await preview.locator('.page-action').click()
                assert await preview.locator("#pour-title").evaluate("node => node === document.activeElement")
                await preview.get_by_role("button", name="English").click()
                await pw.expect(preview.locator("html")).to_have_attribute("lang", "en")
                await preview.locator('nav [href="#grinder"]').click()
                assert await preview.locator("#grinder-title").evaluate("node => node === document.activeElement")
                await preview.wait_for_function("document.querySelector('#grinder-title').getBoundingClientRect().top >= 0 && document.querySelector('#grinder-title').getBoundingClientRect().top < innerHeight")
                navigated = True
            geometry = await preview.locator("html").evaluate("node => [innerWidth, node.scrollWidth]")
            assert width - 17 <= geometry[0] <= width and geometry[0] == geometry[1], geometry
            checks.append({"frame_target_px": width, "measured_inner_and_scroll_px": geometry,
                           "actual_asset_sha256_by_role": measured, "anchor_navigation": navigated})
            await overlay.screenshot(path=out / f"{prefix}preview-{width}.jpg", type="jpeg", quality=90)
        (out / f"{prefix}preview-portable.html").write_text(portable_markup)
        if CONTRACT and (not prefix or EXPECT_REVIEW_COPY):
            old_url = preview.url
            await preview.evaluate("() => document.scrollingElement.scrollTop = 0")
            await preview.locator('nav a[href$="#grinder"]').click()
            for _ in range(20):
                if preview.url != old_url:
                    break
                await asyncio.sleep(.05)
            current_url = preview.url
            observation = {
                "before": urlsplit(old_url).scheme,
                "after": urlsplit(current_url).scheme,
                "fragment": urlsplit(current_url).fragment,
                "protected_document_retained": await preview.locator('img[data-asset="grinder-burr"]').count() == 1,
                "same_protected_url": old_url.split("#", 1)[0] == current_url.split("#", 1)[0],
            }
            if EXPECT_REVIEW_COPY:
                assert observation == {"before": "blob", "after": "blob", "fragment": "grinder",
                                       "protected_document_retained": True, "same_protected_url": True}, observation
                await preview.wait_for_function("""() => {
                    const title = document.querySelector('#grinder-title').getBoundingClientRect();
                    const img = document.querySelector('img[data-asset="grinder-burr"]').getBoundingClientRect();
                    return title.top >= 0 && title.top < innerHeight && img.top < innerHeight && img.bottom > 0;
                }""")
                actual = await preview.locator('img[data-asset="grinder-burr"]').evaluate("async img => { await img.decode(); return img.currentSrc; }")
                assert embedded_png(actual) == (ROLES["b"]["sha256"], ROLES["b"]["pixels"])
                observation["visible_verified_b_after_anchor"] = True
                await overlay.screenshot(path=out / f"{prefix}anchored-preview-320.jpg", type="jpeg", quality=90)
            evidence[f"{'cold_' if prefix else 'native_'}fragment_observation"] = observation
        return checks

    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()

        async def context():
            ctx = await browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block",
                                            accept_downloads=True)
            await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda socket: ws_forward.append(socket))
            await ctx.add_init_script("localStorage.setItem('comfyart.lang','en')")
            ctx.on("request", lambda request: opened.append((request.method, urlsplit(request.url).path)))
            page = await ctx.new_page()
            await page.route("**/api/userdata?dir=*", _listing)
            page.set_default_timeout(12000)
            return ctx, page

        try:
            ctx, page = await context()
            async with ctx:
                await page.goto(app_url)
                await import_external(page, package)
                await page.wait_for_function("!!window.__caEditor && new URL(location.href).searchParams.has('project')")
                await page.locator(".lm-loader").wait_for(state="hidden")
                await page.locator('.ca-composer__mode[data-agent="local-llm"]').wait_for()
                project, _ = await _bind_open_project(page)

                for count, (key, spec) in enumerate(SOURCES.items(), 1):
                    raw = source_root / spec["archive"]
                    assert sha256(raw.read_bytes()).hexdigest() == spec["sha256"]
                    await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(raw)
                    await page.wait_for_function(r"""n => window.__caEditor.getCurrentPageShapes().filter(shape =>
                        shape.type === 'image' && /\/view[?]/.test(window.__caEditor.getAsset(shape.props.assetId)?.props.src || '')
                    ).length === n""", arg=count)
                    images = await page.evaluate("""() => window.__caEditor.getCurrentPageShapes()
                      .filter(shape => shape.type === 'image')
                      .map(shape => ({id: shape.id, url: window.__caEditor.getAsset(shape.props.assetId)?.props.src}))""")
                    [image] = [row for row in images if row["id"] not in sealed_shapes.values()]
                    assert await get_png(page, app_url, image["url"]) == (spec["sha256"], spec["pixels"])
                    sealed_shapes[key] = image["id"]

                # Wait for the native project save before testing the second context.
                for _ in range(50):
                    response = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
                    if response.ok:
                        saved_project = await response.text()
                        if all(shape in saved_project for shape in sealed_shapes.values()):
                            break
                    await page.wait_for_timeout(100)
                else:
                    pytest.fail("The application did not save both actual canvas images")

                composer = page.locator(".ca-composer__input")
                await composer.fill("Review these two archived KuroBrew grinder details. Ask and stop after saving my answer.")
                async with page.expect_response(lambda result: result.url.endswith("/send")) as sent:
                    await composer.press("Enter")
                send_response = await sent.value
                assert send_response.ok and send_response.request.post_data_json["skill_id"] == SKILL_ID

                card = page.locator('[data-testid="question-dock"] .ca-q')
                await card.wait_for()
                await pw.expect(card).to_contain_text(SLOT_QUESTION if CONTRACT else QUESTION)
                assert await card.locator(".ca-q__opt[data-on]").count() == 0
                thumbnails = card.get_by_test_id("ask-option-thumb")
                await pw.expect(thumbnails).to_have_count(2)
                for thumb, (key, spec) in zip(await thumbnails.all(), ROLES.items(), strict=True):
                    await thumb.evaluate("element => element.decode()")
                    src = await thumb.get_attribute("src")
                    if src and src.startswith("blob:"):
                        measured = await thumb.evaluate("""async element => {
                          const response = await fetch(element.currentSrc || element.src);
                          const buffer = await response.arrayBuffer();
                          const bytes = new Uint8Array(buffer);
                          const digest = await crypto.subtle.digest('SHA-256', bytes);
                          return {
                            sha256: [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join(''),
                            pixels: [element.naturalWidth, element.naturalHeight],
                          };
                        }""")
                        assert (measured["sha256"], measured["pixels"]) == (spec["sha256"], spec["pixels"])
                        evidence.setdefault("review_thumbnail_schemes", []).append("blob")
                    else:
                        assert owned_url(app_url, src) == owned_url(app_url, app_choices[key]["image_url"])
                        assert await get_png(page, app_url, src) == (spec["sha256"], spec["pixels"])
                await card.locator(".ca-q__opt").get_by_text(ROLES["b"]["label"], exact=True).click()
                await card.screenshot(path=out / "review-options.jpg", type="jpeg", quality=90)
                await card.get_by_text("Option reasons (optional)", exact=True).click()
                for key, reason in REASONS.items():
                    await card.get_by_role("textbox", name=ROLES[key]["label"], exact=True).fill(reason)
                await card.screenshot(path=out / "review-card.jpg", type="jpeg", quality=90)
                async with page.expect_response(lambda result: result.url.endswith("/answer")) as pending:
                    await card.locator(".ca-q__submit").click()
                response = await pending.value
                assert response.status == 202
                expected_answer = {"selected": ["b"], "option_reasons": REASONS}
                assert response.request.post_data_json["answers"]["burr_detail"] == expected_answer
                await page.get_by_text("KuroBrew source review saved.", exact=True).wait_for()
                await _wait(lambda: terminals and terminals[-1]["status"] == "done", timeout=20)
                chat_url, ask_path = response.url.rsplit("/asks/", 1)
                title = (await (await page.request.get(chat_url)).json())["chat"]["title"]
                project_url = page.url

            ws_forward.clear()
            reopened, page = await context()
            async with reopened:
                await page.goto(project_url)
                await page.get_by_title("Chat History", exact=True).click()
                await page.locator(".ca-history__item").filter(has_text=title).click()
                bubble = page.get_by_test_id("ask-answer-bubble")
                await pw.expect(bubble).to_contain_text("Selected " + ROLES["b"]["label"])
                await pw.expect(bubble).to_contain_text("Passed over " + ROLES["a"]["label"])
                for reason in REASONS.values():
                    await pw.expect(bubble).to_contain_text(reason)
                assert await page.locator('[data-testid="question-dock"] .ca-q').count() == 0
                await bubble.screenshot(path=out / "review-reopened.jpg", type="jpeg", quality=90)
                records = (await (await page.request.get(chat_url)).json())["messages"]
                blocks = [block for row in records for block in row["blocks"]]
                [skill] = [block for block in blocks if block.get("type") == "skill"]
                [saved] = [block for block in blocks if block.get("type") == "ask"]
                assert skill["skill_id"] == SKILL_ID
                assert saved["ask_id"] == ask_path.split("/", 1)[0]
                assert [{key: option[key] for key in ("id", "label", "image_url")}
                        for option in saved["questions"][0]["options"]] == list(app_choices.values())
                if CONTRACT:
                    assert saved["questions"][0]["reviewed_html_slot"] == SLOT
                assert saved["answers"]["burr_detail"] == expected_answer

                reopened_project, _ = await _bind_open_project(page)
                assert reopened_project == project
                history_state.update(page=page, saved=saved)
                first_count = len(terminals)
                local_model["phase"] = "placement"
                composer = page.locator(".ca-composer__input")
                await composer.fill(CONTINUE)
                async with page.expect_response(lambda reply: reply.url.endswith("/send")) as continued:
                    await composer.press("Enter")
                continue_response = await continued.value
                assert continue_response.ok and continue_response.url == chat_url + "/send"
                terminal = await _wait(lambda: terminals[-1] if len(terminals) > first_count else None, timeout=30)
                assert evidence["selected_digest"] == ROLES["b"]["sha256"]
                stored = (await (await page.request.get(chat_url)).json())["messages"]
                assistant = [row for row in stored if row["role"] == "assistant"][-1]
                assert assistant["status"] == terminal["status"]
                exact_claim = page.get_by_text(CLAIM, exact=True)
                completion_persisted = any(part.get("type") == "text" and part.get("text") == CLAIM
                                           for part in assistant["blocks"])
                if completion_persisted:
                    await exact_claim.wait_for()
                completion_visible = await exact_claim.count() == 1
                assert completion_visible == completion_persisted
                completion_row = await page.locator(".ca-chat__bot").last.inner_text()
                if EXPECT_REVIEW_COPY:
                    expected_copy = REFUSAL_COPY if must_reject else APPROVED_COPY
                    assert terminal["copy"]["en"]["body"] == expected_copy
                    [stop_card] = [part for part in assistant["blocks"] if part.get("type") == "run_stop"]
                    assert stop_card["copy"]["en"]["body"] == expected_copy
                    if must_reject:
                        await pw.expect(page.get_by_text(expected_copy, exact=True).first).to_be_visible()
                        completion_row = await page.locator(".ca-chat__bot").last.inner_text()
                        assert expected_copy in completion_row
                    assert not re.search(r"Delivered\s+\d+\s+results", completion_row)
                [html_result] = [part for part in assistant["blocks"] if part.get("type") == "tool_result"
                                 and part.get("name") == "place_html"]
                await page.screenshot(path=out / "composer-terminal.jpg", type="jpeg", quality=87,
                                      mask=[page.get_by_test_id("ws-balance")], mask_color="#eee")
                evidence.update(terminal=terminal, completion_visible=completion_visible,
                                completion_persisted=completion_persisted,
                                actual_composer_result_text=completion_row,
                                actual_tool_result={"status": html_result["status"], "text": html_result["text"]})
                project_endpoint = urljoin(app_url, f"/api/comfyart/projects/{project}")
                if must_reject:
                    assert html_result["status"] == "error"
                    assert "model_saw_place_html_rejection" in evidence
                    assert terminal["status"] != "done" and terminal["stop"]["sub"] == "self_check_failed"
                    assert not completion_visible and not completion_persisted
                    assert dispatches == []
                    assert await page.locator("iframe.ca-embed__html").count() == 0
                    assert await page.evaluate("() => window.__caEditor.getCurrentPageShapes().filter(s => s.type === 'ca-html').length") == 0
                    saved_project = (await (await page.request.get(project_endpoint)).json())["document"]["store"]
                    assert not [shape for shape in saved_project.values() if shape.get("type") == "ca-html"]
                    evidence["persisted_html_shape_count"] = 0
                    evidence["live_html_shape_count"] = 0
                else:
                    assert terminal["status"] == "done" and completion_visible
                    assert html_result["status"] == "success"
                    assert json.loads(html_result["text"]) == evidence["real_place_html_tool_result"]
                    if CONTRACT:
                        assert dispatches == [{"bound_shape": sealed_shapes["b"], "bound_sha256": ROLES["b"]["sha256"],
                                               "inline_image_present": True}]
                        [durable_proof] = [part for part in assistant["blocks"] if part.get("type") == "reviewed_html_receipt"]
                        assert durable_proof == {"type": "reviewed_html_receipt", **evidence["real_place_html_tool_result"]["reviewed_html"]}
                        evidence["persisted_approved_slot_receipt"] = durable_proof

                if not must_reject:
                    shape_id = evidence["real_place_html_tool_result"]["id"]
                    if CONTRACT:
                        native_markup = await page.evaluate("id => window.__caEditor.getShape(id).props.html", shape_id)
                        digest = text_digest(native_markup)
                        native = page.locator("iframe.ca-embed__html")
                        await pw.expect(native).to_have_attribute("sandbox", REVIEW_SANDBOX)
                        assert text_digest(await iframe_markup(page, native)) == digest
                        async with page.expect_download() as completed_download:
                            await page.get_by_title("Download", exact=True).press("Enter")
                        download = await completed_download.value
                        downloaded_markup = (await download.path()).read_bytes()
                        assert sha256(downloaded_markup).hexdigest() == digest
                        evidence["viewport_checks"] = await verify_preview(page, "", native_markup)
                        partial = {"actual_live_markup_sha256": digest, "download_matches_live_html": True,
                                   "viewport_checks": evidence["viewport_checks"], "terminal": terminal,
                                   "native_place_html_dispatches": dispatches}
                        (out / "live-preview-proof.json").write_text(json.dumps(partial, indent=2) + "\n")
                        until = asyncio.get_running_loop().time() + 30
                        while asyncio.get_running_loop().time() < until:
                            snapshot = await page.request.get(project_endpoint, headers={"Cache-Control": "no-cache"})
                            if snapshot.ok:
                                snapshot_data = (await snapshot.json())["document"]["store"]
                                project_shape = snapshot_data.get(shape_id)
                                if project_shape and project_shape["props"].get("reviewedHtml") is True:
                                    break
                            await asyncio.sleep(.25)
                        else:
                            raise AssertionError("Verified HTML appeared on the canvas, but persisted project GET never acquired its shape")
                        stored_markup = project_shape["props"]["html"]
                        assert text_digest(stored_markup) == digest
                        evidence["saved_html_sha256"] = digest
                        evidence["download_matches_saved_html"] = True
                    else:
                        stored_markup = None
                        evidence["viewport_checks"] = await verify_preview(page, "", stored_markup)

            if CONTRACT and not must_reject:
                ws_forward.clear()
                cold, page = await context()
                async with cold:
                    await page.goto(project_url)
                    cold_project, _ = await _bind_open_project(page)
                    assert cold_project == project
                    await page.wait_for_function("id => window.__caEditor?.getShape(id)?.type === 'ca-html'",arg=shape_id)
                    await page.evaluate("""id => {
                        const ed=window.__caEditor; ed.select(id); ed.zoomToSelection({animation:{duration:0}});
                    }""", shape_id)
                    actual = await page.evaluate("id => window.__caEditor.getShape(id).props.html", shape_id)
                    assert text_digest(actual) == evidence["saved_html_sha256"]
                    native = page.locator("iframe.ca-embed__html")
                    await pw.expect(native).to_have_attribute("sandbox", REVIEW_SANDBOX)
                    assert text_digest(await iframe_markup(page, native)) == evidence["saved_html_sha256"]
                    evidence["cold_reopen_same_project_and_html"] = True
                    evidence["cold_viewport_checks"] = await verify_preview(page, "cold-", stored_markup)

            assert not mock_ws["quotes"] and not mock_ws["submits"] and not upstream_uploads
            assert not [path for method, path in opened if method == "POST" and path.endswith("/wavespeed/run")]
            status = "rejected_before_placement" if must_reject else (
                "pass_correct_source" if CONTRACT else "reproduced_wrong_source_claim"
            )
            receipt = {
                "status": status, "scenario": scenario, "contract_requested": CONTRACT,
                "pins": dict(zip(("head", "tree", "dist"), os.environ["KURO_PINS"].split(), strict=True)),
                "scope": "Existing ComfyArt media, imported ZIP, cold same-history continuation and the actual Local LLM runtime, with deterministic loopback model replies",
                "skill_id": SKILL_ID, "zip_sha256": sha256(package).hexdigest(), "manifest_is_text_only": True,
                "model_steps": local_model["calls"], "assets_in_option_order": ROLES,
                "project_canvas_had_both_actual_pngs": True, "other_actual_page_assets": SUPPLEMENTAL, "preselection_count": 0,
                "answer_http_status": response.status, "qa_selected": ["b"], "qa_option_reasons": REASONS,
                "option_reasons_persisted_after_cold_context": True, "second_turn_uses_historical_review_as_context": True,
                "reopened_source_matches_selected_shape_and_original": True, "reopened_selected_sha256": evidence["selected_digest"],
                "actual_language_request_history": evidence["actual_language_request_history"],
                "planner_supplied_option": rendered_option,
                "actual_cold_canvas_b_shape": sealed_shapes["b"],
                "actual_cold_canvas_a_shape": sealed_shapes["a"],
                "placed_source_matches_persisted_selection": None if must_reject else rendered_option == "b",
                "real_place_html_tool_status": html_result["status"],
                "application_terminal": terminal,
                "explicit_continue_same_chat": True,
                "native_place_html_dispatches": dispatches,
                "supplier_quote_calls": 0, "supplier_media_uploads": 0, "supplier_jobs": 0, "new_supplier_spend_usd": 0,
            }
            receipt.update({key: value for key, value in evidence.items() if key != "routes"})
            (out / "receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")
        finally:
            await browser.close()
