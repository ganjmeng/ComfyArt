"""Import a user SKILL.md and run the shared app workflow against public historical bytes."""
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
from urllib.parse import parse_qs, urljoin, urlsplit
from zipfile import ZipFile

from playwright.async_api import async_playwright, expect
import pytest

import loopback_fixture as shared
import reference_panel_replay as shelf
import replay as frozen
from loopback_fixture import local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import _attached
from test_e2e_create_entry_650 import _listing

NAME = "Gallery Field Card QA"
SLUG = "gallery-field-card-qa"
SIDE = "layout.json"
BRIEF = "请按已选技能说明做一张肖像展签，用项目参考保持原人物身份。"
TITLE = "蜡笔肖像 · Crayon Portrait"
OUT = Path(os.environ["PACKAGING_QA_OUT"])


def pack(title):
    """A standard ZIP folder, constructed as an external user would author it."""
    buffer = BytesIO()
    instructions = f"""Use the shared canvas tools to make one editable gallery field card.
Read bundled {SIDE} for the three questions, image instruction, and output label.
Use ask_user, then update_plan and quote_plan with explicit confirmation.
After Start, generate one image from the attached content reference, then wait for the placed image.
Use create_frame, add_shape and add_text so the artwork, background and title stay independently editable.
"""
    recipe = {"questions": frozen.frozen_questions(), "prompt": frozen.PROMPT, "ratio": "3:4",
              "raster": [1664, 2224], "frame": [876, 1216], "title": title, "label_color": "#e8e0cf"}
    with ZipFile(buffer, "w") as archive:
        archive.writestr(f"{SLUG}/SKILL.md", f"---\nname: {NAME}\ndescription: One editable portrait field card.\n---\n\n{instructions}")
        archive.writestr(f"{SLUG}/{SIDE}", json.dumps(recipe, ensure_ascii=False))
    return {"name": "gallery-pack.zip", "mimeType": "application/zip", "buffer": buffer.getvalue()}


class ImportedFlow:
    """Scripted planner reads selected identity and layout from actual tool messages."""
    def __init__(self):
        self.phase = "selected"
        self.calls = []
        self.selection = {}
        self.layout = None
        self.ref = ""
        self.image = ""
        self.frame = ""
        self.vector = ""
        self.text = ""
        self.probe_only = False

    def call(self, tool, args, phase):
        self.calls.append(tool)
        self.phase = phase
        reply = shared._calls((tool, args))
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"imported-skill-{len(self.calls)}"
        return reply

    def respond(self, messages):
        result = shared._last_tool_json
        if self.phase == "selected":
            user = shared._messages_text([message for message in messages if message.get("role") == "user"])
            # Read the exact selection supplied by the app. Existing browser sends name-only.
            selected = re.search(r"with action='read' and (id|name)=(?:'([^']+)'|\"([^\"]+)\")", user)
            assert selected, "No selected skill identity in the real planner text"
            field, single, double = selected.groups()
            self.selection = {field: single or double}
            if not self.probe_only:
                [ref] = list({row["id"]: row for row in _attached(messages)}.values())
                assert ref["n"] == 1 and shelf.PURPOSE in shared._messages_text(messages)
                self.ref = ref["id"]
            return self.call("skill", {"action": "read", **self.selection}, "definition")
        if self.phase == "definition":
            definition = result(messages, "instructions")
            assert SIDE in definition["instructions"] and SIDE in definition["files"]
            self.skill_id = definition["id"]
            return self.call("skill", {"action": "read", "id": self.skill_id, "path": SIDE}, "recipe")
        if self.phase == "recipe":
            bundled = result(messages, "content")
            assert bundled["path"] == SIDE and bundled["id"] == self.skill_id
            self.layout = json.loads(bundled["content"])
            if self.probe_only:
                self.phase = "closed"
                return shared._reply(f"已读入技能附件：{self.layout['title']}。")
            return self.call("ask_user", {"questions": self.layout["questions"], "page_count": 1}, "plan")
        media = {"skill": self.skill_id, "ratio": self.layout["ratio"], "count": 1, "resolution": "2k",
                 "prompt": self.layout["prompt"], "refs": [self.ref], "ref_modes": ["content"]}
        if self.phase == "plan":
            answers = result(messages, "answers")["answers"]
            assert {key: row["selected"] for key, row in answers.items()} == {key: ["A"] for key in frozen.FIELDS}
            return self.call("update_plan", {"steps": ["Generate one approved referenced portrait", "Build the editable field card"]}, "quote")
        if self.phase == "quote":
            return self.call("quote_plan", {"require_confirmation": True, "steps": [
                {"text": self.layout["title"], "tool": "generate_image", "arguments": media}]}, "generate")
        if self.phase == "generate":
            assert result(messages, "start")["start"] is True
            return self.call("generate_image", media, "wait")
        if self.phase == "wait":
            return self.call("wait_generation", {"ids": result(messages, "ids")["ids"]}, "frame")
        if self.phase == "frame":
            [self.delivery] = result(messages, "results")["results"]
            assert self.delivery["placed"] and self.delivery["generation_succeeded"]
            [self.image] = self.delivery["shapes"]
            w, h = self.layout["frame"]
            return self.call("create_frame", {"name": self.layout["title"], "width": w, "height": h,
                "x": 0, "y": 0, "children": [self.image]}, "position")
        if self.phase == "position":
            self.frame = result(messages, "id")["id"]
            return self.call("update_shapes", {"updates": [{"id": self.image, "x": 32, "y": 106,
                "width": 812, "height": 1086}]}, "band")
        if self.phase == "band":
            return self.call("add_shape", {"kind": "rect", "frame": self.frame, "x": 32, "y": 26,
                "width": 812, "height": 64, "fill": self.layout["label_color"]}, "title")
        if self.phase == "title":
            self.vector = result(messages, "id")["id"]
            return self.call("add_text", {"text": self.layout["title"], "frame": self.frame,
                "x": 51, "y": 42, "width": 770, "font_size": 30, "color": "#172333"}, "focus")
        if self.phase == "focus":
            self.text = result(messages, "id")["id"]
            return self.call("focus", {"ids": [self.frame]}, "done")
        assert self.phase in ("done", "closed"), self.phase
        self.phase = "closed"
        return shared._reply("已交付一张可编辑肖像展签。")


@pytest.fixture(autouse=True)
def install_replay(monkeypatch, fresh_user_dir):
    frozen.archived_media.__wrapped__(monkeypatch)
    monkeypatch.setattr(shared, "Script", ImportedFlow)
    shared.write_settings(**shelf.PROFILE)


async def import_from_personal(page, title, expected_id):
    await page.get_by_test_id("skills-create-menu").click()
    await page.get_by_test_id("skills-import").click()
    await page.get_by_test_id("skill-import-zip-input").set_input_files(pack(title))
    await page.get_by_test_id("skill-import-dialog").wait_for(state="detached", timeout=15000)
    assert not await page.get_by_test_id("skill-import-error").count()
    # Close the editor landing to choose the actual new card in Personal.
    await page.keyboard.press("Escape")
    grid = page.get_by_test_id("skills-group-yours")
    return grid.locator(f'[data-testid="skills-wall-card"][data-skill="{expected_id}"]')


async def choose_card(page, tile, monkeypatch):
    await expect(tile).to_be_visible(timeout=10000)
    await tile.scroll_into_view_if_needed()
    await tile.get_by_role("heading", name=NAME).click()
    await expect(page.get_by_test_id("composer-skill-chip")).to_contain_text(NAME, timeout=10000)
    await shared._bind_open_project(page)
    monkeypatch.setattr(shared.mcp_commands, "_open_pages", lambda: dict(shared.mcp_commands._pages))
    await page.locator(".lm-loader").wait_for(state="detached")


async def project(page):
    response = await page.request.get(urljoin(page.url, f"/api/comfyart/projects/{parse_qs(urlsplit(page.url).query)['project'][0]}"))
    assert response.ok
    return (await response.json())["document"]["store"]


async def open_library(page, local_app):
    await page.route("**/api/userdata?dir=*", _listing)
    await page.goto(local_app)
    await page.get_by_test_id("rail-skills").click()


async def test_external_skill_reopens_as_native_editable_card(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    script, requests, blocked = scripted_llm
    mock_ws["price"][frozen.MODEL] = .1035
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path="/usr/bin/chromium")
        page = await shelf.setup_page(browser, {"width": 1440, "height": 900}, ws_forward)
        try:
            await open_library(page, local_app)
            tile = await import_from_personal(page, TITLE, SLUG)
            await expect(tile).to_be_visible(timeout=12000)
            await page.screenshot(path=OUT/"01-imported-personal.png")
            await choose_card(page, tile, monkeypatch)
            await page.locator('.ca-composer__foot input[type="file"]').set_input_files(str(frozen.REF))
            _, card = await shelf.one_reference_panel(page)
            capsule = shelf.loose_capsule(page)
            src = await capsule.locator("img").get_attribute("src")
            assert (await shelf.stored_reference(page, src))["sha256"] == frozen.REF_SHA
            await card.get_by_test_id("project-reference-note").click()
            note = card.get_by_test_id("project-reference-note-input")
            await note.fill(shelf.PURPOSE)
            await note.press("Enter")
            await capsule.locator("button").click()
            composer = page.locator(".ca-composer__input")
            await composer.fill("@")
            item = page.get_by_test_id("at-menu").locator('[data-at-group="references"]').get_by_role("button", name=frozen.REF.name, exact=True)
            await expect(item).to_be_visible()
            await page.screenshot(path=OUT/"02-original-at-reference.png")
            await item.click()
            assert await capsule.locator("img").get_attribute("src") == src
            assert not await shared.canvas_images(page)
            await composer.fill(BRIEF)
            async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/send")) as event:
                await composer.press("Enter")
            sent = await event.value
            chat = urlsplit(sent.url).path.split("/")[-2]
            [ref] = sent.request.post_data_json["refs"]
            assert sent.ok and (ref["id"], ref["src"], ref["notes"]) == ("loose:0", src, shelf.PURPOSE)
            intake = await shelf.submit_frozen_intake(page, chat, mock_ws)
            quote = await shared.wait_card(page, chat)
            assert not mock_ws["uploads"] and not mock_ws["submits"]
            await page.screenshot(path=OUT/"04-native-quote.png")
            [pending] = shared.pending_quote(chat)
            await shared.confirm(page, quote, pending["ask_id"])
            assert await shared._wait(lambda:script.phase=="closed", timeout=60)
            assert script.skill_id == SLUG and script.layout["title"] == TITLE
            [output] = await shared.canvas_images(page)
            assert output["id"] == script.image and output["pixels"] == script.layout["raster"]
            assert sha256(await frozen.get_png(page, output)).hexdigest() == frozen.RAW_SHA
            [(model, requests_body)] = mock_ws["submits"]
            assert (model, requests_body["aspect_ratio"], requests_body["resolution"]) == (frozen.MODEL, "3:4", "2k")
            [supplier_ref] = requests_body["images"]
            assert mock_ws["uploads"][supplier_ref]["sha256"] == frozen.REF_SHA
            assert not blocked
            ids = (script.frame, script.image, script.vector, script.text)
            assert await page.wait_for_function("ids => ids.every(id => window.__caEditor.getShape(id))", arg=ids)
            await page.screenshot(path=OUT/"05-editable-layout.png")

            project_id = parse_qs(urlsplit(page.url).query)["project"][0]
            # A standard project tool edits the live text and then tests app autosave/reopen.
            changed = TITLE + " · 核验已修改"
            response = await page.request.post(urljoin(page.url,f"/api/comfyart/mcp?project={project_id}"),data={
                "jsonrpc":"2.0","id":"qa-edit","method":"tools/call","params":{
                    "name":"update_shapes","arguments":{"updates":[{"id":script.text,"text":changed}]}}})
            assert response.ok and not (await response.json())["result"]["isError"]
            for _ in range(60):
                saved = await project(page)
                if all(key in saved for key in ids) and saved[script.text]["props"]["text"] == changed:
                    break
                await page.wait_for_timeout(100)
            assert (saved[script.frame]["type"], saved[script.image]["type"], saved[script.vector]["type"],
                    saved[script.text]["type"]) == ("frame","image","ca-vector","ca-text")
            assert all(saved[key]["parentId"] == script.frame for key in ids[1:])
            assert saved[script.text]["props"]["text"] == changed
            await page.goto(local_app+f"?project={project_id}")
            await page.wait_for_function("ids => ids.every(id => window.__caEditor?.getShape(id))", arg=ids, timeout=12000)
            reopened = await page.evaluate("ids => ids.map(id => window.__caEditor.getShape(id))", list(ids))
            assert reopened[3]["props"]["text"] == changed
            [same_output] = await shared.canvas_images(page)
            assert sha256(await frozen.get_png(page,same_output)).hexdigest() == frozen.RAW_SHA
            await page.screenshot(path=OUT/"06-edited-and-reopened.png")
            shared.save("receipt.json", {"pin":shelf.PIN,"external_skill_id":script.skill_id,"tool_sequence":script.calls,
                "selected_by_agent":script.selection,"recipe_consumed":SIDE,
                "reference_sha256":frozen.REF_SHA,"historical_raster_sha256":frozen.RAW_SHA,
                "intake":intake,"quote_state":pending["price_state"],"mock_generation_posts":1,
                "native_types":[saved[k]["type"] for k in ids],"edited_text_after_reopen":changed,
                "real_vendor_requests":0,"real_spend_usd":0})
        except Exception:
            shared.save("diagnostic.json", {"phase":script.phase,"calls":script.calls,"selection":script.selection,
                "planner":requests,"mock_events":mock_ws["wire"]})
            await page.screenshot(path=OUT/"diagnostic.png")
            raise
        finally:
            await browser.close()


async def test_reopened_chat_resends_original_skill_chip(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    script, _, blocked = scripted_llm
    script.probe_only = True

    def send_response(response):
        return response.request.method == "POST" and response.url.endswith("/send")

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path="/usr/bin/chromium")
        page = await shelf.setup_page(browser, {"width": 1440, "height": 900}, ws_forward)
        try:
            await open_library(page, local_app)
            first = await import_from_personal(page, "First pack", SLUG)
            await expect(first).to_be_visible(timeout=12000)
            second = await import_from_personal(page, "Second pack", SLUG+"-2")
            await expect(second).to_be_visible(timeout=12000)
            await choose_card(page, first, monkeypatch)
            composer = page.locator(".ca-composer__input")
            text = "请从所选同名技能里读取附件。"
            await composer.fill(text)
            async with page.expect_response(send_response) as first_send:
                await composer.press("Enter")
            sent = await first_send.value
            assert sent.ok and sent.request.post_data_json["skill_id"] == SLUG
            original = page.get_by_text("已读入技能附件：First pack。", exact=True)
            await expect(original).to_be_visible(timeout=30000)
            assert script.phase == "closed" and script.selection == {"id": SLUG}
            await expect(page.get_by_title("重新生成").last).to_be_attached(timeout=10000)

            await page.reload()
            await composer.wait_for()
            if not await original.is_visible():
                await page.get_by_title("历史对话").first.click()
                await page.locator(".ca-history__item").first.click()
            await expect(original).to_be_visible(timeout=15000)
            await shared._bind_open_project(page)
            await page.screenshot(path=OUT / "history-restored-skill-chip.png", animations="disabled")

            script.phase = "selected"
            retry = page.get_by_title("重新生成").last
            await original.hover()
            async with page.expect_response(send_response) as second_send:
                await retry.dispatch_event("click")
            resent = await second_send.value
            assert resent.ok and resent.request.post_data_json["skill_id"] == SLUG
            assert await shared._wait(lambda: script.phase == "closed", timeout=30)
            await expect(original).to_have_count(2, timeout=15000)
            assert script.selection == {"id": SLUG} and script.skill_id == SLUG
            assert script.layout["title"] == "First pack"
            assert script.calls == ["skill", "skill", "skill", "skill"]
            assert not mock_ws["submits"] and not mock_ws["uploads"] and not blocked
            await page.screenshot(path=OUT / "history-resent-skill-chip.png", animations="disabled")
            shared.save("resend.json", {
                "pin": shelf.PIN,
                "browser": browser.version,
                "original_send_skill_id": sent.request.post_data_json["skill_id"],
                "resend_skill_id": resent.request.post_data_json["skill_id"],
                "resend_read_id": script.skill_id,
                "resend_attachment_title": script.layout["title"],
                "mock_generation_posts": 0,
                "real_model_requests": 0,
            })
        except Exception:
            await page.screenshot(path=OUT / "history-diagnostic.png", animations="disabled")
            raise
        finally:
            await browser.close()
