"""Verify the same shipped skill handoff under a held local user-data response."""
import asyncio
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from test_e2e_regression_644 import (
    LOC, NOTICE, _dismiss, _page, app_url, fake_agent, mock_ws, pw,
)

async def test_listed_skill_composer_waits_for_real_handoff(app_url, fake_agent, mock_ws):
    held = asyncio.Event()
    release = asyncio.Event()
    stats = {}
    out = Path(os.environ["NOTICE_REVIEW_OUT"])
    async with pw.async_playwright() as playwright:
        browser, page = await _page(playwright, "en", "light")
        external = []
        async def control(route):
            url = urlsplit(route.request.url)
            if url.hostname != "127.0.0.1":
                external.append(url.hostname)
                await route.abort()
                return
            if url.path.endswith("/userdata") and parse_qs(url.query).get("dir") == ["comfyart/skills"]:
                held.set()
                await release.wait()
            await route.continue_()
        await page.route("**/*", control)

        try:
            target = app_url + "?project=p644gapenlight&new=1&skill=yingzao&mode=agent"
            await page.goto(target)
            await page.locator(".ca-composer__input").wait_for(timeout=10000)
            await _dismiss(page)
            await asyncio.wait_for(held.wait(), 5)
            await page.wait_for_timeout(500)
            kit = page.locator(".ca-chat__start", has_text=LOC["en"]["agentPanel.useBrandKit"])
            await kit.wait_for(timeout=5000)
            chip = page.get_by_test_id("composer-skill-chip")
            stats["old_fixed_delay"] = {
                "text": await page.locator(".ca-composer").inner_text(),
                "chip_count": await chip.count(),
                "brand_kit_visible": await kit.is_visible(),
                "hidden_notice_count": await page.locator(NOTICE).count(),
            }
            assert LOC["en"]["skills.yingzao"] not in stats["old_fixed_delay"]["text"]
            assert stats["old_fixed_delay"]["brand_kit_visible"]
            await page.locator(".ca-composer").screenshot(path=out / "before-catalog-response.png")
            release.set()
            await pw.expect(chip).to_contain_text(LOC["en"]["skills.yingzao"], timeout=10000)
            stats["semantic_wait"] = {
                "text": await chip.inner_text(),
                "brand_kit_visible": await kit.is_visible(),
                "hidden_notice_count": await page.locator(NOTICE).count(),
                "supplier_submits": len(mock_ws["submits"]),
                "agent_sent": fake_agent.last_turn is not None,
            }
            assert stats["semantic_wait"]["hidden_notice_count"] == 0
            assert stats["semantic_wait"]["brand_kit_visible"]
            assert not mock_ws["submits"] and fake_agent.last_turn is None
            await page.locator(".ca-composer").screenshot(path=out / "after-catalog-response.png")
            stats["blocked_non_loopback_attempts"] = len(external)
        finally:
            release.set()
            (out / "delay.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n")
            await browser.close()
