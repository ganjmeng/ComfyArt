"""Build the frontend first. Check one session for both lost and sticky detail settings."""
from urllib.parse import urlsplit

import pytest
import test_e2e_skill_sunburst_size_911 as sunburst_e2e
from test_e2e_comment_edit import app_url  # noqa: F401 - fixture
from test_e2e_skill_sunburst_size_911 import SB_EDIT, SB_T2I, _boot, _png, mock_ws, pw  # noqa: F401

NANO_T2I = "google/nano-banana-3/text-to-image"
NANO_EDIT = "google/nano-banana-3/edit"


@pytest.fixture(autouse=True)
def nano_catalog(monkeypatch):
    models = sunburst_e2e.MODELS
    present = {m["model_id"] for m in models}
    extra = [sunburst_e2e.FIXTURE[model] for model in (NANO_T2I, NANO_EDIT) if model not in present]
    monkeypatch.setattr(sunburst_e2e, "MODELS", models + extra)


async def test_agent_image_complexity(app_url, mock_ws, fresh_user_dir):
    source = fresh_user_dir / "input" / "mosaic-tile.png"
    original = _png(320, 320, (24, 115, 102), "mosaic source")
    source.write_bytes(original)
    mock_ws["png"] = _png(512, 512, (168, 119, 42), "mosaic result")
    refs = [f"/api/view?filename={source.name}&type=input"]
    cases = [
        {"prompt": "Sharpen the grout around the mosaic", "model": SB_T2I,
         "edit_model": SB_EDIT, "refs": refs, "complexity": "high"},
        {"prompt": "Isolate the mosaic tile", "model": NANO_T2I,
         "edit_model": NANO_EDIT, "refs": refs, "complexity": "medium",
         "background": "transparent", "output_format": "png"},
        {"prompt": "Render a mosaic arch in afternoon light", "model": NANO_T2I,
         "output_format": "jpeg"},
        {"prompt": "Cool the mosaic shadows", "model": NANO_T2I, "edit_model": SB_EDIT,
         "refs": refs, "complexity": "medium"},
        {"prompt": "Sketch a tile border", "model": SB_T2I, "complexity": "low"},
        {"prompt": "Draw a mosaic floor", "model": SB_T2I},
        {"prompt": "Keep the original tile", "model": SB_T2I, "edit_model": SB_EDIT, "refs": refs},
    ]

    async def local_only(route):
        if urlsplit(route.request.url).hostname == "127.0.0.1":
            await route.continue_()
        else:
            await route.abort()

    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            page = await browser.new_page(viewport={"width": 1280, "height": 800}, service_workers="block")
            await page.route("http**/*", local_only)
            await _boot(page, app_url, "en")
            await page.wait_for_function(
                "ids => ids.every(id => window.__comfyartE2E.listed().includes(id))", arg=[SB_T2I, NANO_T2I],
            )
            for args in cases:
                started = await page.evaluate("a => window.__comfyartE2E.command('generate_image', a)", args)
                assert started["ok"], started
                waited = await page.evaluate(
                    "ids => window.__comfyartE2E.command('wait_generation', {ids, timeout_s: 15})",
                    started["result"]["ids"],
                )
                assert waited["ok"] and waited["result"]["results"][0]["placed"], waited
        finally:
            await browser.close()

    submits = mock_ws["submits"]
    assert [model for model, _ in submits] == [case.get("edit_model", case["model"]) for case in cases]
    [uploaded] = submits[0][1]["images"]
    for case, (model, body) in zip(cases, submits):
        assert body["prompt"].startswith(case["prompt"])
        assert body.get("images", []) == ([uploaded] if "refs" in case else [])
        assert "quality" not in body
        expected = {key: case[key] for key in ("background", "output_format") if key in case}
        if model in (SB_T2I, SB_EDIT) and "complexity" in case:
            expected["complexity"] = case["complexity"]
        assert {k: body[k] for k in ("background", "output_format", "complexity") if k in body} == expected
    assert source.read_bytes() == original
