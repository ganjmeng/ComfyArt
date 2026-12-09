"""Continue the archived QA B selection in an isolated native project."""
import json
import os
from pathlib import Path
import re

from playwright.async_api import async_playwright

import test_creator_replay as replay
from test_creator_replay import app_url, mock_ws, ws_forward
from cover_native import make_cover, sha

ORIGINALS = Path(os.environ["YEBAI_PAID_ORIGINALS"])
CHOICE = Path(__file__).resolve().parent.parent / "history/qa-b-choice-331059cb.json"


async def test_native_cover_from_archived_b(app_url, mock_ws, ws_forward, monkeypatch):
    from ComfyArt.api import mcp_commands
    from conftest import write_settings
    marked = json.loads(CHOICE.read_text())
    assert marked["tester_choice"] == "B" and marked["canvas_sha256_after_cancel"] == replay.CORRECTED_PAID_PNG_SHA256

    write_settings(**{"enable-mcp": True, "memory-enabled": False, "proactive-memory": False,
                       "proactive-review": False, "proactive-skills": False})
    monkeypatch.setattr(mcp_commands, "_open_pages", lambda: dict(mcp_commands._pages))

    def measure():
        return {"supplier_submits":len(mock_ws["submits"]),"uploads":len(mock_ws["uploads"]),
                "supplier_prices":len(mock_ws["quotes"]),"generation_commands":0}

    async with async_playwright() as engine:
        browser = await engine.chromium.launch()
        context = await browser.new_context(viewport={"width":1480,"height":930},locale="zh-CN",
                                            service_workers="block",accept_downloads=True)
        await context.route_web_socket(re.compile(r"/ws(\?|$)"),lambda socket:ws_forward.append(socket))
        page=await context.new_page()
        await page.add_init_script("localStorage.setItem('comfyart.lang','zh');localStorage.setItem('comfyart.theme','light')")
        await page.goto(app_url+"?project=qa-yebai-cover-frozen-b&new=1")
        await page.locator(".ca-composer__input").wait_for(timeout=20000)
        await replay._bind_open_project(page)
        boards=[]
        for index, digest in enumerate(replay.CORRECTED_PAID_PNG_SHA256,1):
            path=ORIGINALS/f"board-{index:02d}.png"
            assert sha(path.read_bytes())==digest
            await page.locator('.ca-dock input[type=file][accept*=image]').set_input_files(str(path))
            count=len(boards)+1
            await page.wait_for_function("""count=>window.__caEditor.getCurrentPageShapes()
                .filter(s=>s.type==='image').length===count""",arg=count)
            row,=[row for row in await replay.snapshot(page)
                  if row["shape"] not in {previous["shape"] for previous in boards}]
            boards.append({**row,"sha256":digest})
        await page.wait_for_function("() => window.__caEditor.getCurrentPageShapes().filter(s=>s.type==='image').length===3")
        before=measure()
        chosen={"shape_id":boards[1]["shape"],"digest":boards[1]["sha256"]}
        assert chosen["digest"] == marked["persisted_B_only_source_sha256"]
        await make_cover(page, app_url, chosen, boards, ws_forward, before, measure, replay._bind_open_project,
                         same_project_history=False)
        assert measure()==before==dict.fromkeys(before,0)
        await browser.close()
