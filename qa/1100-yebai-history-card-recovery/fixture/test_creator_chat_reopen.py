"""Open the original chat from History on a new, reopened project tab."""

import json
import os
from hashlib import sha256
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

from playwright.async_api import Page, expect

import test_creator_replay as replay
from test_creator_replay import app_url, local_agent, mock_ws, ws_forward  # noqa: F401


async def test_direction_picker_restores_from_project_chat_history(
    app_url, mock_ws, local_agent, ws_forward, monkeypatch,
):
    out = Path(os.environ["YEBAI_ARTIFACTS"])
    _, state = local_agent
    original_screenshot = Page.screenshot
    observed = {}

    async def inspect_reopen(page, **kwargs):
        shot = await original_screenshot(page, **kwargs)
        if Path(str(kwargs.get("path", ""))).name != "03-boards-direction-pending.png":
            return shot

        before = {key: len(mock_ws[key]) for key in ("quotes", "submits", "uploads")}
        project = parse_qs(urlsplit(page.url).query)["project"][0]
        chat_id = state["chat"]
        chat_path = f"/api/comfyart/bot/chats/{chat_id}"
        query = urlencode({"project": project})
        list_response = await page.request.get(urljoin(app_url, f"/api/comfyart/bot/chats?{query}"))
        assert list_response.ok
        [chat] = (await list_response.json())["chats"]
        assert chat["id"] == chat_id and chat["project"] == project
        ask_response = await page.request.get(urljoin(app_url, chat_path + "/asks"))
        assert ask_response.ok
        [pending] = (await ask_response.json())["asks"]
        assert pending["kind"] == "generated_choice"
        assert pending["status"] == "pending" and pending["ask_id"]
        options = pending["options"]
        assert [option["id"] for option in options] == list("ABC")

        board_ids = [board["shape"] for board in state["boards"]]
        for _ in range(100):
            result = await page.request.get(urljoin(app_url, f"/api/comfyart/projects/{project}"))
            assert result.ok
            saved = (await result.json()).get("document", {}).get("store", {})
            if all(board in saved for board in board_ids):
                break
            await page.wait_for_timeout(100)
        else:
            raise AssertionError("the three original board shapes were not saved")

        reopened = await page.context.new_page()
        await reopened.add_init_script("localStorage.setItem('comfyart.e2e','1')")
        writes = []
        def record_writes(request):
            if request.method in {"POST", "PATCH", "DELETE", "PUT"}:
                writes.append(urlsplit(request.url).path)

        reopened.on("request", record_writes)
        await reopened.goto(urljoin(app_url, f"?project={project}"))
        history = reopened.get_by_title("历史对话", exact=True)
        await expect(history).to_be_visible()
        thumbs = reopened.get_by_test_id("ask-option-thumb")
        await history.click()
        item = reopened.locator(".ca-history__item").filter(has_text=chat["title"])
        await expect(item).to_have_count(1)
        await reopened.wait_for_function("""ids => !!window.__caEditor &&
            ids.every(id => window.__caEditor.getShape(id)?.type === 'image')""", arg=board_ids)
        await expect(thumbs).to_have_count(0)
        await original_screenshot(reopened, path=str(out / "01-reopened-project-with-history.png"))

        async with (
            reopened.expect_response(lambda response: urlsplit(response.url).path == chat_path) as chat_get,
            reopened.expect_response(lambda response: urlsplit(response.url).path == chat_path + "/asks") as ask_get,
        ):
            await item.click()
        assert (await chat_get.value).ok
        rehydration = await ask_get.value
        assert rehydration.ok
        [restored] = (await rehydration.json())["asks"]
        assert restored["ask_id"] == pending["ask_id"] and restored["status"] == "pending"
        picker = reopened.locator("[data-testid='question-dock'] .ca-q")
        await expect(picker.get_by_text(replay.PROTECTED_PROMPT, exact=False)).to_be_visible()
        await expect(picker.locator(".ca-q__opt[data-on], .ca-q__rec")).to_have_count(0)
        await expect(picker.locator(".ca-q__submit")).to_be_disabled()
        await expect(thumbs).to_have_count(3)
        await reopened.wait_for_function("""() => {
            const previews = [...document.querySelectorAll('[data-testid="ask-option-thumb"]')];
            return previews.length === 3 && previews.every(image => image.complete && image.naturalWidth > 0);
        }""")
        srcs = await thumbs.evaluate_all("images => images.map(image => image.getAttribute('src'))")
        assert srcs == [option["image_url"] for option in options]
        digests = []
        for src in srcs:
            uri = urljoin(app_url, src)
            assert urlsplit(uri).netloc == urlsplit(app_url).netloc
            response = await reopened.request.get(uri, max_redirects=0)
            assert response.ok
            digests.append(sha256(await response.body()).hexdigest())
        assert digests == replay.CORRECTED_PAID_PNG_SHA256
        assert not [path for path in writes if path.endswith("/answer") or path.endswith("/continue")
                    or path.endswith("/wavespeed/run") or path.endswith("/send")]
        assert {key: len(mock_ws[key]) for key in before} == before
        await picker.screenshot(path=str(out / "02-same-chat-protected-direction.png"))
        observed.update({
            "project_reopened_to_blank_chat": True,
            "original_board_shapes_restored": True,
            "history_opened_original_chat": True,
            "same_pending_ask_visible": True,
            "thumbnail_sha256_in_order": digests,
            "selected": [],
            "submit_disabled": True,
            "new_quotes": 0,
            "new_provider_tasks": 0,
            "new_provider_uploads": 0,
            "external_spend_usd": "0",
        })
        await reopened.close()
        return shot

    monkeypatch.setattr(Page, "screenshot", inspect_reopen)
    await replay.test_yebai_generated_choice(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
    archived = json.loads((out / "evidence.json").read_text())
    assert archived["verified"] and archived["stopped_at"] == "unselected_direction"
    assert observed["same_pending_ask_visible"]
    report = {"pins": archived["pins"], "stage": "archived_paid_first_board_replay", **observed}
    (out / "reopen-receipt.json").write_text(json.dumps(report, indent=2) + "\n")
