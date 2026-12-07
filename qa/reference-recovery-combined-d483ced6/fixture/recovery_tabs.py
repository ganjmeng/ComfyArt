"""Run the archived live second-tab and standard recovery scenario with one viewport crop."""
from pathlib import Path

from playwright.async_api import Page

import second_tab_recovery as recovery
from second_tab_recovery import archive, local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401


async def test_combined_recovered_history(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    screenshot = Page.screenshot
    output = recovery.frozen.OUT / 'observer-live-1194.png'

    async def capture(page, *args, **kwargs):
        if Path(kwargs.get('path') or '').name != output.name:
            return b''
        return await screenshot(page, path=str(output), clip={'x': 0, 'y': 0, 'width': 1060, 'height': 730},
                                animations='disabled')

    monkeypatch.setattr(Page, 'screenshot', capture)
    await recovery.test_live_second_tab_history(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch)
    assert output.is_file() and output.stat().st_size > 0
