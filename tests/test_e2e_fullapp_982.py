"""#982 A-class Full App mock e2e ($0): typed defaults, no silent size.

Real built app (dist/), real ComfyArt routes, real chat panel, real LocalLlmProvider
with a scripted LLM, real canvas MCP dispatch and the real generate_image handler.
WaveSpeed is the local mock and nothing is paid.

The 512x512 in the #911 audit was the mock's fixed `RESULT` image
(`tests/test_e2e_comment_edit.py:45`), not a production size. The app always sends
width/height (`GENERATOR_DEFAULTS.resolution='1K'` -> `targetSize` -> `pixelSizeOf`);
this file asserts the *typed* size the contract chooses, not the mock file.

Covered:
  logo-material-explorer: plaza, material choice, approved quote, one 2048x2048 logo study.
  character-sheet-design: plaza brief, one approved 2048x1152 expression and pose sheet.
  yingzao: 1x1536x2048 (3:4), poster's instruction default.
  banner-design-director: 1x2048x1152 (16:9), the wide type default.
  meta-ads-creative-director: one anchored 16:9 direction board, then a direction choice.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from ask_card_pages import read_page, wait_dock
from mock_wavespeed_images import assert_provider_canvas
from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401  (real routes + local mock WaveSpeed)
from test_skill_e2e_portrait_studio import ws_forward  # noqa: F401
from test_a_class_fullapp_e2e_911 import (  # noqa: F401
    _all_ids, _attached, _calls, _canvas_images, _last_tool_json, _open_skill, _refs, _reply,
    _send_default, _submit_option, _wait, built_dist, local_agent, no_paid_keys,
)

pw = pytest.importorskip("playwright.async_api")

LOGO = "logo-material-explorer"
CHARACTER = "character-sheet-design"
POSTER = "yingzao"  # #1062: poster-differentiated-compiler moved to agent_plan; yingzao keeps static 3:4 default
BANNER = "banner-design-director"
META = "meta-ads-creative-director"
MOBILE = "mobile-app-visual-design"
SUBJECT = Path(__file__).parent / "fixtures" / "ma_subject_691.png"


def _still_script(state: dict, sid: str, prompt: str, *, ratio: str | None = None):
    """Read the skill, generate without width, height, or count, then wait and finish."""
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
                **({"ratio": ratio} if ratio else {}),
            }))
        if n == 2:
            ids = (_last_tool_json(messages, "ids") or {}).get("ids") or []
            return _calls(("wait_generation", {"ids": ids}))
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


def _add_flare_models(monkeypatch) -> None:
    """Expose the Auto defaults on the mock model list (the 911 e2e pattern)."""
    import test_e2e_comment_edit as ce
    need = ("openai/gpt-image-2.6-flare/text-to-image", "openai/gpt-image-2.6-flare/edit")
    current = list(ce.MODELS)
    for mid in need:
        if not any(m["model_id"] == mid for m in current):
            current.append(ce.FIXTURE[mid])
    monkeypatch.setattr(ce, "MODELS", current)


def _confirmed_image_script(state, skill, question: dict, plans: dict, *, review=None, after_image=None):
    """Script the model while exercising the real question, quote, and generation tools.

    A review adds a free confirmation before the quote. A post-image question is
    sent only after wait_generation reports a placed image.
    """
    def respond(messages, step):
        if step == 0:
            state["attached"] = _attached(messages)
            return _calls(
                ("skill", {"action": "read", "name": skill}),
                ("ask_user", {"questions": [question]}),
            )
        if step == 1:
            answer = _last_tool_json(messages, "answers")
            (picked,) = answer["answers"][question["id"]]["selected"]
            state["image_job"] = {
                "skill": skill, **plans[picked], "refs": _refs(state["attached"]),
                "ref_modes": ["content"], "count": 1,
            }
            if review:
                reply = _calls(("ask_user", {"questions": [review["question"]]}))
                reply["choices"][0]["message"]["content"] = review["summary"]
                return reply
        if review:
            step -= 1
            if step == 1:
                answer = _last_tool_json(messages, "answers")
                selected = answer["answers"][review["question"]["id"]]["selected"]
                if selected != [review["approve"]]:
                    return _reply("The plan needs adjustment before I can quote it.")
        if step == 1:
            return _calls(("quote_plan", {"steps": [{"tool": "generate_image", "arguments": state["image_job"]}]}))
        if step == 2:
            if not _last_tool_json(messages, "start"):
                return _reply("The image was not confirmed.")
            return _calls(("generate_image", state["image_job"]))
        if step == 3:
            return _calls(("wait_generation", {"ids": _all_ids(messages)}))
        if step == 4 and after_image and any(
            row.get("shapes") for row in (state.get("wait") or {}).get("results", [])
        ):
            return _calls(("ask_user", {"questions": [after_image]}))
        return _reply("The approved image is ready.")

    return respond


def _use_provider_pricing(provider, monkeypatch):
    # Restore the production pricing code for these local HTTP test servers.
    for name in ("_price_one", "_models_for", "_threshold"):
        monkeypatch.delattr(provider, name)


@pytest.mark.parametrize("wrong_submit_geometry", [False, True], ids=["approved-post", "wrong-provider-geometry"])
async def test_fullapp_logo_agent_plan_submits_one_2k_square(app_url, mock_ws, local_agent,  # noqa: F811
                                                            ws_forward, monkeypatch, tmp_path, wrong_submit_geometry):
    from ComfyArt.api import wavespeed

    _add_flare_models(monkeypatch)
    provider, state = local_agent
    _use_provider_pricing(provider, monkeypatch)
    finishes = {"titanium": "Brushed titanium", "bronze": "Cast bronze"}
    question = {"id": "finish", "prompt": "Which material should the logo use?", "allow_other": True,
                "options": [{"id": key, "label": label} for key, label in finishes.items()]}
    plans = {key: {"prompt": f"{label} 3D logo material study preserving the original mark", "ratio": "1:1"}
             for key, label in finishes.items()}
    state["respond"] = _confirmed_image_script(state, LOGO, question, plans)
    if wrong_submit_geometry:
        build_payload = wavespeed.build_payload

        async def build_small_image(session, schema, inputs, model):
            payload = await build_payload(session, schema, inputs, model)
            if "resolution" in payload:
                payload["resolution"] = "1k"
            elif "size" in payload:
                payload["size"] = "1024*1024"
            else:
                payload.update(width=1024, height=1024)
            return payload

        monkeypatch.setattr(wavespeed, "build_payload", build_small_image)
    logo = tmp_path / "logo-982.png"
    img = Image.new("RGB", (1024, 1024), (246, 246, 246))
    d = ImageDraw.Draw(img)
    d.ellipse((280, 280, 744, 744), outline=(24, 24, 24), width=42)
    d.rectangle((478, 372, 546, 636), fill=(24, 24, 24))
    img.save(logo)

    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", LOGO, ws_forward,  # noqa: F811
                                        plaza_direct=True)
        try:
            await pg.locator('.ca-composer input[type="file"]').set_input_files(str(logo))
            await pg.get_by_test_id("composer-capsule").first.wait_for(timeout=15000)
            await pg.locator(".ca-composer__input").fill("Make one square finish study of this logo; skip the white-model preview.")
            await _send_default(pg)
            question = await read_page(await wait_dock(pg))
            assert question["selected"] == [0], question
            assert question["placeholders"][0] is not None, question
            assert "Cast bronze" in question["labels"][0], question
            assert not mock_ws["quotes"] and not mock_ws["submits"] and not mock_ws["uploads"]
            await _submit_option(pg, 1)

            quote = pg.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=20000)
            assert not mock_ws["submits"] and not mock_ws["uploads"]
            (price_request,) = mock_ws["quotes"]
            assert_provider_canvas(price_request["input"], 2048, 2048)
            await quote.get_by_test_id("chat-inline-confirm-ok").click()
            await _wait(lambda: state.get("wait"), timeout=30)
            gens = _gen_args(state)
            assert len(gens) == 1, gens
            args = gens[0]
            assert (args.get("width"), args.get("height"), args.get("ratio"), args.get("count")) == \
                (2048, 2048, "1:1", 1), args
            assert args.get("size_lock") is True and args.get("skill") == LOGO
            base_refs = _refs(state.get("attached") or [])
            assert base_refs and args.get("refs") == base_refs, (base_refs, args)
            ((submitted_model, submitted_body),) = mock_ws["submits"]
            assert submitted_model == price_request["model_id"]
            assert submitted_body["images"] == [str(mock_ws["url"].with_path("/cdn/up.png"))]
            assert mock_ws["uploads"] == [hashlib.sha256(logo.read_bytes()).hexdigest()]
            assert "Cast bronze" in submitted_body["prompt"]
            if wrong_submit_geometry:
                assert_provider_canvas(submitted_body, 1024, 1024)
                with pytest.raises(AssertionError):
                    assert_provider_canvas(submitted_body, 2048, 2048)
            else:
                assert_provider_canvas(submitted_body, 2048, 2048)
                (result,) = state["wait"]["results"]
                (generated_id,) = result["shapes"]
                images = await _canvas_images(state["chat"])
                (placed,) = [shape for shape in images if shape["id"] == generated_id]
                assert placed["pixels"] == "2048x2048", placed
        finally:
            await browser.close()


async def test_fullapp_character_approved_expression_sheet_is_2048x1152(app_url, mock_ws,  # noqa: F811
                                                                       local_agent, ws_forward, monkeypatch):
    _add_flare_models(monkeypatch)
    provider, state = local_agent
    _use_provider_pricing(provider, monkeypatch)
    question = {
        "id": "sheet", "prompt": "Which sheet should the messenger reference use?", "allow_other": True,
        "options": [{"id": "turnaround", "label": "Front-and-back turnaround (1:1)"},
                    {"id": "expression", "label": "Expression and pose sheet (16:9)"}],
    }
    plans = {
        "turnaround": {"prompt": "Front-and-back turnaround preserving the messenger's face and outfit", "ratio": "1:1"},
        "expression": {"prompt": "Text-free expression and pose sheet preserving the messenger's face and outfit", "ratio": "16:9"},
    }
    state["respond"] = _confirmed_image_script(state, CHARACTER, question, plans)
    ref = Path(__file__).parent / "fixtures" / "person_911_3x4.jpg"

    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", CHARACTER, ws_forward,  # noqa: F811
                                        plaza_direct=True)
        try:
            await pg.locator('.ca-composer input[type="file"]').set_input_files(str(ref))
            await pg.get_by_test_id("composer-capsule").first.wait_for(timeout=15000)
            await pg.locator(".ca-composer__input").fill(
                "Use the attached messenger portrait for one character reference sheet. Keep the outfit and omit all text.")
            await _send_default(pg)
            card = await read_page(await wait_dock(pg))
            assert card["selected"] == [0] and card["placeholders"][0] is not None, card
            assert "Expression and pose sheet (16:9)" in card["labels"][0], card
            assert not mock_ws["quotes"] and not mock_ws["uploads"] and not mock_ws["submits"]
            await _submit_option(pg, 1)

            quote = pg.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=20000)
            (price_request,) = mock_ws["quotes"]
            assert_provider_canvas(price_request["input"], 2048, 1152)
            assert not mock_ws["uploads"] and not mock_ws["submits"]
            await quote.get_by_test_id("chat-inline-confirm-ok").click()

            await _wait(lambda: state.get("wait"), timeout=30)
            (args,) = _gen_args(state)
            assert (args["width"], args["height"], args["ratio"], args["count"]) == (2048, 1152, "16:9", 1), args
            assert args["size_lock"] and args["skill"] == CHARACTER and not args.get("preset"), args
            assert args["refs"] == _refs(state["attached"])

            ((model, submitted),) = mock_ws["submits"]
            assert model == price_request["model_id"]
            assert_provider_canvas(submitted, 2048, 1152)
            assert "expression and pose sheet" in submitted["prompt"].lower()
            assert submitted["images"] == [str(mock_ws["url"].with_path("/cdn/up.png"))]
            assert mock_ws["uploads"] == [hashlib.sha256(ref.read_bytes()).hexdigest()]

            (result,) = state["wait"]["results"]
            (generated_id,) = result["shapes"]
            images = await _canvas_images(state["chat"])
            (placed,) = [shape for shape in images if shape["id"] == generated_id]
            assert placed["pixels"] == "2048x1152", placed
        finally:
            await browser.close()


async def test_fullapp_poster_default_is_provider_2k_3to4(app_url, mock_ws,  # noqa: F811
                                                       local_agent, ws_forward, monkeypatch):
    _add_flare_models(monkeypatch)
    _provider, state = local_agent
    state["respond"] = _still_script(state, POSTER, "a poster key visual")
    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", POSTER, ws_forward,  # noqa: F811
                                        dialog_ref=SUBJECT, dialog_text="a poster key visual")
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
            assert_provider_canvas(mock_ws["submits"][0][1], 1536, 2048)
            # Verify the placement of the mock image produced from the captured POST.
            rows = (state.get("wait") or {}).get("results") or []
            generated = {sid for row in rows for sid in (row.get("shapes") or [])}
            assert len(generated) == 1, rows
            shapes = await _canvas_images(state["chat"])
            placed = [s for s in shapes if s["id"] in generated]
            assert len(placed) == 1 and placed[0].get("pixels") == "1536x2048", placed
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
            assert_provider_canvas(mock_ws["submits"][0][1], 2048, 1152)
        finally:
            await browser.close()


async def test_fullapp_meta_ads_asks_for_direction_after_one_board(app_url, mock_ws,  # noqa: F811
                                                                  local_agent, ws_forward, monkeypatch):
    _add_flare_models(monkeypatch)
    provider, state = local_agent
    _use_provider_pricing(provider, monkeypatch)
    placement = {
        "id": "placement", "prompt": "Which placement will the final ad use?", "allow_other": True,
        "options": [{"id": "feed", "label": "Feed (4:5)"}, {"id": "stories", "label": "Stories (9:16)"}],
    }
    plans = {option["id"]: {
        "prompt": f"Compare clean studio and outdoor Meta ad directions for {option['label']} using the attached product",
        "ratio": "16:9",
    } for option in placement["options"]}
    direction = {
        "id": "direction", "prompt": "Which direction from the board should become the ad?",
        "allow_other": True,
        "options": [{"id": "studio", "label": "Clean studio"}, {"id": "outdoor", "label": "Outdoor"}],
    }
    state["respond"] = _confirmed_image_script(state, META, placement, plans, after_image=direction)

    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", META, ws_forward,  # noqa: F811
                                        plaza_direct=True)
        try:
            await pg.locator('.ca-composer input[type="file"]').set_input_files(str(SUBJECT))
            await pg.get_by_test_id("composer-capsule").first.wait_for(timeout=15000)
            await pg.locator(".ca-composer__input").fill(
                "Use this product photo in a Meta ad. Compare directions on one board before making the ad.")
            await _send_default(pg)
            intake = await read_page(await wait_dock(pg))
            assert intake["selected"] == [0] and intake["placeholders"][0] is not None, intake
            assert "Feed (4:5)" in intake["labels"][0], intake
            assert not mock_ws["quotes"] and not mock_ws["uploads"] and not mock_ws["submits"]
            await _submit_option(pg, 0)

            quote = pg.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=20000)
            (price_request,) = mock_ws["quotes"]
            assert_provider_canvas(price_request["input"], 2048, 1152)
            assert not mock_ws["uploads"] and not mock_ws["submits"]
            await quote.get_by_test_id("chat-inline-confirm-ok").click()

            review = await read_page(await wait_dock(pg))
            assert review["selected"] == [0] and review["placeholders"][0] is not None, review
            assert "Clean studio" in review["labels"][0] and "Outdoor" in review["labels"][0], review
            (args,) = _gen_args(state)
            assert (args["width"], args["height"], args["ratio"], args["count"]) == (2048, 1152, "16:9", 1), args
            assert args["size_lock"] and args["skill"] == META and args["refs"] == _refs(state["attached"])
            ((model, submitted),) = mock_ws["submits"]
            assert model == price_request["model_id"]
            assert_provider_canvas(submitted, 2048, 1152)
            assert submitted["images"] == [str(mock_ws["url"].with_path("/cdn/up.png"))]
            assert mock_ws["uploads"] == [hashlib.sha256(SUBJECT.read_bytes()).hexdigest()]
            (result,) = state["wait"]["results"]
            (generated_id,) = result["shapes"]
            (placed,) = [shape for shape in await _canvas_images(state["chat"]) if shape["id"] == generated_id]
            assert placed["pixels"] == "2048x1152", placed
            assert mock_ws["quotes"] == [price_request]
        finally:
            await browser.close()


async def test_fullapp_mobile_default_quotes_one_16to9_board_after_two_cards(
    app_url, mock_ws, local_agent, ws_forward, monkeypatch,
):
    _add_flare_models(monkeypatch)
    provider, state = local_agent
    _use_provider_pricing(provider, monkeypatch)
    spec = {
        "id": "direction", "prompt": "Which platform and visual direction should the transit board use?",
        "allow_other": True,
        "options": [{"id": "ios", "label": "High-contrast iOS"}, {"id": "android", "label": "Calm Android"}],
    }
    coverage = "Home, Departures, and Saved Trips share a tab bar. Show Default, Loading, Empty, Error, and Success states."
    review = {
        "question": {"id": "coverage", "prompt": "Do these screens and five states cover the first board?",
                     "allow_other": True,
                     "options": [{"id": "keep", "label": "Keep the screens and states"},
                                 {"id": "adjust", "label": "Adjust the coverage"}]},
        "summary": coverage,
        "approve": "keep",
    }
    plans = {option["id"]: {
        "prompt": f"{option['label']} transit app visual direction board. {coverage} Include the palette, typography, and components.",
        "ratio": "16:9",
    } for option in spec["options"]}
    choose_direction = {
        "id": "next", "prompt": "How should we use the direction board?", "allow_other": True,
        "options": [{"id": "use", "label": "Use this direction for the detailed screens"},
                    {"id": "revise", "label": "Revise the direction first"}],
    }
    state["respond"] = _confirmed_image_script(state, MOBILE, spec, plans,
                                               review=review, after_image=choose_direction)

    async with pw.async_playwright() as p:
        browser, pg = await _open_skill(p, app_url, "en", MOBILE, ws_forward, plaza_direct=True)
        try:
            await pg.locator(".ca-composer__input").fill(
                "Build one design direction board for a transit app with Home, Departures, and Saved Trips. Keep labels concise.")
            await _send_default(pg)
            for question, pick in ((spec, 1), (review["question"], 0)):
                dock = await wait_dock(pg)
                await dock.get_by_text(question["prompt"], exact=True).wait_for(timeout=15000)
                card = await read_page(dock)
                assert card["selected"] == [0] and card["placeholders"][0] is not None, card
                assert card["labels"][0] == [option["label"] for option in question["options"]], card
                if question is review["question"]:
                    await pg.get_by_text(coverage, exact=True).wait_for(timeout=15000)
                assert not mock_ws["quotes"] and not mock_ws["uploads"] and not mock_ws["submits"]
                await _submit_option(pg, pick)

            quote = pg.get_by_test_id("chat-inline-planquote")
            await quote.wait_for(timeout=20000)
            (price_request,) = mock_ws["quotes"]
            assert_provider_canvas(price_request["input"], 2048, 1152)
            assert not mock_ws["uploads"] and not mock_ws["submits"]
            await quote.get_by_test_id("chat-inline-confirm-ok").click()

            direction_dock = await wait_dock(pg, timeout=30000)
            await direction_dock.get_by_text(choose_direction["prompt"], exact=True).wait_for(timeout=15000)
            (args,) = _gen_args(state)
            assert (args["width"], args["height"], args["ratio"], args["count"]) == (2048, 1152, "16:9", 1), args
            assert args["size_lock"] and args["skill"] == MOBILE and not args.get("preset"), args
            ((model, submitted),) = mock_ws["submits"]
            assert model == price_request["model_id"] and not mock_ws["uploads"]
            assert_provider_canvas(submitted, 2048, 1152)
            assert "Calm Android" in submitted["prompt"] and coverage in submitted["prompt"]
            assert (await read_page(direction_dock))["selected"] == [0]

            (result,) = state["wait"]["results"]
            (generated_id,) = result["shapes"]
            images = await _canvas_images(state["chat"])
            (placed,) = [shape for shape in images if shape["id"] == generated_id]
            assert placed["pixels"] == "2048x1152", placed
        finally:
            await browser.close()
