"""Select archived direction B from reopened History and cancel its new quote."""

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
    from cover_native import make_cover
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
        observed.update(reopened=reopened, picker=picker, ask_id=pending["ask_id"])
        observed.update({
            "project_reopened_to_blank_chat": True,
            "original_board_shapes_restored": True,
            "history_opened_original_chat": True,
            "same_pending_ask_visible": True,
            "thumbnail_sha256_in_order": digests,
            "selected": [],
            "submit_disabled": True,
            "reopen_loopback_quotes": 0,
            "reopen_loopback_tasks": 0,
            "reopen_loopback_uploads": 0,
            "external_spend_usd": "0",
        })
        return shot

    async def select_after_reopen(store, boards, saved_choice, quoted, confirmations, routes, finished,
                                  measure, blocked_jobs):
        reopened = observed.pop("reopened")
        picker = observed.pop("picker")
        original_ask = observed.pop("ask_id")
        before = measure()
        assert before["supplier_submits"] == 3 and before["uploads"] == 0
        usage_before = [row for row in store.list_usage_events() if row["kind"] == "paid_call"]
        assert sum(row["tool"] == "text_to_image" for row in usage_before) == 3
        [run] = store.list_runs(chat_id=state["chat"])
        original_run = run["id"]
        existing = run["state"]["generated_choice"]
        assert existing["ask_id"] == original_ask and not existing.get("selected")
        mock_ws["archive_stage_two_armed"] = True

        option = picker.locator("button.ca-q__opt").filter(has_text=replay.LABELS[1])
        await expect(option).to_have_count(1)
        await option.click()
        await expect(picker.locator(".ca-q__opt[data-on] .ca-q__letter")).to_have_text("B")
        await expect(picker.locator(".ca-q__submit")).to_be_enabled()
        await picker.screenshot(path=str(out / "03-tester-selected-B.png"))
        async with reopened.expect_response(lambda response: response.request.method == "POST" and
                                            urlsplit(response.url).path.endswith(f"/{original_ask}/answer")) as apply:
            await picker.locator(".ca-q__submit").click()
        submitted = await apply.value
        assert submitted.status == 202 and submitted.request.post_data_json["selected"] == ["B"]

        quote = reopened.get_by_test_id("chat-inline-planquote").filter(has_text=replay.COVER_LABEL)
        await expect(quote).to_be_visible(timeout=16000)
        await expect(quote.get_by_test_id("chat-inline-confirm-ok")).to_be_enabled()
        await quote.screenshot(path=str(out / "04-B-only-native-quote.png"))
        at_quote = measure()
        assert at_quote["confirmation_cards"] == before["confirmation_cards"] + 1
        assert at_quote["routes"] == before["routes"] + 1
        assert at_quote["supplier_prices"] == before["supplier_prices"] + 1
        assert at_quote["uploads"] == before["uploads"] and at_quote["supplier_submits"] == before["supplier_submits"]
        assert at_quote["generation_commands"] == before["generation_commands"]

        run = store.get_run(original_run)
        current = saved_choice(run, boards)
        [chosen] = [row["placement"] for row in current["rows"] if row["option_id"] == "B"]
        b_sha = replay.CORRECTED_PAID_PNG_SHA256[1]
        assert chosen["digest"] == b_sha
        response = await reopened.request.get(urljoin(app_url, chosen["src"]), max_redirects=0)
        assert response.ok and sha256(await response.body()).hexdigest() == b_sha
        [step] = quoted[-1][0]
        assert step["tool"] == "generate_image"
        assert step["arguments"]["refs"] == [chosen["shape_id"]]
        generated_route = routes[-1]
        prepared = generated_route["args"]
        assert generated_route["name"] == "generate_image" and prepared["refs"] == [chosen["shape_id"]]
        assert prepared["ref_modes"] == ["content"] and prepared["stage"] == 2
        assert [prepared["width"], prepared["height"]] == [1536, 2048]
        assert generated_route["route"][1]["images"] == ["ref-1"]
        assert mock_ws["quotes"][-1]["input"]["aspect_ratio"] == "3:4"
        [pending] = (await (await reopened.request.get(urljoin(app_url,
            f"/api/comfyart/bot/chats/{state['chat']}/asks"))).json())["asks"]
        assert pending["kind"] == "plan_quote" and pending["ask_id"] != original_ask
        async with reopened.expect_response(lambda response: response.request.method == "POST" and
                                            urlsplit(response.url).path.endswith(f"/{pending['ask_id']}/answer")) as decline:
            await quote.get_by_test_id("chat-inline-confirm-cancel").click()
        cancelled = await decline.value
        assert cancelled.status == 202 and cancelled.request.post_data_json["selected"] == ["cancel"]
        assert await replay._wait(lambda: finished, timeout=20)
        assert confirmations[-1]["result"] == "cancel"
        assert finished[-1]["run"]["stop"]["code"] == "user_stop:quote_declined"
        assert measure() == at_quote and not blocked_jobs
        assert not any(ev["event"] == "blocked_after_archived_boards" for ev in mock_ws["wire"])
        assert [row for row in store.list_usage_events() if row["kind"] == "paid_call"] == usage_before
        live_assets = {row['shape']: row for row in await replay.snapshot(reopened)}
        assert set(live_assets) == {board['shape'] for board in boards}
        final_digests = []
        for board in boards:
            live = live_assets[board['shape']]
            assert live['asset'] == board['asset'] and live['src'] == board['src']
            response = await reopened.request.get(urljoin(app_url, live['src']), max_redirects=0)
            assert response.ok
            final_digests.append(sha256(await response.body()).hexdigest())
        assert final_digests == replay.CORRECTED_PAID_PNG_SHA256
        await expect(quote).to_have_count(0)
        await reopened.evaluate("() => { window.__caEditor.selectNone() }")
        await original_screenshot(reopened, path=str(out / "05-three-originals-after-cancel.png"),
                                  mask=[reopened.get_by_test_id("ws-balance")], mask_color="#ddd")
        observed.update({"tester_choice": "B", "choice_response": 202, "same_run": True,
                         "persisted_B_only_source_sha256": b_sha, "new_quote_reference_count": 1,
                         "prepared_size": [1536, 2048], "prepared_reference_mode": "content",
                         "quote_visible_in_reopened_chat": True, "quote_response": 202,
                         "cancel_status": "user_stop:quote_declined", "stage_two_submissions": 0,
                         "stage_two_uploads": 0, "stage_two_generation_commands": 0,
                         "stage_two_loopback_price_calls": 1, "app_canvas_source_count_after_cancel": 3,
                         "stage_two_new_paid_tool_usage_rows": 0,
                         "canvas_sha256_after_cancel": final_digests})
        from ComfyArt.api import mcp_commands
        monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))
        await make_cover(reopened, app_url, chosen, boards, ws_forward, at_quote, measure, replay._bind_open_project)
        await reopened.close()

    state['qa_select_after_reopen'] = select_after_reopen
    monkeypatch.setattr(Page, "screenshot", inspect_reopen)
    await replay.test_yebai_generated_choice(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
    archived = json.loads((out / "evidence.json").read_text())
    assert archived["verified"] and archived["stopped_at"] == "selected_B_quote_cancelled"
    assert observed["same_pending_ask_visible"]
    report = {"pins": archived["pins"], "stage": "archived_paid_boards_local_choice_and_quote_cancel", **observed}
    (out / "reopen-receipt.json").write_text(json.dumps(report, indent=2) + "\n")
