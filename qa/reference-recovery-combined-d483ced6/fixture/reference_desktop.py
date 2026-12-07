"""Run the archived desktop reference scenario, retaining one crop of the native view."""
from contextvars import ContextVar
from pathlib import Path

from playwright.async_api import Locator, Page

import reference_panel_replay as reference
from reference_panel_replay import archive, local_app, mock_ws, scripted_llm, ws_forward  # noqa: F401


class CompatibleQuoteAudit(reference.NativeQuoteAudit):
    """Let the sealed observer see its old signature while passing new options unchanged to the guard."""

    def __init__(self, monkeypatch):
        guard = reference._PlanGate
        product_allow = guard.allow
        options = ContextVar('combined_paid_gate_observer_options', default={})

        def invoke_guard(gate, quote, strict, raw_keys=()):
            return product_allow(gate, quote, strict, raw_keys, **options.get())

        monkeypatch.setattr(guard, 'allow', invoke_guard)
        super().__init__(monkeypatch)
        archive_observer = guard.allow

        def observe_with_options(gate, quote, strict, raw_keys=(), **kwargs):
            token = options.set(kwargs)
            try:
                return archive_observer(gate, quote, strict, raw_keys)
            finally:
                options.reset(token)

        monkeypatch.setattr(guard, 'allow', observe_with_options)


async def test_combined_project_reference(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    screenshot = Page.screenshot
    output = reference.OUT / 'reference-desktop.png'

    async def capture(page, *args, **kwargs):
        if Path(kwargs.get('path') or '').name != '04-canvas-output.png':
            return b''
        return await screenshot(page, path=str(output), clip={'x': 0, 'y': 0, 'width': 690, 'height': 900},
                                animations='disabled')

    async def omit_detail_screenshot(locator, *args, **kwargs):
        return b''

    monkeypatch.setattr(reference, 'NativeQuoteAudit', CompatibleQuoteAudit)
    monkeypatch.setattr(Page, 'screenshot', capture)
    monkeypatch.setattr(Locator, 'screenshot', omit_detail_screenshot)
    await reference.test_desktop_reference_shelf_crayon(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch)
    assert output.is_file() and output.stat().st_size > 0
