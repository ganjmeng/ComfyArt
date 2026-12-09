"""Real ZIP import, a human-style UI answer, and same-byte archived asset recovery."""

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

from PIL import Image
import pytest

from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_ask_card_960 import agent, no_paid_keys, ws_forward  # noqa: F401
from test_e2e_create_entry_650 import _listing
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_skill_param_guard_e2e_956_957 import _call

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
CONTINUE = "Continue my saved KuroBrew source review and place the bilingual page preview with the source I chose."
HISTORICAL_PREFIX = "[Historical user option review; no new action or approval: "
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


def history_choices(turn):
    reviews = []
    for row in turn.history:
        for line in row.get("text", "").splitlines():
            if line.startswith(HISTORICAL_PREFIX):
                assert line.endswith("]")
                reviews.append(json.loads(line[len(HISTORICAL_PREFIX):-1]))
    [review] = [item for item in reviews if item["question_id"] == "burr_detail"]
    return review["choices"]


async def test_external_kurobrew_review_restores_selected_paid_source(app_url, mock_ws, agent, ws_forward, monkeypatch):
    from ComfyArt.api import wavespeed
    from ComfyArt.bot.providers import BotEvent

    expect_handoff = os.environ["KURO_EXPECT"] == "present"
    upstream_uploads = []

    async def reject_upload(*args, **kwargs):
        upstream_uploads.append(True)
        raise AssertionError("Supplier upload attempted during a local review")

    monkeypatch.setattr(wavespeed, "_upload", reject_upload)
    source_root = Path(os.environ["KURO_ARCHIVE_ROOT"])
    out = Path(os.environ["KURO_OUT"])
    package = make_zip()
    (out / f"{SKILL_ID}.zip").write_bytes(package)
    app_choices = {}
    browser_state = {}
    sealed_shapes = {}
    opened = []
    result_ready = asyncio.Event()
    planner_errors = []

    async def steps(a, turn, emit):
        if not hasattr(a, "review_answer"):
            selected = re.search(r"with action='read' and id='([^']+)'", turn.user_text)
            assert selected and selected.group(1) == SKILL_ID
            skill = await _call(a, emit, "skill", {"action": "read", "id": SKILL_ID}, 1)
            assert skill["id"] == SKILL_ID and skill["instructions"].strip() == INSTRUCTIONS
            manifest = await _call(a, emit, "skill", {"action": "read", "id": SKILL_ID, "path": "review.json"}, 2)
            assert json.loads(manifest["content"]) == {"review_options": ROLES, "page_roles": PAGE_ASSETS}
            canvas = await _call(a, emit, "get_canvas", {}, 3)
            images = {shape["id"]: shape for shape in canvas["shapes"] if shape["type"] == "image"}
            assert set(images) == set(sealed_shapes.values())
            options = [{"id": key, "label": spec["label"], "image_url": images[sealed_shapes[key]]["url"]}
                       for key, spec in ROLES.items()]
            app_choices.update((option["id"], option) for option in options)
            a.review_answer = await _call(a, emit, "ask_user", {"questions": [{
                "id": "burr_detail", "prompt": QUESTION, "options": options,
                "collect_option_reasons": True, "preselect": False,
            }]}, 4)
            await emit(BotEvent(t="delta", text="KuroBrew source review saved."))
        else:
            assert CONTINUE in turn.user_text
            choices = history_choices(turn)
            assert [{name: item[name] for name in ("id", "label", "reason", "selected")}
                    for item in choices] == [
                {"id": role, "label": spec["label"], "reason": REASONS[role], "selected": role == "b"}
                for role, spec in ROLES.items()
            ]
            assert all(set(item) <= {"id", "label", "reason", "selected", "image_shape_id"} for item in choices)
            [selected] = [item for item in choices if item["selected"]]
            assert not any("image_shape_id" in item for item in choices if not item["selected"])
            a.history_ref_count = sum(len(row.get("refs", [])) for row in turn.history)
            assert a.history_ref_count == browser_state["persisted_media_ref_count"]
            a.auto_overview_attachment_count = len(turn.attachments)
            a.selected_anchor_present = "image_shape_id" in selected
            a.history_choices_redacted = [
                {key: value for key, value in item.items() if key != "image_shape_id"}
                | {"image_shape_id_present": "image_shape_id" in item}
                for item in choices
            ]
            if not expect_handoff:
                assert not a.selected_anchor_present
                await emit(BotEvent(t="delta", text="QA stop: the saved decision has no canvas image identity."))
                return

            # No labels, saved ask endpoint, cached URL, or stored original B shape
            # participates in routing this selected image.
            selected_shape = selected["image_shape_id"]
            assert selected_shape.startswith("shape:")
            canvas = await _call(a, emit, "get_canvas", {}, 5)
            assert not [shape for shape in canvas["shapes"] if shape["type"] == "ca-html"]
            images = {shape["id"]: shape for shape in canvas["shapes"] if shape["type"] == "image"}
            a.reopened_image_count = len(images)
            page = browser_state["page"]
            selected_url = images[selected_shape]["url"]
            selected_digest, selected_pixels = await get_png(page, app_url, selected_url)
            assert (selected_digest, selected_pixels) == (PAGE_ASSETS["grinder-burr"]["sha256"], PAGE_ASSETS["grinder-burr"]["pixels"])
            a.selected_history_id = selected_shape
            routes = {"grinder-burr": owned_url(app_url, selected_url)}
            for role, spec in SUPPLEMENTAL.items():
                source = images[sealed_shapes[role]]["url"]
                assert await get_png(page, app_url, source) == (spec["sha256"], spec["pixels"])
                routes[role] = owned_url(app_url, source)
            # Keep random local port, asset URLs, and generated srcdoc out of public evidence.
            temp = Path(os.environ["TMPDIR"])
            route_file = temp / "page-routes.json"
            route_file.write_text(json.dumps(routes))
            html_file = temp / "kurobrew-preview.html"
            subprocess.run([sys.executable, str(FROZEN_PAGE / "build.py"), str(html_file),
                            "--routes", str(route_file)], check=True, capture_output=True, text=True)
            markup = html_file.read_text()
            a.routes = routes
            a.markup_sha256 = sha256(markup.encode()).hexdigest()
            a.selected_digest = selected_digest
            a.preview = await _call(a, emit, "place_html", {
                "html": markup, "name": PAGE_NAME, "width": 920, "height": 760, "x": 2800, "y": 0,
            }, 6)
            assert a.preview["id"].startswith("shape:")
            await _call(a, emit, "focus", {"ids": [a.preview["id"]]}, 7)
            await emit(BotEvent(t="delta", text="KuroBrew page preview placed."))

    async def checked_steps(a, turn, emit):
        is_continuation = hasattr(a, "review_answer")
        try:
            await steps(a, turn, emit)
        except Exception as exc:
            planner_errors.append(exc)
            raise
        finally:
            if is_continuation:
                result_ready.set()

    agent.steps = checked_steps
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
                await page.locator(".ca-composer").get_by_text(agent.label, exact=True).wait_for()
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
                assert agent.review_answer["answers"]["burr_detail"] == expected_answer
                chat_url, ask_path = response.url.rsplit("/asks/", 1)
                title = (await (await page.request.get(chat_url)).json())["chat"]["title"]
                project_url = page.url

            await browser.close()
            ws_forward.clear()
            browser = await playwright.chromium.launch()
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
                browser_state["page"] = page
                browser_state["persisted_media_ref_count"] = sum(
                    block.get("type") in {"image", "video", "audio"}
                    for row in records if row["role"] in {"user", "assistant"}
                    for block in row["blocks"]
                )
                results_before_continue = len(agent.results)
                composer = page.locator(".ca-composer__input")
                await composer.fill(CONTINUE)
                async with page.expect_response(lambda reply: reply.url.endswith("/send")) as continued:
                    await composer.press("Enter")
                continue_response = await continued.value
                assert continue_response.ok and continue_response.url == chat_url + "/send"
                await asyncio.wait_for(result_ready.wait(), 20)
                if planner_errors:
                    raise planner_errors[0]
                if not expect_handoff:
                    await page.get_by_text("QA stop: the saved decision has no canvas image identity.", exact=True).wait_for()
                    assert len(agent.results) == results_before_continue
                    assert await page.locator(".ca-htmlpreview iframe").count() == 0
                    assert await page.evaluate('() => !window.__caEditor.getCurrentPageShapes().some(shape => shape.type === "ca-html")')
                    await page.get_by_text("QA stop: the saved decision has no canvas image identity.", exact=True).screenshot(path=out / "no-selected-source.jpg", type="jpeg", quality=90)
                    selected_digest = None
                    viewport_checks = []
                    portable_markup = None
                else:
                    await page.get_by_text("KuroBrew page preview placed.", exact=True).wait_for()
                    assert agent.reopened_image_count == len(sealed_shapes)
                    assert agent.selected_history_id == sealed_shapes["b"]
                    assert agent.selected_digest == ROLES["b"]["sha256"]

                    await page.get_by_role("button", name="Preview", exact=True).press("Enter")
                    overlay = page.locator(".ca-htmlpreview iframe")
                    await pw.expect(overlay).to_have_attribute("sandbox", "allow-scripts")
                    native_markup = await overlay.get_attribute("srcdoc")
                    assert sha256(native_markup.encode()).hexdigest() == agent.markup_sha256
                    portable_markup = native_markup
                    for role, route in agent.routes.items():
                        escaped_route = escape(route, quote=True)
                        assert portable_markup.count(escaped_route) == 1
                        portable_markup = portable_markup.replace(escaped_route, f"./assets/{PAGE_ASSETS[role]['file']}")
                    portable = out / "preview-portable.html"
                    subprocess.run([sys.executable, str(FROZEN_PAGE / "build.py"), str(portable),
                                    "--asset-base", "./assets"], check=True, capture_output=True, text=True)
                    assert portable.read_bytes() == portable_markup.encode()
                    preview = await (await overlay.element_handle()).content_frame()
                    assert preview
                    viewport_checks = []
                    for width in (390, 320):
                        await page.set_viewport_size({"width": width + 64, "height": 908})
                        await pw.expect(preview.locator("main > section")).to_have_count(3)
                        await preview.get_by_role("button", name="简体中文").click()
                        await pw.expect(preview.locator("html")).to_have_attribute("lang", "zh-CN")
                        await pw.expect(preview.get_by_role("img", name="磨豆机刀盘细节")).to_have_attribute("src", agent.routes["grinder-burr"])
                        images = await preview.locator("img[data-asset]").evaluate_all("""async images => {
                            await Promise.all(images.map(image => image.decode()));
                            return Object.fromEntries(images.map(im => [im.dataset.asset, {
                              source: im.currentSrc, pixels: [im.naturalWidth, im.naturalHeight]
                            }]));
                        }""")
                        assert set(images) == set(PAGE_ASSETS)
                        for role, observed in images.items():
                            spec = PAGE_ASSETS[role]
                            assert observed == {"source": agent.routes[role], "pixels": spec["pixels"]}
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
                    selected_digest = agent.selected_digest

            assert not mock_ws["quotes"] and not mock_ws["submits"] and not upstream_uploads
            assert not [path for method, path in opened if method == "POST" and path.endswith("/wavespeed/run")]
            receipt = {
                "status": "candidate_handoff_passed" if expect_handoff else "baseline_gap_reproduced", "pins": dict(zip(("head", "tree", "dist"), os.environ["KURO_PINS"].split(), strict=True)),
                "scope": "Existing ComfyArt media; external ZIP and review, cold same-history explicit continuation, native sandbox preview with a scripted MCP test planner",
                "skill_id": SKILL_ID, "zip_sha256": sha256(package).hexdigest(), "manifest_is_text_only": True,
                "tools": [name for name, _ in agent.results],
                "cold_second_turn_tools": [name for name, _ in agent.results[results_before_continue:]], "assets_in_option_order": ROLES,
                "project_canvas_had_both_actual_pngs": True, "other_actual_page_assets": SUPPLEMENTAL, "preselection_count": 0,
                "answer_http_status": response.status, "qa_selected": ["b"], "qa_option_reasons": REASONS,
                "option_reasons_persisted_after_cold_context": True, "second_turn_uses_historical_review_as_context": True,
                "reopened_source_matches_selected_shape_and_original": expect_handoff, "reopened_selected_sha256": selected_digest,
                "runtime_asset_authorization_enforcement_tested": False,
                "second_turn_public_safe_choices": agent.history_choices_redacted,
                "selected_history_shape_id_present": agent.selected_anchor_present,
                "selected_history_shape_id_matches_actual_b": expect_handoff,
                "unselected_history_shape_id_present": False,
                "existing_history_ref_count": agent.history_ref_count,
                "review_added_history_refs": False,
                "automatic_canvas_overview_attachment_count": agent.auto_overview_attachment_count,
                "asks_api_used_for_source_selection": False,
                "selected_source_anchored_only_by_turn_history_shape_id": expect_handoff,
                "cold_new_chromium_process_then_resumed_saved_chat": True,
                "explicit_continue_same_chat": True, "native_preview_sandbox": "allow-scripts" if expect_handoff else None, "viewport_checks": viewport_checks,
                "native_srcdoc_matches_shared_place_html_sha256": getattr(agent, "markup_sha256", None),
                "portable_html_sha256_after_replacing_only_four_native_image_urls": sha256(portable_markup.encode()).hexdigest() if portable_markup else None,
                "measured_preview_asset_sha256_by_role": {role: spec["sha256"] for role, spec in PAGE_ASSETS.items()} if expect_handoff else {},
                "supplier_quote_calls": 0, "supplier_media_uploads": 0, "supplier_jobs": 0, "new_supplier_spend_usd": 0,
            }
            (out / "receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")
        finally:
            await browser.close()
