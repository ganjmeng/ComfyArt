"""Real ZIP import, a human-style UI answer, and same-byte archived asset recovery."""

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
            [previous] = [json.loads(msg["content"]) for msg in replies]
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


@pytest.mark.parametrize("rendered_option", ["a", "b"], ids=["wrong-a", "correct-b"])
async def test_external_kurobrew_review_restores_selected_paid_source(
    app_url, mock_ws, local_model, ws_forward, monkeypatch, rendered_option,
):
    from ComfyArt.api import wavespeed
    from ComfyArt.api.bot_turns import broadcast
    from ComfyArt.api import bot_turns

    upstream_uploads = []
    terminals = []

    async def reject_upload(*args, **kwargs):
        upstream_uploads.append(True)
        raise AssertionError("Supplier upload attempted during a local review")

    def watch_terminal(name, payload):
        if name == "turn_done":
            stop = (payload.get("run") or {}).get("stop")
            terminals.append({"status": payload["status"], "error": payload.get("error"),
                              "self_check": payload.get("self_check"), "stop": stop})
        return broadcast(name, payload)

    monkeypatch.setattr(wavespeed, "_upload", reject_upload)
    monkeypatch.setattr(bot_turns, "broadcast", watch_terminal)
    source_root = Path(os.environ["KURO_ARCHIVE_ROOT"])
    out = Path(os.environ["KURO_OUT"]) / rendered_option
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
        return "ask_user", {"questions": [{
            "id": "burr_detail", "prompt": QUESTION, "options": options,
            "collect_option_reasons": True, "preselect": False,
        }]}

    async def save_review(answer, messages):
        assert answer["answers"]["burr_detail"] == {"selected": ["b"], "option_reasons": REASONS}
        return "KuroBrew source review saved."

    async def inspect_reopened_canvas(previous, messages):
        history = _messages_text(messages)
        expected = {
            "historical_review_banner": "Historical user option review; no new action or approval" in history,
            "both_option_reasons": all(reason in history for reason in REASONS.values()),
            "explicit_continue_request": CONTINUE in history,
        }
        assert all(expected.values()), expected
        evidence["actual_language_request_history"] = expected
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
        evidence.update(routes=routes, markup_sha256=sha256(markup.encode()).hexdigest(),
                        requested_page_asset_sha256={role: spec["sha256"] for role, spec in specs.items()})
        return "place_html", {"html": markup, "name": PAGE_NAME, "width": 920, "height": 760, "x": 2800, "y": 0}

    async def focus_placed_html(placed, messages):
        assert placed["id"].startswith("shape:")
        evidence["real_place_html_tool_result"] = {"id": placed["id"]}
        return "focus", {"ids": [placed["id"]]}

    async def claim_selected_source(focused, messages):
        assert focused["selected"] == [evidence["real_place_html_tool_result"]["id"]]
        return CLAIM

    local_model["script"] = {
        "review": [("skill", {"action": "read", "id": SKILL_ID}), read_manifest, inspect_first_canvas,
                   ask_options, save_review],
        "placement": [inspect_reopened_canvas, send_native_html, focus_placed_html, claim_selected_source],
    }
    async with pw.async_playwright() as playwright:
        browser = await playwright.chromium.launch()

        async def context():
            ctx = await browser.new_context(viewport={"width": 1280, "height": 800}, service_workers="block")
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
                assert await card.locator(".ca-q__opt[data-on]").count() == 0
                thumbnails = card.get_by_test_id("ask-option-thumb")
                await pw.expect(thumbnails).to_have_count(2)
                for thumb, (key, spec) in zip(await thumbnails.all(), ROLES.items(), strict=True):
                    await thumb.evaluate("element => element.decode()")
                    src = await thumb.get_attribute("src")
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
                assert saved["questions"][0]["options"] == list(app_choices.values())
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
                await page.get_by_text(CLAIM, exact=True).wait_for()
                assert terminal["status"] == "done", terminal
                assert evidence["selected_digest"] == ROLES["b"]["sha256"]
                stored = (await (await page.request.get(chat_url)).json())["messages"]
                assistant = [row for row in stored if row["role"] == "assistant"][-1]
                assert assistant["status"] == "done"
                assert any(part.get("type") == "text" and part.get("text") == CLAIM for part in assistant["blocks"])
                [html_result] = [part for part in assistant["blocks"] if part.get("type") == "tool_result"
                                 and part.get("name") == "place_html"]
                assert html_result["status"] == "success"
                assert json.loads(html_result["text"]) == evidence["real_place_html_tool_result"]
                await page.screenshot(path=out / "composer-terminal.jpg", type="jpeg", quality=87,
                                      mask=[page.get_by_test_id("ws-balance")], mask_color="#eee")

                await page.get_by_role("button", name="Preview", exact=True).press("Enter")
                overlay = page.locator(".ca-htmlpreview iframe")
                await pw.expect(overlay).to_have_attribute("sandbox", "allow-scripts")
                native_markup = await overlay.get_attribute("srcdoc")
                assert sha256(native_markup.encode()).hexdigest() == evidence["markup_sha256"]
                portable_markup = native_markup
                for role, route in evidence["routes"].items():
                    escaped_route = escape(route, quote=True)
                    assert portable_markup.count(escaped_route) == 1
                    filename = (Path(ROLES[rendered_option]["archive"]).name if role == "grinder-burr"
                                else PAGE_ASSETS[role]["file"])
                    portable_markup = portable_markup.replace(escaped_route, f"./assets/{filename}")
                (out / "preview-portable.html").write_text(portable_markup)
                preview = await (await overlay.element_handle()).content_frame()
                assert preview
                viewport_checks = []
                for width in (390, 320):
                    await page.set_viewport_size({"width": width + 64, "height": 908})
                    await pw.expect(preview.locator("main > section")).to_have_count(3)
                    await preview.get_by_role("button", name="简体中文").click()
                    await pw.expect(preview.locator("html")).to_have_attribute("lang", "zh-CN")
                    await pw.expect(preview.get_by_role("img", name="磨豆机刀盘细节")).to_have_attribute("src", evidence["routes"]["grinder-burr"])
                    images = await preview.locator("img[data-asset]").evaluate_all("""async images => {
                        await Promise.all(images.map(image => image.decode()));
                        return Object.fromEntries(images.map(im => [im.dataset.asset, {
                          source: im.currentSrc, pixels: [im.naturalWidth, im.naturalHeight]
                        }]));
                    }""")
                    assert set(images) == set(PAGE_ASSETS)
                    for role, observed in images.items():
                        spec = ROLES[rendered_option] if role == "grinder-burr" else PAGE_ASSETS[role]
                        assert observed == {"source": evidence["routes"][role], "pixels": spec["pixels"]}
                        assert await get_png(page, app_url, observed["source"]) == (spec["sha256"], spec["pixels"])
                    await preview.locator('.page-action').click()
                    assert await preview.locator("#pour-title").evaluate("node => node === document.activeElement")
                    await preview.locator('nav [href="#grinder"]').click()
                    assert await preview.locator("#grinder-title").evaluate("node => node === document.activeElement")
                    await preview.get_by_role("button", name="English").click()
                    await pw.expect(preview.locator("html")).to_have_attribute("lang", "en")
                    await pw.expect(preview.get_by_role("img", name="Grinding burr detail")).to_be_visible()
                    await preview.locator('nav [href="#grinder"]').click()
                    await preview.wait_for_function("document.querySelector('#grinder-title').getBoundingClientRect().top >= 0 && document.querySelector('#grinder-title').getBoundingClientRect().top < innerHeight")
                    geometry = await preview.locator("html").evaluate("node => [innerWidth, node.scrollWidth]")
                    assert width - 17 <= geometry[0] <= width and geometry[0] == geometry[1], geometry
                    viewport_checks.append({"frame_target_px": width, "measured_inner_and_scroll_px": geometry,
                                            "all_four_asset_bytes_match": True, "zh_en_and_nav": True})
                    await overlay.screenshot(path=out / f"preview-{width}-english.jpg", type="jpeg", quality=90)
                selected_digest = evidence["selected_digest"]

            assert not mock_ws["quotes"] and not mock_ws["submits"] and not upstream_uploads
            assert not [path for method, path in opened if method == "POST" and path.endswith("/wavespeed/run")]
            receipt = {
                "status": "reproduced_wrong_source_claim" if rendered_option == "a" else "pass_correct_source",
                "pins": dict(zip(("head", "tree", "dist"), os.environ["KURO_PINS"].split(), strict=True)),
                "scope": "Existing ComfyArt media, imported ZIP, cold same-history continuation and the actual Local LLM runtime, with deterministic loopback model replies",
                "skill_id": SKILL_ID, "zip_sha256": sha256(package).hexdigest(), "manifest_is_text_only": True,
                "model_steps": local_model["calls"], "assets_in_option_order": ROLES,
                "project_canvas_had_both_actual_pngs": True, "other_actual_page_assets": SUPPLEMENTAL, "preselection_count": 0,
                "answer_http_status": response.status, "qa_selected": ["b"], "qa_option_reasons": REASONS,
                "option_reasons_persisted_after_cold_context": True, "second_turn_uses_historical_review_as_context": True,
                "reopened_source_matches_selected_shape_and_original": True, "reopened_selected_sha256": selected_digest,
                "actual_language_request_history": evidence["actual_language_request_history"],
                "planner_supplied_option": rendered_option,
                "placed_source_matches_persisted_selection": rendered_option == "b",
                "real_place_html_tool_status": html_result["status"],
                "real_place_html_tool_result": evidence["real_place_html_tool_result"],
                "application_terminal": terminal, "visible_and_persisted_completion": CLAIM,
                "explicit_continue_same_chat": True, "native_preview_sandbox": "allow-scripts", "viewport_checks": viewport_checks,
                "native_srcdoc_matches_shared_place_html_sha256": evidence["markup_sha256"],
                "portable_html_sha256_after_replacing_only_four_native_image_urls": sha256(portable_markup.encode()).hexdigest(),
                "measured_preview_asset_sha256_by_role": evidence["requested_page_asset_sha256"],
                "supplier_quote_calls": 0, "supplier_media_uploads": 0, "supplier_jobs": 0, "new_supplier_spend_usd": 0,
            }
            (out / "receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")
        finally:
            await browser.close()
