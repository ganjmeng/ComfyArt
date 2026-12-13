"""Terminal timeout copy from real job history in Chromium, with localhost WaveSpeed."""

import re

import pytest

import test_e2e_comment_edit as comment_edit
from ComfyArt.api import wavespeed
from test_e2e_comment_edit import app_url, mock_ws, page


pytestmark = comment_edit.pytestmark


@pytest.mark.parametrize(("charged", "amount"), [(0.039, "约 $0.04"), (0, " $0.00")])
async def test_comment_edit_keeps_terminal_timeout_details(page, mock_ws, monkeypatch, charged, amount):
    model = wavespeed.masked_edit_model()
    monkeypatch.setattr(comment_edit, "EDIT", model)
    monkeypatch.setattr(wavespeed, "IMAGE_JOB_TIMEOUT", 0.1)
    mock_ws["price"][model] = charged
    mock_ws["status"] = "processing"
    await page.context.route(re.compile(r"^https?://(?!127\.0\.0\.1[:/])"), lambda route: route.abort())

    panel = await comment_edit._point_comment(page, mock_ws, "模拟局部编辑超时")
    await panel.get_by_role("button", name=comment_edit.ZH["common.generate"]).click()
    await comment_edit._until(lambda: comment_edit._async(len(comment_edit._edits(mock_ws)) == 1))
    task = next(f"task{index}" for index, (submitted_model, _) in enumerate(mock_ws["submits"], 1) if submitted_model == model)
    history_key = f"ws:pb-{task}"
    timeout_text = f"任务超时，可能已扣费{amount}。重试前请注意可能重复扣费。"

    # The local deadline can pass while the provider status remains unresolved.
    await comment_edit._until(lambda: comment_edit._async(wavespeed._jobs.get(task, {}).get("fallback_blocked")))
    assert not await page.get_by_text("任务超时，可能已扣费", exact=False).count()
    assert len(comment_edit._edits(mock_ws)) == 1

    async def terminal_history(response):
        if not response.url.endswith(f"/api/comfyart/wavespeed/history/pb-{task}"):
            return False
        history = (await response.json()).get(history_key, {})
        return history.get("status", {}).get("status_str") == "error"

    async with page.expect_response(terminal_history) as history_response:
        mock_ws["status"] = "timeout"
    response = await history_response.value
    history = (await response.json())[history_key]
    [error] = [data for kind, data in history["status"]["messages"] if kind == "execution_error"]
    assert (error["ws_kind"], error["ws_charged"], error["ws_task_id"]) == ("timeout", charged, task)

    await page.get_by_text(timeout_text, exact=False).last.wait_for()
    await page.get_by_text(re.compile(rf"任务编号：`?{task}`?（反馈或退款时请提供）"), exact=False).last.wait_for()
    assert len(comment_edit._edits(mock_ws)) == 1
    assert await comment_edit._images(page) == 1
