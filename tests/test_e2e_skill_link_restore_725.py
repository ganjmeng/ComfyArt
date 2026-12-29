"""#725 e2e (mocks only, $0): old skill links restore refs to the composer, not the canvas;
draft + refs survive two refreshes without duplicates. Visible + hidden (e2e hide fixture)."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from conftest import write_settings
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401

pw = pytest.importorskip("playwright.async_api")
ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not any((ROOT / "dist").glob("*")), reason="needs built dist/")

NOTICE = '[data-testid="skill-hidden-notice"]'
CHIP = '[data-testid="composer-skill-chip"]'
CAPSULE = '[data-testid="composer-capsule"]'
CANVAS = '.tl-shape[data-shape-type="image"], .tl-shape[data-shape-type="video"]'
PAID = ("wavespeed", "kie.ai", "kie.com")
SEND = ("/bot/", "/send", "/generate")
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000002000000020802000000fdd49a73"
    "0000001649444154789c63f8cfc0f09f8181e1ff7f0606000024f205fd1c5a4a5f0000000049454e44ae426082"
)
REF_FILES = ["r725a.png", "r725b.png"]
DRAFT = "keep725-draft"
SHOTS = os.environ.get("SHOTS_725")
LOC = {lg: json.loads((ROOT / f"src/locales/{lg}.json").read_text()) for lg in ("zh", "en")}


@pytest.fixture
def fake_agent(fake_provider):
    write_settings(**{"bot-provider": fake_provider.id, "enable-bot": True, "enable-mcp": True})
    return fake_provider


def _write_refs():
    import folder_paths
    inp = folder_paths.STATE["base"] / "input"
    inp.mkdir(parents=True, exist_ok=True)
    for n in REF_FILES:
        (inp / n).write_bytes(PNG)


def _ref_qs(n=2) -> str:
    return "".join(f"&ref=%2Fapi%2Fview%3Ffilename%3D{name}%26type%3Dinput" for name in REF_FILES[:n])


async def _page(p, lang="zh", theme="light", hide=None):
    browser = await p.chromium.launch()
    context = await browser.new_context(viewport={"width": 1440, "height": 900})
    pg = await context.new_page()
    hide_js = ""
    if hide:
        hide_js = (
            "localStorage.setItem('comfyart.e2e','1');"
            f"localStorage.setItem('comfyart.e2e.hideSkills','{hide}');"
        )
    await pg.add_init_script(
        f"localStorage.setItem('comfyart.lang','{lang}');"
        f"localStorage.setItem('comfyart.theme','{theme}');"
        + hide_js
    )
    return browser, pg


async def _dismiss(pg):
    for _ in range(3):
        if await pg.locator(".ca-modal").count():
            await pg.keyboard.press("Escape")
            await pg.wait_for_timeout(200)


async def _ready(pg):
    await pg.locator(".ca-composer__input").wait_for(timeout=30_000)
    # The boot overlay covers the composer for about 1.2s. Hidden matches a
    # removed node as well as [hidden].
    await pg.locator(".lm-loader").wait_for(state="hidden", timeout=30_000)
    await _dismiss(pg)
    await pg.wait_for_timeout(800)


async def _shot(pg, name: str):
    if not SHOTS:
        return
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    await pg.wait_for_timeout(400)
    await pg.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


def _paid_or_send(urls: list[str]) -> list[str]:
    out = []
    for u in urls:
        low = u.lower()
        if any(k in low for k in PAID):
            out.append(u)
        elif any(k in u for k in ("wavespeed", "kie")):
            out.append(u)
    return out


def _auto_sends(urls: list[str]) -> list[str]:
    return [u for u in urls if u.endswith("/send") or "/generate" in u]


async def _state(pg) -> dict:
    return {
        "draft": await pg.locator(".ca-composer__input").input_value(),
        "capsules": await pg.locator(CAPSULE).count(),
        "loose": await pg.locator("[data-testid='composer-capsule'][data-loose]").count(),
        "canvas": await pg.locator(CANVAS).count(),
        "chip": await pg.locator(CHIP).count(),
        "notice": await pg.locator(NOTICE).count(),
    }


async def _reload_twice(pg):
    await pg.reload(wait_until="domcontentloaded")
    await _ready(pg)
    await pg.reload(wait_until="domcontentloaded")
    await _ready(pg)


async def test_e2e_725_visible_skill_refs_and_draft_composer_only(app_url, mock_ws, fake_agent):  # noqa: F811
    """AC1 + AC4: visible skill, 2 refs + draft → composer 2, canvas 0, chip on, no auto-send; refresh twice stays."""
    _write_refs()
    reqs: list[str] = []
    async with pw.async_playwright() as p:
        browser, pg = await _page(p)
        pg.on("request", lambda r: reqs.append(r.url) if r.method != "GET" else None)
        await pg.goto(app_url + f"?project=p725vis&new=1&skill=yingzao&mode=agent&ask={DRAFT}{_ref_qs()}")
        await _ready(pg)
        st = await _state(pg)
        assert st["canvas"] == 0, st
        assert st["loose"] == 2 and st["capsules"] == 2, st
        assert st["draft"] == DRAFT, st
        assert st["chip"] == 1 and st["notice"] == 0, st
        name = LOC["zh"].get("skills.yingzao")
        if name:
            assert name in await pg.locator(".ca-composer").inner_text()
        await _shot(pg, "01-visible-restore")
        assert not _paid_or_send(reqs), reqs
        assert not _auto_sends(reqs), reqs
        assert mock_ws["submits"] == []
        await _reload_twice(pg)
        st2 = await _state(pg)
        assert st2 == st, (st, st2)
        await _shot(pg, "03-visible-after-2-refreshes")
        assert not _paid_or_send(reqs), reqs
        assert mock_ws["submits"] == []
        await browser.close()


async def test_e2e_725_hidden_skill_fixture_refs_composer_only(app_url, mock_ws, fake_agent):  # noqa: F811
    """AC2 + AC4: e2e hide fixture on yingzao — notice, no chip, composer 2, canvas 0; refresh keeps notice + refs."""
    _write_refs()
    reqs: list[str] = []
    async with pw.async_playwright() as p:
        browser, pg = await _page(p, hide="yingzao")
        pg.on("request", lambda r: reqs.append(r.url) if r.method != "GET" else None)
        await pg.goto(app_url + f"?project=p725hid&new=1&skill=yingzao&mode=agent&ask={DRAFT}{_ref_qs()}")
        await _ready(pg)
        st = await _state(pg)
        assert st["canvas"] == 0, st
        assert st["loose"] == 2 and st["capsules"] == 2, st
        assert st["draft"] == DRAFT, st
        assert st["chip"] == 0 and st["notice"] == 1, st
        notice = LOC["zh"]["skills.hiddenUnavailable"]
        assert notice in await pg.locator(NOTICE).inner_text()
        await _shot(pg, "02-hidden-restore")
        assert not _paid_or_send(reqs), reqs
        assert not _auto_sends(reqs), reqs
        assert mock_ws["submits"] == []
        await _reload_twice(pg)
        st2 = await _state(pg)
        assert st2 == st, (st, st2)
        assert notice in await pg.locator(NOTICE).inner_text()
        await _shot(pg, "04-hidden-after-2-refreshes")
        assert not _paid_or_send(reqs), reqs
        await browser.close()


async def test_e2e_725_visible_ask_only_no_refs(app_url, mock_ws, fake_agent):  # noqa: F811
    """AC3 + AC4: visible skill, ask only — composer refs 0, canvas 0, draft kept; refresh twice stays."""
    reqs: list[str] = []
    async with pw.async_playwright() as p:
        browser, pg = await _page(p)
        pg.on("request", lambda r: reqs.append(r.url) if r.method != "GET" else None)
        await pg.goto(app_url + f"?project=p725ask&new=1&skill=before-after&mode=agent&ask={DRAFT}")
        await _ready(pg)
        st = await _state(pg)
        assert st["canvas"] == 0 and st["capsules"] == 0 and st["loose"] == 0, st
        assert st["draft"] == DRAFT and st["chip"] == 1 and st["notice"] == 0, st
        assert not _paid_or_send(reqs) and not _auto_sends(reqs), reqs
        await _reload_twice(pg)
        assert await _state(pg) == st
        await browser.close()


async def test_e2e_725_visible_refs_only_no_ask(app_url, mock_ws, fake_agent):  # noqa: F811
    """AC5: visible skill, refs only — composer 2, canvas 0, input empty; refresh twice no dupes."""
    _write_refs()
    async with pw.async_playwright() as p:
        browser, pg = await _page(p)
        await pg.goto(app_url + f"?project=p725ref&new=1&skill=yingzao&mode=agent{_ref_qs()}")
        await _ready(pg)
        st = await _state(pg)
        assert st["canvas"] == 0 and st["loose"] == 2 and st["capsules"] == 2, st
        assert st["draft"] == "" and st["chip"] == 1 and st["notice"] == 0, st
        await _reload_twice(pg)
        assert await _state(pg) == st
        await browser.close()


async def test_e2e_725_last_link_wins_nonskill_ask_ref(app_url, mock_ws, fake_agent):  # noqa: F811
    """AC last-opened-link-wins: ?skill= then a non-skill ?ask=&ref= on the same project;
    after two refreshes the first link's draft/refs/chip must not come back."""
    _write_refs()
    async with pw.async_playwright() as p:
        browser, pg = await _page(p)
        await pg.goto(app_url + f"?project=p725win1&new=1&skill=yingzao&mode=agent&ask={DRAFT}{_ref_qs()}")
        await _ready(pg)
        st = await _state(pg)
        assert st["draft"] == DRAFT and st["loose"] == 2 and st["chip"] == 1, st
        # new non-skill link, same tab / same project
        await pg.goto(app_url + f"?project=p725win1&ask=nonskill725{_ref_qs(1)}")
        await _ready(pg)
        mid = await _state(pg)
        assert mid["draft"] != DRAFT, mid
        assert mid["loose"] == 0, mid
        assert mid["chip"] == 0, mid
        await _reload_twice(pg)
        after = await _state(pg)
        assert after["draft"] != DRAFT and DRAFT not in after["draft"], after
        assert after["loose"] == 0, after
        assert after["chip"] == 0 and after["notice"] == 0, after
        await _shot(pg, "05-skill-then-nonskill-refresh2")
        await browser.close()


async def test_e2e_725_last_link_wins_plain_home_then_project(app_url, mock_ws, fake_agent):  # noqa: F811
    """AC last-opened-link-wins: ?skill= then plain home `/`, then reopen the same project
    with no handoff params; the first link's draft/refs must not reappear, including after refresh."""
    _write_refs()
    async with pw.async_playwright() as p:
        browser, pg = await _page(p)
        await pg.goto(app_url + f"?project=p725win2&new=1&skill=yingzao&mode=agent&ask={DRAFT}{_ref_qs()}")
        await _ready(pg)
        st = await _state(pg)
        assert st["draft"] == DRAFT and st["loose"] == 2 and st["chip"] == 1, st
        await pg.goto(app_url)  # plain home, no project / no skill
        await pg.get_by_test_id("home-shell").wait_for(timeout=30_000)
        await pg.wait_for_timeout(400)
        await pg.goto(app_url + "?project=p725win2")
        await _ready(pg)
        reopened = await _state(pg)
        assert reopened["draft"] != DRAFT, reopened
        assert reopened["loose"] == 0, reopened
        assert reopened["chip"] == 0, reopened
        await _reload_twice(pg)
        after = await _state(pg)
        assert after["draft"] != DRAFT, after
        assert after["loose"] == 0 and after["chip"] == 0, after
        await _shot(pg, "06-skill-then-home-project-refresh2")
        await browser.close()


async def test_e2e_725_preset_survives_reload_before_first_send(app_url, mock_ws, fake_agent, monkeypatch):  # noqa: F811
    from urllib.parse import parse_qs, urlencode, urlsplit

    from ComfyArt.api import bot

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_agent])
    skill_id, preset_id = "character-sheet-design", "outfit"
    old_value = "Cellist in a charcoal coat."
    new_value = "Cellist in a plum raincoat."
    old_draft = f"Character information: {old_value}"
    new_draft = f"Character information: {new_value}"
    query = urlencode({
        "project": "p725outfit", "new": "1", "skill": skill_id, "preset": preset_id, "ask": old_draft,
    })
    origin = urlsplit(app_url).netloc

    def is_send(request):
        return request.method == "POST" and urlsplit(request.url).path.endswith("/send")

    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        try:
            context = await browser.new_context(viewport={"width": 1440, "height": 900}, service_workers="block")
            await context.route("**/*", lambda route: route.continue_()
                                if urlsplit(route.request.url).netloc == origin else route.abort())
            pg = await context.new_page()
            await pg.add_init_script("localStorage.setItem('comfyart.lang','en')")
            sends = []
            pg.on("request", lambda request: sends.append(request) if is_send(request) else None)
            composer = pg.locator(".ca-composer__input")
            await pg.goto(f"{app_url}?{query}")
            await pw.expect(composer).to_have_value(old_draft, timeout=30_000)
            assert "preset" not in parse_qs(urlsplit(pg.url).query)

            await pg.reload(wait_until="domcontentloaded")
            await pg.locator(".lm-loader").wait_for(state="hidden", timeout=30_000)
            await pw.expect(pg.get_by_test_id("composer-skill-chip")).to_be_visible(timeout=30_000)
            await pw.expect(composer).to_have_value(old_draft)
            await composer.fill(new_draft)
            send = pg.locator('button[data-slot="send"]')
            await pw.expect(send).to_be_enabled(timeout=12_000)
            assert sends == []
            async with pg.expect_request(is_send) as sent:
                await send.click()
            payload = (await sent.value).post_data_json
            assert payload["skill_id"] == skill_id
            assert payload["text"] == new_draft
            assert payload["preset"]["id"] == preset_id
            prompt = payload["preset"]["prompt"]
            assert "variant sheet" in prompt and new_value in prompt
            assert old_value not in prompt and "{{" not in prompt
            assert mock_ws["quotes"] == mock_ws["submits"] == []
        finally:
            await browser.close()


async def test_e2e_725_removed_preset_keeps_draft_without_base_skill(app_url, mock_ws, fake_agent):  # noqa: F811
    _write_refs()
    async with pw.async_playwright() as p:
        browser, pg = await _page(p)
        try:
            sends = []
            pg.on("request", lambda r: sends.append(r.url) if r.method == "POST" else None)
            await pg.goto(app_url + "?project=p725gone&new=1&skill=character-sheet-design"
                          + f"&preset=removed-preset&ask={DRAFT}{_ref_qs(1)}")
            for visit in range(2):
                if visit:
                    await pg.reload(wait_until="domcontentloaded")
                await _ready(pg)
                await pw.expect(pg.locator(NOTICE)).to_contain_text(LOC["zh"]["agentPanel.presetUnavailable"])
                state = await _state(pg)
                assert state["chip"] == 0 and state["draft"] == DRAFT and state["loose"] == 1
            assert not _auto_sends(sends)
            assert mock_ws["quotes"] == mock_ws["submits"] == []
        finally:
            await browser.close()


async def test_e2e_725_uninstalled_skill_keeps_selection_and_roles_until_dismissed(app_url, mock_ws, fake_agent):  # noqa: F811
    _write_refs()
    async with pw.async_playwright() as p:
        browser, pg = await _page(p)
        try:
            key = "comfyart.skillLinkRestore.p725offline"
            await pg.goto(app_url + "?project=p725offline&new=1&skill=missing-inkfold&preset=reserve"
                          + f"&ask={DRAFT}{_ref_qs(1)}&refRole=Keep%20seal")
            await _ready(pg)
            await pw.expect(pg.locator(NOTICE)).to_be_visible()
            await pg.locator(".ca-composer__input").fill("New date")
            await pg.wait_for_function("key => JSON.parse(sessionStorage.getItem(key))?.draft === 'New date'", arg=key)
            await pg.reload(wait_until="domcontentloaded")
            await _ready(pg)
            saved = await pg.evaluate("key => JSON.parse(sessionStorage.getItem(key))", key)
            assert (saved["skillId"], saved["presetId"], saved["refs"][0]["notes"]) == ("missing-inkfold", "reserve", "Keep seal")
            state = await _state(pg)
            assert state["draft"] == "New date" and state["chip"] == state["canvas"] == 0
            await pg.get_by_test_id("skill-hidden-notice-close").click()
            await pg.wait_for_function("key => JSON.parse(sessionStorage.getItem(key))?.skillId === null", arg=key)
            assert mock_ws["quotes"] == mock_ws["submits"] == []
        finally:
            await browser.close()


async def test_725_edit_while_retrying_providers_keeps_skill_and_references(app_url, mock_ws, fake_agent, monkeypatch):
    import asyncio
    from urllib.parse import urlsplit

    from ComfyArt.api import bot

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_agent])
    _write_refs()
    waiting, release = asyncio.Event(), asyncio.Event()
    async with pw.async_playwright() as p:
        browser, pg = await _page(p)
        try:
            origin = urlsplit(app_url).netloc
            await pg.context.route("**/*", lambda route: route.continue_()
                                   if urlsplit(route.request.url).netloc == origin else route.abort())

            async def delayed(route):
                waiting.set()
                await release.wait()
                await route.continue_()

            status = "**/comfyart/bot/status*"
            await pg.route(status, lambda route: route.fulfill(status=503, json={"error": "offline"}))
            await pg.goto(app_url + f"?project=p725edit&new=1&skill=yingzao&mode=agent&ask={DRAFT}{_ref_qs(1)}")
            await _ready(pg)
            await pg.unroute(status)
            await pg.route(status, delayed)
            sends = []
            pg.on("request", lambda r: sends.append(r) if r.url.endswith("/send") else None)
            button = pg.locator('button[data-slot="send"]')
            await button.click()
            await asyncio.wait_for(waiting.wait(), 5)
            await pg.locator(".ca-composer__input").fill("Revised date")
            async with pg.expect_response(status) as pending:
                release.set()
            await (await pending.value).finished()
            await pg.evaluate("() => new Promise(requestAnimationFrame)")
            state = await _state(pg)
            assert not sends and state["draft"] == "Revised date" and state["chip"] == state["loose"] == 1
            async with pg.expect_request("**/send") as sent:
                await button.click()
            body = (await sent.value).post_data_json
            assert body["text"] == "Revised date" and body["skill_id"] == "yingzao" and len(body["refs"]) == 1
            assert len(sends) == 1 and mock_ws["quotes"] == mock_ws["submits"] == []
        finally:
            release.set()
            await browser.close()


async def test_725_late_chat_creation_cannot_redirect_skill_brief(app_url, mock_ws, fake_agent, monkeypatch):
    import asyncio
    from urllib.parse import urljoin

    from ComfyArt.api import bot

    monkeypatch.setattr(bot, "list_providers", lambda: [fake_agent])
    _write_refs()
    waiting, release = asyncio.Event(), asyncio.Event()
    async with pw.async_playwright() as p:
        browser, pg = await _page(p, lang="en")
        try:
            project = "p725late"
            endpoint = urljoin(app_url, "/api/comfyart/bot/chats")
            target = await pg.request.post(endpoint, data={
                "project": project, "title": "Other draft", "provider": fake_agent.id,
            })
            assert target.ok
            await pg.goto(app_url + f"?project={project}&new=1&skill=yingzao&mode=agent&ask={DRAFT}{_ref_qs(1)}")
            await _ready(pg)

            async def hold_creation(route):
                if route.request.method != "POST":
                    return await route.continue_()
                response = await route.fetch()
                waiting.set()
                await release.wait()
                await route.fulfill(response=response)

            sends = []
            pg.on("request", lambda r: sends.append(r.url) if r.url.endswith("/send") else None)
            await pg.route(endpoint, hold_creation)
            await pg.locator('button[data-slot="send"]').click()
            await asyncio.wait_for(waiting.wait(), 5)
            await pg.get_by_title("Chat History", exact=True).click()
            await pg.locator(".ca-history__item").get_by_text("Other draft", exact=True).click()
            composer = pg.locator(".ca-composer__input")
            await composer.fill("New brief")
            async with pg.expect_response(endpoint) as pending:
                release.set()
            await (await pending.value).finished()
            await pg.evaluate("() => new Promise(requestAnimationFrame)")
            await pw.expect(composer).to_have_value("New brief")
            await pg.get_by_title("Chat History", exact=True).click()
            await pw.expect(pg.locator('.ca-history__item[data-on="true"]')).to_contain_text("Other draft")
            assert not sends and mock_ws["quotes"] == mock_ws["submits"] == []
        finally:
            release.set()
            await browser.close()
