"""Run the shared #1245 option review through a genuinely imported ZIP skill."""

import errno
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from zipfile import ZipFile, ZipInfo
from urllib.parse import urljoin

from cover_native import make_cover

from test_a_class_fullapp_e2e_911 import _bind_open_project
from test_e2e_ask_card_960 import agent, no_paid_keys, ws_forward  # noqa: F401
from test_e2e_create_entry_650 import _listing
from test_e2e_comment_edit import app_url, mock_ws, pw, pytestmark  # noqa: F401
from test_skill_param_guard_e2e_956_957 import _call


SKILL_ID = "yebai-option-review-qa"
SKILL_TITLE = "YEBAI Direction Review QA"
SKILL_DESCRIPTION = "Compare existing design directions and preserve a reason for each."
SOURCE_MARKER = "Review the three archival YEBAI LAB frames without altering the source artwork."
SKILL_BODY = SOURCE_MARKER + "\nRead review.json, ask the single review question, then stop.\n"
LABELS = ["Micro-line Archive", "Darkroom Field", "Field Notes White"]
NOTES = {
    "a": "Too many competing details for a small avatar.",
    "b": "The wordmark is easiest to scan at cover size.",
    "c": "The light board suits a quieter campaign with more room for product detail.",
}
REAL_SHA256 = (
    "57e37bc50c315e5ea6f834988bd251457821765722c96810743daeccaef0984e",
    "bc78272a636079d388c14b2367b2704fb95e565681f494fa6c1842709b576366",
    "8d6664cb8425ac08738dec23a77692b4946d539697b608e686bf92798ab336a2",
)


def make_zip(options):
    definition = ("---\n"
                  f"name: {SKILL_TITLE}\ndescription: {SKILL_DESCRIPTION}\n"
                  "---\n\n" + SKILL_BODY)
    question = {"id": "direction", "prompt": "Which direction should we take forward?",
                "options": options, "collect_option_reasons": True, "preselect": False}
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        archive.writestr(ZipInfo(f"{SKILL_ID}/SKILL.md"), definition)
        archive.writestr(ZipInfo(f"{SKILL_ID}/review.json"), json.dumps({"questions": [question]}))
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


async def test_skill_option_reasons_reopen_with_the_original_directions(app_url, mock_ws, agent, ws_forward, monkeypatch):
    import folder_paths
    from ComfyArt.api import mcp_commands, wavespeed
    from ComfyArt.bot.providers import BotEvent

    attempted_uploads = []
    monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))

    async def no_media_upload(*args, **kwargs):
        attempted_uploads.append(True)
        raise AssertionError("Supplier upload is out of scope")

    monkeypatch.setattr(wavespeed, "_upload", no_media_upload)
    proofs = Path(os.environ["REVIEW_BOARD_DIR"])
    captures = Path(os.environ["REVIEW_SHOT_OUT"])
    options = []
    expected_sha = []
    file_links = []
    for i, (choice_id, label) in enumerate(zip("abc", LABELS, strict=True), 1):
        name = f"review-direction-{i}.png"
        local = folder_paths.STATE["base"] / "output" / name
        raw = proofs / f"board-{i:02}.png"
        try:
            os.link(raw, local)
            file_links.append("hardlink")
        except OSError as error:
            if error.errno != errno.EXDEV:
                raise
            local.symlink_to(raw.resolve(strict=True))
            file_links.append("readonly_archive_symlink")
        assert os.path.samefile(raw, local)
        expected_sha.append(sha256(local.read_bytes()).hexdigest())
        options.append({"id": choice_id, "label": label, "image_url": "/api/view?type=output&filename=" + name})
    assert tuple(expected_sha) == REAL_SHA256
    package = make_zip(options)
    (captures / f"{SKILL_ID}.zip").write_bytes(package)
    observed = {}
    opened = []

    async def steps(a, turn, emit):
        if not hasattr(a, "review_answer"):
            selected = re.search(r"with action='read' and id='([^']+)'", turn.user_text)
            assert selected and selected.group(1) == SKILL_ID
            definition = await _call(a, emit, "skill", {"action": "read", "id": selected.group(1)}, 1)
            assert definition["id"] == SKILL_ID and definition["name"] == SKILL_TITLE
            assert definition["instructions"].strip() == SKILL_BODY.strip()
            assert "review.json" in definition["files"]
            recipe = await _call(a, emit, "skill", {"action": "read", "id": definition["id"], "path": "review.json"}, 2)
            assert recipe["id"] == SKILL_ID and recipe["path"] == "review.json"
            observed["skill_in_turn"] = selected.group(1)
            observed["instructions_from_skill_read"] = definition["instructions"]
            observed["bundled_question_read"] = True
            a.review_answer = await _call(a, emit, "ask_user", json.loads(recipe["content"]), 3)
            await emit(BotEvent(t="delta", text="Direction review saved."))
        else:
            a.reopened_history = turn.history
            await emit(BotEvent(t="delta", text="Earlier direction review found."))

    agent.steps = steps
    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            async with await browser.new_context(viewport={"width": 1280, "height": 800},
                                                       service_workers="block") as ctx:
                await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
                await ctx.add_init_script("localStorage.setItem('comfyart.lang','en')")
                page = await ctx.new_page()
                await page.route("**/api/userdata?dir=*", _listing)
                def record(request):
                    if request.method not in {"GET", "HEAD"}:
                        opened.append((request.method, re.sub(r"^https?://[^/]+", "", request.url).split("?")[0]))
                ctx.on("request", record)
                page.set_default_timeout(12000)
                await page.goto(app_url)
                await import_external(page, package)
                await page.wait_for_function("!!window.__caEditor && new URL(location.href).searchParams.has('project')")
                await page.locator(".lm-loader").wait_for(state="hidden")
                await page.locator(".ca-composer").get_by_text(agent.label, exact=True).wait_for()
                await _bind_open_project(page)
                composer = page.locator(".ca-composer__input")
                await composer.fill("Compare our three archived design directions.")
                async with page.expect_response(lambda response: response.url.endswith("/send")) as send:
                    await composer.press("Enter")
                sent = await send.value
                assert sent.ok and sent.request.post_data_json["skill_id"] == SKILL_ID
                observed["skill_sent_from_composer"] = sent.request.post_data_json["skill_id"]
                card = page.locator('[data-testid="question-dock"] .ca-q')
                try:
                    await card.wait_for()
                except Exception:
                    safe_calls = [{"tool": name, "result_fields": list(result),
                                   "diagnostic": result.get("raw") if set(result) == {"raw"} else None}
                                  for name, result in agent.results]
                    (captures / "blocked-stage.json").write_text(json.dumps({
                        "skill_sent_from_composer": observed["skill_sent_from_composer"],
                        "tools": safe_calls,
                    }, indent=2) + "\n")
                    raise
                assert await card.locator(".ca-q__opt[data-on]").count() == 0
                thumbnails = card.get_by_test_id("ask-option-thumb")
                await pw.expect(thumbnails).to_have_count(3)
                for thumb, expected in zip(await thumbnails.all(), expected_sha, strict=True):
                    await thumb.evaluate("e => e.decode()")
                    src = await thumb.get_attribute("src")
                    image = await page.request.get(urljoin(page.url, src))
                    assert image.ok and sha256(await image.body()).hexdigest() == expected

                await card.locator(".ca-q__opt").get_by_text(LABELS[1], exact=True).click()
                await card.get_by_text("Option reasons (optional)", exact=True).click()
                for label, note in zip(LABELS, NOTES.values(), strict=True):
                    await card.get_by_role("textbox", name=label, exact=True).fill(note)
                async with page.expect_response(lambda response: response.url.endswith("/answer")) as pending:
                    await card.locator(".ca-q__submit").click()
                response = await pending.value
                assert response.status == 202
                assert response.request.post_data_json["answers"]["direction"] == {
                    "selected": ["b"], "option_reasons": NOTES,
                }
                await page.get_by_text("Direction review saved.", exact=True).wait_for()
                assert agent.review_answer["answers"]["direction"]["option_reasons"] == NOTES

                chat_url, ask_path = response.url.rsplit("/asks/", 1)
                original_chat = await page.request.get(chat_url)
                title = (await original_chat.json())["chat"]["title"]
                url = page.url
                await page.close()
                ws_forward.clear()
                page = await ctx.new_page()
                await page.goto(url)
                await page.get_by_title("Chat History", exact=True).click()
                await page.locator(".ca-history__item").filter(has_text=title).click()
                bubble = page.get_by_test_id("ask-answer-bubble")
                await pw.expect(bubble).to_contain_text("Selected " + LABELS[1])
                await pw.expect(bubble).to_contain_text("Passed over " + LABELS[0])
                await pw.expect(bubble).to_contain_text("Passed over " + LABELS[2])
                for note in NOTES.values():
                    await pw.expect(bubble).to_contain_text(note)
                assert await page.locator('[data-testid="question-dock"] .ca-q').count() == 0
                saved_chat = await page.request.get(chat_url)
                records = (await saved_chat.json())["messages"]
                skill_blocks = [block for row in records for block in row["blocks"] if block.get("type") == "skill"]
                assert len(skill_blocks) == 1 and skill_blocks[0]["skill_id"] == SKILL_ID
                saved, = (b for row in records for b in row["blocks"] if b.get("type") == "ask")
                assert saved["ask_id"] == ask_path.split("/", 1)[0]
                assert saved["questions"][0]["options"] == options
                assert saved["answers"]["direction"]["option_reasons"] == NOTES
                for option, expected in zip(saved["questions"][0]["options"], expected_sha, strict=True):
                    image = await page.request.get(urljoin(page.url, option["image_url"]))
                    assert image.ok and sha256(await image.body()).hexdigest() == expected
                assert saved["answers"]["direction"]["selected"] == ["b"]
                await page.screenshot(path=captures / "review-reopened.jpg", type="jpeg", quality=90,
                                      mask=[page.get_by_test_id("ws-balance")])

                composer = page.locator(".ca-composer__input")
                await composer.fill("Use the earlier review without doing any generation.")
                await composer.press("Enter")
                await page.get_by_text("Earlier direction review found.", exact=True).wait_for()
                history = "\n".join(item.get("text", "") for item in agent.reopened_history)
                for note in NOTES.values():
                    assert note in history
                assert "Historical user option review; no new action or approval" in history
                assert not mock_ws["quotes"] and not mock_ws["submits"] and not attempted_uploads
                assert not [url for _, url in opened if url.endswith("/wavespeed/run")]

                # Import the exact reviewed bytes as editable local canvas assets in this same project.
                chosen_id, = saved["answers"]["direction"]["selected"]
                chosen_index, = (i for i, option in enumerate(options) if option["id"] == chosen_id)
                assert chosen_id == "b" and expected_sha[chosen_index] == REAL_SHA256[1]
                original_url = urljoin(page.url, options[chosen_index]["image_url"])
                chosen_original = await page.request.get(original_url)
                assert chosen_original.ok and sha256(await chosen_original.body()).hexdigest() == REAL_SHA256[1]
                await _bind_open_project(page)
                boards = []
                for i, digest in enumerate(expected_sha, 1):
                    option_url = urljoin(page.url, options[i - 1]["image_url"])
                    original = await page.request.get(option_url)
                    assert original.ok
                    raw = await original.body()
                    assert sha256(raw).hexdigest() == digest
                    await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files({
                        "name": f"board-{i:02}.png", "mimeType": "image/png", "buffer": raw,
                    })
                    await page.wait_for_function("""count => window.__caEditor.getCurrentPageShapes()
                        .filter(shape => shape.type === 'image').length === count""", arg=i)
                    board, = await page.evaluate("""known => window.__caEditor.getCurrentPageShapes()
                        .filter(shape => shape.type === 'image' && !known.includes(shape.id))
                        .map(shape => ({shape:shape.id, asset:shape.props.assetId}))""",
                        [previous["shape"] for previous in boards])
                    boards.append(dict(board, sha256=digest))
                assert page.url == url
                active_chat = await page.request.get(chat_url)
                assert active_chat.ok and (await active_chat.json())["chat"]["title"] == title

                def measure():
                    return {"supplier_submits":len(mock_ws["submits"]), "uploads":len(attempted_uploads),
                            "supplier_prices":len(mock_ws["quotes"]),
                            "generation_commands":sum(path.endswith("/wavespeed/run") for _, path in opened)}

                no_supplier_activity = dict.fromkeys(measure(), 0)
                assert measure() == no_supplier_activity
                chosen = {"shape_id":boards[chosen_index]["shape"], "digest":expected_sha[chosen_index]}
                await make_cover(page, app_url, chosen, boards, ws_forward, no_supplier_activity,
                                 measure, _bind_open_project, same_project_history=True)
                assert measure() == no_supplier_activity
                (captures / "receipt.json").write_text(json.dumps({
                    "status": "pass",
                    "scope": "native Skill ZIP import, scripted MCP agent, existing paid originals",
                    "pins": os.environ["REVIEW_CHECKOUT_PINS"].split(),
                    "zip_sha256": sha256(package).hexdigest(),
                    "tool_names": [name for name, _ in agent.results],
                    "import_selected_in_personal_and_composer": True,
                    "skill_id_persisted_after_reopen": skill_blocks[0]["skill_id"],
                    "skill_instructions_sha256": sha256(observed["instructions_from_skill_read"].encode()).hexdigest(),
                    "bundled_question_read": observed["bundled_question_read"],
                    "skill_sent_from_composer": observed["skill_sent_from_composer"],
                    "skill_in_turn": observed["skill_in_turn"],
                    "original_hashes_in_option_order": expected_sha,
                    "original_file_bindings": file_links,
                    "thumbnail_and_persisted_source_bytes_verified": True,
                    "native_preselection_count": 0,
                    "native_choice_status": response.status,
                    "historical_live_direction": None,
                    "qa_selected": ["b"],
                    "qa_option_reasons": NOTES,
                    "reopened_same_ask_and_reason_bubble": True,
                    "reopened_second_turn_saw_review_as_context_not_approval": True,
                    "same_reopened_project_continued_to_editable_cover": True,
                    "selected_b_source_sha256": expected_sha[chosen_index],
                    "native_project_file_listing": "fixture host filesystem facade, actual application upload/read",
                    "planner": "scripted MCP test agent using actual skill and ask_user tools",
                    "supplier_quote_calls": 0, "supplier_media_uploads": 0,
                    "supplier_jobs": 0, "new_supplier_spend_usd": 0,
                }, indent=2, ensure_ascii=False) + "\n")
        finally:
            await browser.close()
