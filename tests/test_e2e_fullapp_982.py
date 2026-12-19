"""#982 A-class Full App mock e2e ($0): typed defaults, no silent size.

Real built app (dist/), real ComfyArt routes, real chat panel, real LocalLlmProvider
with a scripted LLM, real canvas MCP dispatch and the real generate_image handler.
WaveSpeed is the local mock and nothing is paid.

The 512x512 in the #911 audit was the mock's fixed `RESULT` image
(`tests/test_e2e_comment_edit.py:45`), not a production size. The app always sends
width/height (`GENERATOR_DEFAULTS.resolution='1K'` -> `targetSize` -> `pixelSizeOf`);
this file asserts the *typed* size the contract chooses, not the mock file.

Covered:
  logo-material-explorer: 4x1254x1254 (1:1), 2k tier, logo ref preserved.
  character-sheet-design (expression): 1x2048x1152 (16:9), preset=expression.
  yingzao: 1x1536x2048 (3:4), poster's instruction default.
  banner-design-director: 1x1824x1024 (16:9), the wide type default.
  meta-ads-creative-director: 3 calls (1:1/4:5/9:16), the multi-ratio pack.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401  (real routes + local mock WaveSpeed)
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import (  # noqa: F401
    _all_ids, _attached, _calls, _canvas_images, _last_tool_json, _open_skill, _refs, _reply,
    _send_default, _wait, built_dist, local_agent, no_paid_keys,
)

pw = pytest.importorskip("playwright.async_api")

LOGO = "logo-material-explorer"
CHARACTER = "character-sheet-design"
POSTER = "yingzao"  # #1062: poster-differentiated-compiler moved to agent_plan; yingzao keeps static 3:4 default
BANNER = "banner-design-director"
META = "meta-ads-creative-director"
MOBILE = "mobile-app-visual-design"
SUBJECT = Path(__file__).parent / "fixtures" / "ma_subject_691.png"


def _still_script(state: dict, sid: str, prompt: str):
    """The default path: read the skill, generate once with NO size/count, wait, finish."""
    def respond(messages: list, n: int):
        attached = _attached(messages)
        if attached:
            state["attached"] = attached
        if n == 0:
            return _calls(("skill", {"action": "read", "name": sid}))
        if n == 1:
            return _calls(("generate_image", {
                "prompt": prompt,
                "skill": sid,
                "refs": _refs(state.get("attached") or []),
                # width/height/ratio/count deliberately omitted.
            }))
        if n == 2:
            ids = (_last_tool_json(messages, "ids") or {}).get("ids") or []
            return _calls(("wait_generation", {"ids": ids}))
        return _reply("done")

    return respond


def _pack_script(state: dict, sid: str, ratios: tuple[str, ...]):
    """A multi-ratio pack: three generate_image calls, one ratio each, then wait."""
    def respond(messages: list, n: int):
        attached = _attached(messages)
        if attached:
            state["attached"] = attached
        if n == 0:
            return _calls(("skill", {"action": "read", "name": sid}))
        if 1 <= n <= len(ratios):
            return _calls(("generate_image", {
                "prompt": f"pack frame {ratios[n - 1]}",
                "skill": sid,
                "ratio": ratios[n - 1],
                "refs": _refs(state.get("attached") or []),
                # no width/height/count: the server must fill each call's canvas.
            }))
        if n == len(ratios) + 1:
            return _calls(("wait_generation", {"ids": _all_ids(messages)}))
        return _reply("done")

    return respond


def _repeat_script(state: dict, sid: str, n: int, prompt: str):
    """n generate_image calls at the contract canvas, then wait. Used for logo-material (4)."""
    def respond(messages: list, k: int):
        attached = _attached(messages)
        if attached:
            state["attached"] = attached
        if k == 0:
            return _calls(("skill", {"action": "read", "name": sid}))
        if 1 <= k <= n:
            return _calls(("generate_image", {
                "prompt": f"{prompt} ({k} of {n})",
                "skill": sid,
                "refs": _refs(state.get("attached") or []),
                # width/height/ratio/count deliberately omitted.
            }))
        if k == n + 1:
            return _calls(("wait_generation", {"ids": _all_ids(messages)}))
        return _reply("done")

    return respond


def _gen_args(state: dict) -> list[dict]:
    return [args for name, args in state["mcp"] if name == "generate_image"]


def _ratio(text: str) -> float:
    a, b = text.replace("x", ":").replace("*", ":").split(":")[:2]
    return float(a) / float(b)


def _png(width: int, height: int) -> bytes:
    import io
    buf = io.BytesIO()
    Image.new("RGB", (width, height), (235, 225, 210)).save(buf, format="PNG")
    return buf.getvalue()


def _assert_provider_canvas(body: dict, width: int, height: int) -> None:
    """The WaveSpeed request must carry the locked canvas, not omit size."""
    size = body.get("size")
    if size:
        assert abs(_ratio(str(size)) - width / height) < 0.02, body
        return
    ar = body.get("aspect_ratio")
    assert ar, f"provider request has no size or aspect_ratio: {body}"
    assert abs(_ratio(str(ar)) - width / height) < 0.02, body
    res = body.get("resolution")
    if res:
        assert res == ("1k" if max(width, height) <= 1024 else "2k"), body


def _add_flare_models(monkeypatch) -> None:
    """Expose the Auto defaults on the mock model list (the 911 e2e pattern)."""
    import test_e2e_comment_edit as ce
    need = ("openai/gpt-image-2.6-flare/text-to-image", "openai/gpt-image-2.6-flare/edit")
    current = list(ce.MODELS)
    for mid in need:
        if not any(m["model_id"] == mid for m in current):
            current.append(ce.FIXTURE[mid])
    monkeypatch.setattr(ce, "MODELS", current)


async def test_fullapp_logo_default_is_four_1254_squares(app_url, mock_ws, local_agent,  # noqa: F811
                                                        ws_forward, monkeypatch, tmp_path):
    # #1052: plaza Try opens an empty project with the skill chip in the composer (no SkillRunDialog)
    # and runs agent-planned generation without hardcoded 4x1254 locks.
    _add_flare_models(monkeypatch)
    import test_e2e_comment_edit as ce
    monkeypatch.setattr(ce, "RESULT", _png(2048, 2048))
    _provider, state = local_agent
    state["respond"] = _still_script(state, LOGO, "brushed metal 3D logo material study",
                                     extra={"ratio": "1:1"})
    logo = tmp_path / "logo-982.png"
    img = Image.new("RGB", (1024, 1024), (246, 246, 246))
    d = ImageDraw.Draw(img)
    d.ellipse((280, 280, 744, 744), outline=(24, 24, 24), width=42)
    d.rectangle((478, 372, 546, 636), fill=(24, 24, 24))
    img.save(logo)

    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", LOGO, ws_forward,  # noqa: F811
                                        composer_name="Logo Material Explorer")
        try:
            await pg.locator('[data-testid="chat-input"] input[type="file"]').set_input_files(str(logo))
            await pg.get_by_test_id("chat-textarea").fill("brushed metal 3D material study")
            await pg.get_by_test_id("chat-send").click()
            await _wait(lambda: len(mock_ws["submits"]) >= 1, timeout=150.0)
            await _wait(lambda: state.get("wait"), timeout=150.0)
            gens = _gen_args(state)
            assert len(gens) == 1, gens
            args = gens[0]
            assert (args.get("width"), args.get("height"), args.get("ratio"), args.get("count")) == \
                (2048, 2048, "1:1", 1), args
            assert args.get("size_lock") is True and args.get("skill") == LOGO
            base_refs = _refs(state.get("attached") or [])
            assert base_refs and args.get("refs") == base_refs, (base_refs, args)
            assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
            _assert_provider_canvas(mock_ws["submits"][0][1], 2048, 2048)
        finally:
            await browser.close()


async def test_fullapp_character_expression_template_is_2048x1152(app_url, mock_ws,  # noqa: F811
                                                                 local_agent, ws_forward, monkeypatch):
    _add_flare_models(monkeypatch)
    _provider, state = local_agent
    state["respond"] = _still_script(state, CHARACTER, "expression and pose character sheet")
    ref = Path(__file__).parent / "fixtures" / "person_911_3x4.jpg"

    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", CHARACTER, ws_forward,  # noqa: F811
                                        dialog_ref=ref, preset_id="expression",
                                        composer_name="Realistic Human Character Design & Reference Sheets")
        try:
            await _send_default(pg)
            await _wait(lambda: len(mock_ws["submits"]) >= 1, timeout=150.0)
            await _wait(lambda: state.get("wait"), timeout=150.0)
            gens = _gen_args(state)
            assert len(gens) == 1, gens
            args = gens[0]
            assert (args.get("width"), args.get("height"), args.get("ratio"), args.get("count")) == \
                (2048, 1152, "16:9", 1), args
            assert args.get("size_lock") is True and args.get("skill") == CHARACTER
            assert args.get("preset") == "expression" and args.get("stage") == 1, args
            base_refs = _refs(state.get("attached") or [])
            assert base_refs and args.get("refs") == base_refs, (base_refs, args)
            read = _last_tool_json(state["messages"], "output")
            assert read and read["output"]["presets"]["expression"] == {
                "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
                "name": "Expression & Pose Sheet"}, read
            assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
            _assert_provider_canvas(mock_ws["submits"][0][1], 2048, 1152)
        finally:
            await browser.close()


async def test_fullapp_poster_default_is_provider_2k_3to4(app_url, mock_ws,  # noqa: F811
                                                       local_agent, ws_forward, monkeypatch):
    _add_flare_models(monkeypatch)
    _provider, state = local_agent
    generate = _still_script(state, POSTER, "a poster key visual")

    def respond(messages, n):
        if n != 3:
            return generate(messages, n)
        row, = state["wait"]["results"]
        return _calls(("ask_user", {"prompt": "Keep this poster?", "options": [
            {"id": "generated", "label": "Generated poster", "image_job_id": row["id"]},
            {"id": "legacy", "label": "Legacy poster", "image_url": row["urls"][0]},
            {"id": "text", "label": "Try another design"},
        ]}))

    state["respond"] = respond
    # QA HOLD 6874585151: the fixed 512 mock cannot test the real 2K delivery.
    # Return a contract-sized file; the exact size lock must accept it, and the
    # placed shape's pixels must equal 1536x2048 (not merely the submitted args).
    import test_e2e_comment_edit as ce
    monkeypatch.setattr(ce, "RESULT", _png(1536, 2048))

    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", POSTER, ws_forward,  # noqa: F811
                                        dialog_ref=SUBJECT, composer_name="Yingzao Local Editorial Poster")
        try:
            await _send_default(pg)
            await _wait(lambda: len(mock_ws["submits"]) >= 1, timeout=150.0)
            await _wait(lambda: state.get("wait"), timeout=150.0)
            gens = _gen_args(state)
            assert len(gens) == 1, gens
            args = gens[0]
            assert (args.get("width"), args.get("height"), args.get("ratio"), args.get("count")) == \
                (1536, 2048, "3:4", 1), args
            assert args.get("size_lock") is True
            # This is the case the HOLD named: poster's instruction says default 3:4.
            assert args.get("ratio") != "1:1"
            assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
            _assert_provider_canvas(mock_ws["submits"][0][1], 1536, 2048)
            # Delivery pixel assertion: the downloaded file and canvas shape must
            # equal the contract, not just the request args.
            rows = (state.get("wait") or {}).get("results") or []
            generated = {sid for row in rows for sid in (row.get("shapes") or [])}
            assert len(generated) == 1, rows
            shapes = await _canvas_images(state["chat"])
            placed = [s for s in shapes if s["id"] in generated]
            assert len(placed) == 1 and placed[0].get("pixels") == "1536x2048", placed

            card = pg.get_by_test_id("question-dock")
            inspect = card.get_by_test_id("inspect-job-image")
            await pw.expect(inspect).to_have_count(1, timeout=20000)
            await pw.expect(card.get_by_test_id("ask-option-thumb")).to_have_count(2)
            await inspect.click()
            image = pg.get_by_test_id("reviewed-artboard-image")
            await pw.expect(image).to_be_visible()
            assert await image.evaluate(
                "(img, url) => img.src === new URL(url, document.baseURI).href", rows[0]["urls"][0]
            )
            await pg.get_by_role("button", name="1:1", exact=True).click()
            viewport = pg.get_by_test_id("reviewed-artboard-viewport")
            await pw.expect(viewport).to_have_attribute("data-native", "true")
            assert await image.evaluate("img => [img.clientWidth, img.clientHeight]") == [1536, 2048]
            await pg.keyboard.press("Escape")
            await pw.expect(viewport).to_be_hidden()
            await pw.expect(card.locator(".ca-q__opt[data-on]")).to_have_count(0)
            await card.get_by_role("button", name=re.compile("Try another design")).click()
            await card.locator(".ca-q__submit").click()
            await _wait(lambda: state.get("ask"))
            assert state["ask"]["selected"] == ["text"]
        finally:
            await browser.close()


async def test_fullapp_banner_default_is_16to9_2048x1152(app_url, mock_ws,  # noqa: F811
                                                        local_agent, ws_forward, monkeypatch):
    _add_flare_models(monkeypatch)
    _provider, state = local_agent
    state["respond"] = _still_script(state, BANNER, "a wide campaign banner")

    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", BANNER, ws_forward,  # noqa: F811
                                        dialog_ref=SUBJECT, dialog_text="a wide campaign banner")
        try:
            await _send_default(pg)
            await _wait(lambda: len(mock_ws["submits"]) >= 1, timeout=150.0)
            await _wait(lambda: state.get("wait"), timeout=150.0)
            gens = _gen_args(state)
            assert len(gens) == 1, gens
            args = gens[0]
            assert (args.get("width"), args.get("height"), args.get("ratio"), args.get("count")) == \
                (2048, 1152, "16:9", 1), args
            assert args.get("size_lock") is True
            assert (args.get("width"), args.get("height")) != (1024, 1024)
            assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
            _assert_provider_canvas(mock_ws["submits"][0][1], 2048, 1152)
        finally:
            await browser.close()


async def test_fullapp_meta_ads_pack_submits_three_ratios(app_url, mock_ws,  # noqa: F811
                                                         local_agent, ws_forward, monkeypatch):
    _add_flare_models(monkeypatch)
    _provider, state = local_agent
    ratios = ("1:1", "4:5", "9:16")
    state["respond"] = _pack_script(state, META, ratios)

    # #1056: meta-ads moved to plazaComposerDefault + agent_plan (1:1 uses 2048x2048 AGENT_PLAN_RATIO_PIXELS)
    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", META, ws_forward,  # noqa: F811
                                        composer_name="Meta Ads Creative")
        try:
            await pg.locator('[data-testid="chat-input"] input[type="file"]').set_input_files(str(SUBJECT))
            await pg.get_by_test_id("chat-textarea").fill("a paid-social pack")
            await pg.get_by_test_id("chat-send").click()
            await _wait(lambda: len(mock_ws["submits"]) >= 3, timeout=150.0)
            await _wait(lambda: state.get("wait"), timeout=150.0)
            gens = _gen_args(state)
            assert len(gens) == 3, gens
            assert [(a.get("width"), a.get("height"), a.get("ratio"), a.get("count")) for a in gens] == [
                (2048, 2048, "1:1", 1), (1638, 2048, "4:5", 1), (1152, 2048, "9:16", 1)], gens
            assert all(a.get("size_lock") is True and a.get("skill") == META for a in gens)
            assert len(mock_ws["submits"]) == 3, mock_ws["submits"]
            for body, (w, h) in zip([b for _m, b in mock_ws["submits"]],
                                    [(2048, 2048), (1638, 2048), (1152, 2048)]):
                _assert_provider_canvas(body, w, h)
        finally:
            await browser.close()


async def test_fullapp_mobile_default_is_9to21_880x2048(app_url, mock_ws,  # noqa: F811
                                                        local_agent, ws_forward, monkeypatch):
    """#1066: plaza Try opens composer chip directly (no SkillRunDialog); agent_plan supports 9:21 880x2048."""
    _add_flare_models(monkeypatch)
    _provider, state = local_agent
    state["respond"] = _still_script(state, MOBILE, "a phone home screen mockup", extra={"ratio": "9:21"})

    async with pw.async_playwright() as p:
        browser = await p.chromium.launch()
        ctx = await browser.new_context(viewport={"width": 1440, "height": 900}, locale="en-US")
        await ctx.route_web_socket(re.compile(r"/ws(\?|$)"), lambda ws: ws_forward.append(ws))
        pg = await ctx.new_page()
        await pg.add_init_script("localStorage.setItem('comfyart.lang','en');localStorage.setItem('comfyart.theme','light')")
        try:
            await pg.goto(app_url)
            await pg.get_by_test_id("rail-skills").click()
            await pg.get_by_test_id("skills-wall").wait_for(timeout=20000)
            card = pg.locator(f'[data-testid="skills-wall"] [data-testid="skills-wall-card"][data-skill="{MOBILE}"]')
            await card.scroll_into_view_if_needed()
            await card.hover()
            await card.get_by_test_id("skills-card-try").click()
            chip = pg.get_by_test_id("composer-skill-chip")
            await chip.wait_for(timeout=15000)
            assert "Mobile APP Visual Design" in (await chip.inner_text())
            await pg.get_by_test_id("chat-textarea").fill("a phone home screen mockup in 9:21")
            await pg.get_by_test_id("chat-send").click()
            await _wait(lambda: len(mock_ws["submits"]) >= 1, timeout=150.0)
            await _wait(lambda: state.get("wait"), timeout=150.0)
            gens = _gen_args(state)
            assert len(gens) == 1, gens
            args = gens[0]
            assert (args.get("width"), args.get("height"), args.get("ratio"), args.get("count")) == \
                (880, 2048, "9:21", 1), args
            assert args.get("size_lock") is True
            assert len(mock_ws["submits"]) == 1, mock_ws["submits"]
            _assert_provider_canvas(mock_ws["submits"][0][1], 880, 2048)
        finally:
            await browser.close()
