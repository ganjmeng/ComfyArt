"""Build the frontend first. Check one session for both lost and sticky detail settings."""
from urllib.parse import urlsplit

from test_e2e_comment_edit import app_url  # noqa: F401 - fixture
from test_e2e_skill_sunburst_size_911 import SB_EDIT, SB_T2I, _boot, _png, mock_ws, pw  # noqa: F401


async def test_agent_image_complexity(app_url, mock_ws, fresh_user_dir):
    mock_ws["png"] = _png(512, 512, (36, 96, 168), "result")
    (fresh_user_dir / "input" / "detail.png").write_bytes(_png(256, 256, (100, 80, 50), "base"))
    cases = [(SB_T2I, "low"), (SB_EDIT, "medium"), (SB_T2I, None), (SB_EDIT, None)]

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
            for model, complexity in cases:
                args = {"prompt": "Ivory label with a line drawing of an iris", "model": SB_T2I}
                if model == SB_EDIT:
                    args.update(edit_model=SB_EDIT, refs=["/api/view?filename=detail.png&type=input"])
                if complexity:
                    args["complexity"] = complexity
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
    assert [(model, body.get("complexity")) for model, body in submits] == cases
    for (model, body), (_, complexity) in zip(submits, cases):
        assert ("complexity" in body) == bool(complexity)
        assert "quality" not in body
        assert len(body.get("images", [])) == int(model == SB_EDIT)
