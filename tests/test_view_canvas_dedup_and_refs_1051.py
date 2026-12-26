from pathlib import Path
"""#1051: General fixes for view_canvas repeat loop, readonly_limit nudge, and cross-stage refs guidance."""
import json
import re

import pytest

from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.wavespeed import build_payload, load_config
from ComfyArt.bot import local_llm
from types import SimpleNamespace
from ComfyArt.bot.providers import TurnHandle
from ComfyArt.bot.guide import AGENT_GUIDE
from ComfyArt.bot.local_llm import (
    LocalLlmProvider,
    _VIEW_CANVAS_UNCHANGED_NOTE,
    _view_canvas_key,
)
from ComfyArt.bot.run_budget import READONLY_LIMIT_NUDGE
from ComfyArt.bot.skill_output import apply_generate
from test_agent_budget_391 import Rig, calls, stop_of, store  # noqa: F401


@pytest.mark.parametrize("ids", [[], ["shape:a"], ["shape:a", "shape:b"]])
def test_view_canvas_distinguishes_mobile_and_detail_previews(ids):
    def key(size):
        return _view_canvas_key("view_canvas", {"ids": ids, "max_px": size})

    mobile = key(320)
    detail = key(640)
    assert not local_llm._already_viewed(detail, {mobile})
    assert not local_llm._already_viewed(mobile, {detail})
    assert local_llm._already_viewed(key(639), {mobile})
    assert local_llm._already_viewed(key(900), {_view_canvas_key("view_canvas", {"ids": ids})})
    assert key(4096) == key(2048)


def test_view_canvas_key_normalizes_targets():
    assert _view_canvas_key("get_canvas", {"ids": ["shape:a"]}) == ""
    assert not _view_canvas_key("view_canvas", {"skill_image": {"id": "kit", "path": "photo.png"}})
    assert _view_canvas_key("view_canvas", {}) == _view_canvas_key("view_canvas", {"ids": []})
    group = _view_canvas_key("view_canvas", {"ids": ["shape:a", "shape:b"]})
    assert group == _view_canvas_key("view_canvas", {"ids": ["shape:b", "shape:a", "shape:a"]})
    assert group != _view_canvas_key("view_canvas", {"ids": ["shape:a", "shape:c"]})
    sheet = {"ids": ["shape:a", "shape:b"], "contact_sheet": True}
    key = _view_canvas_key("view_canvas", sheet)
    assert key and key == _view_canvas_key("view_canvas", {**sheet, "thumbnail_grayscale": False})


def test_view_canvas_crop_key_includes_region_and_preview_size():
    crop = {"x": 507, "y": 508, "width": 1546, "height": 423}
    mobile = {"ids": ["shape:banner"], "crop": crop, "max_px": 320}
    key = _view_canvas_key("view_canvas", mobile)
    assert key == _view_canvas_key("view_canvas", {**mobile, "crop": dict(reversed(list(crop.items())))})
    assert key != _view_canvas_key("view_canvas", {**mobile, "max_px": 390})
    assert key != _view_canvas_key("view_canvas", {**mobile, "crop": {**crop, "x": 508}})
    assert key != _view_canvas_key("view_canvas", {"ids": mobile["ids"]})


@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_view_canvas_unchanged_skips_image_and_resets_after_mutation(monkeypatch, lang):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    mcp_calls: list[tuple[str, dict]] = []

    async def fake_mcp(self, session, endpoint, name, args):
        mcp_calls.append((name, dict(args)))
        if name == "view_canvas":
            return '{"ok": true, "shapes": 2}', ["data:image/png;base64,iVBORw0KGgo="]
        if name == "wait_generation":
            return '{"done": true, "ids": ["shape:c"]}', []
        return '{"ok": true}', []

    monkeypatch.setattr(LocalLlmProvider, "_mcp_call_tool", fake_mcp)

    async def fake_wait(self, session, endpoint, args, llm_model, handle):
        mcp_calls.append(("wait_generation", dict(args)))
        return '{"done": true, "ids": ["shape:c"]}'

    monkeypatch.setattr(LocalLlmProvider, "_wait_stage_done", fake_wait)

    turn = SimpleNamespace(chat_id="c1", user_text="test", mcp_endpoint="http://127.0.0.1:1/mcp")
    handle = TurnHandle()
    events = []

    async def emit(ev):
        events.append(ev)

    viewed: set[str] = set()

    def make_item(name, args, tc_id):
        return {"name": name, "args": args, "id": tc_id, "skill_key": "", "cached": False}

    # 1st view_canvas: executes MCP and attaches image_url
    out1 = await provider._emit_mcp(
        make_item("view_canvas", {"ids": ["shape:a", "shape:b"], "max_px": 1024}, "tc1"),
        session=None, turn=turn, emit=emit, handle=handle, done=[], lang=lang,
        skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
    )
    assert len(mcp_calls) == 1
    assert any(m["role"] == "user" and any(p.get("type") == "image_url" for p in m["content"]) for m in out1)
    assert _view_canvas_key("view_canvas", {"ids": ["shape:a", "shape:b"]}) in viewed

    # Non-mutating tool (focus) does NOT invalidate viewed_canvas
    await provider._emit_mcp(
        make_item("focus", {"ids": ["shape:a", "shape:b"]}, "tc_focus"),
        session=None, turn=turn, emit=emit, handle=handle, done=[], lang=lang,
        skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
    )
    assert _view_canvas_key("view_canvas", {"ids": ["shape:a", "shape:b"]}) in viewed

    # 2nd view_canvas on same shapeIds (different order & max_px=900): skipped, no image_url, lightweight summary hint
    out2 = await provider._emit_mcp(
        make_item("view_canvas", {"ids": ["shape:b", "shape:a"], "max_px": 900}, "tc2"),
        session=None, turn=turn, emit=emit, handle=handle, done=[], lang=lang,
        skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
    )
    assert len(mcp_calls) == 2  # only view_canvas #1 + focus; view_canvas #2 did not hit MCP
    assert len(out2) == 1 and out2[0]["role"] == "tool"
    assert out2[0]["content"] == _VIEW_CANVAS_UNCHANGED_NOTE[lang]
    assert not any(m["role"] == "user" for m in out2)

    # Canvas-mutating step (wait_generation landing new shapes) clears viewed_canvas
    await provider._emit_mcp(
        make_item("wait_generation", {"ids": ["job:1"]}, "tc3"),
        session=None, turn=turn, emit=emit, handle=handle, done=[], lang=lang,
        skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
    )
    assert viewed == set()

    # 3rd view_canvas after mutation: calls MCP and attaches image_url again
    out3 = await provider._emit_mcp(
        make_item("view_canvas", {"ids": ["shape:a", "shape:b"], "max_px": 900}, "tc4"),
        session=None, turn=turn, emit=emit, handle=handle, done=[], lang=lang,
        skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
    )
    assert len(mcp_calls) == 4
    assert any(m["role"] == "user" and any(p.get("type") == "image_url" for p in m["content"]) for m in out3)


async def test_view_canvas_error_is_not_cached(monkeypatch):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    calls_n = 0

    async def fake_mcp(self, session, endpoint, name, args):
        nonlocal calls_n
        calls_n += 1
        if calls_n == 1:
            return "[error] browser timeout", []
        return '{"ok": true}', ["data:image/png;base64,iVBORw0KGgo="]

    monkeypatch.setattr(LocalLlmProvider, "_mcp_call_tool", fake_mcp)
    turn = SimpleNamespace(chat_id="c1", user_text="test", mcp_endpoint="http://127.0.0.1:1/mcp")
    viewed: set[str] = set()
    item = {"name": "view_canvas", "args": {"ids": ["shape:x"]}, "id": "tc1", "skill_key": "", "cached": False}

    async def emit(_):
        pass

    await provider._emit_mcp(
        item, session=None, turn=turn, emit=emit, handle=TurnHandle(), done=[], lang="en",
        skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
    )
    assert viewed == set()
    out2 = await provider._emit_mcp(
        item, session=None, turn=turn, emit=emit, handle=TurnHandle(), done=[], lang="en",
        skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
    )
    assert calls_n == 2
    assert any(m["role"] == "user" for m in out2)
    assert _view_canvas_key("view_canvas", item["args"]) in viewed

    # A nearby size is a retry. Half width is a separate legibility check, once per revision.
    for limit, attached in [(900, False), (512, True), (512, False), (1024, False), (2048, True), (4096, False)]:
        messages = await provider._emit_mcp(
            {**item, "args": {"ids": ["shape:x"], "max_px": limit}},
            session=None, turn=turn, emit=emit, handle=TurnHandle(), done=[], lang="en",
            skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
        )
        assert any(m["role"] == "user" for m in messages) is attached

    await provider._emit_mcp(
        {**item, "name": "update_shapes", "args": {"updates": [{"id": "shape:x", "x": 20}]}},
        session=None, turn=turn, emit=emit, handle=TurnHandle(), done=[], lang="en",
        skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
    )
    assert not viewed


async def test_readonly_limit_uses_summary_nudge(monkeypatch, store):
    seen_prompts: list[str] = []

    def llm(msgs, n):
        for m in msgs:
            if m.get("role") == "user" and isinstance(m.get("content"), str):
                seen_prompts.append(m["content"])
        return calls(("get_canvas", {"page": f"p{n}"}))

    r = Rig(monkeypatch, llm, store=store)
    res, _ = await r.send("检查所有页面")
    assert stop_of(res)["sub"] == "readonly_limit"
    expected_prefix = READONLY_LIMIT_NUDGE["zh"].split("{why}")[0]
    assert any(p.startswith(expected_prefix) and "max_px" in p and "最终总结" in p for p in seen_prompts)


def test_agent_guide_has_general_refs_extension_guidance_without_hardcoding():
    assert "follow-up views, back panels, detail shots, or lifestyle and scene extensions" in AGENT_GUIDE
    assert "pass the hero design's image shape id in refs" in AGENT_GUIDE
    # Must stay completely general — no skill-id or unregistered slash-pair hardcoding
    assert "product-packaging-design" not in AGENT_GUIDE
    slash_pairs = set(re.findall(r"\b[a-z0-9-]+/[a-z0-9.\-]+(?:/[a-z0-9.\-]+)?\b", AGENT_GUIDE))
    assert "lifestyle/scene" not in slash_pairs


@pytest.mark.parametrize("skill", ["", "product-packaging-design"])
def test_refs_back_panel_and_scene_auto_route_and_preserve_aspect_ratio(skill):
    """PM check: back panel (dense Chinese, 4:5) & lifestyle scene (16:9) with hero refs
    must route to a Chinese-typography-capable edit model and preserve requested ratio (never 1:1 / 2048)."""
    cfg = load_config()
    cjk_edit_models = {
        "openai/gpt-image-2/edit",
        "openai/gpt-image-2.6-flare/edit",
        "openai/gpt-image-2.6-sunburst/edit",
    }

    back_prompt = (
        "Flat lay back panel of the specialty coffee stand-up pouch from the reference, "
        "matching brand palette and material, dense Chinese typography layout: "
        "配料：100%云南阿拉比卡咖啡豆，净含量：250g，烘焙度：中浅烘焙，冲泡建议，营养成分表，条形码"
    )
    scene_prompt_zh = (
        "Warm editorial lifestyle photograph of the matte ceramic-white coffee pouch from the reference "
        "on a walnut table beside a glass pour-over carafe in soft morning sunlight, "
        "preserving the exact front label 山雾咖啡 and emblem"
    )
    scene_prompt_en = (
        "Warm editorial lifestyle photograph of the matte ceramic-white coffee pouch from the reference "
        "on a walnut table beside a glass pour-over carafe in soft morning sunlight"
    )

    cases = [
        ("back_4_5", back_prompt, "4:5", (1638, 2048)),
        ("scene_zh_16_9", scene_prompt_zh, "16:9", (2048, 1152)),
        ("scene_en_16_9", scene_prompt_en, "16:9", (2048, 1152)),
    ]
    for label, prompt, ratio, expected_px in cases:
        args = apply_generate({"prompt": prompt, "refs": ["shape:hero1"], "ratio": ratio}, skill)
        sel = canvas.select_model("generate_image", args, cfg)
        model_id, q_inputs = canvas.quote_route("generate_image", args, cfg)

        assert sel["model"] in cjk_edit_models, f"{label} ({skill}) routed to unexpected model {sel}"
        assert model_id == sel["model"]
        assert q_inputs.get("ratio") == ratio, f"{label} ({skill}) lost ratio: {q_inputs}"
        assert q_inputs.get("ratio") != "1:1"
        assert q_inputs.get("images") == ["ref-1"]
        if skill == "product-packaging-design":
            assert (q_inputs.get("width"), q_inputs.get("height")) == expected_px
            assert (q_inputs.get("width"), q_inputs.get("height")) != (2048, 2048)


async def test_refs_edit_models_build_payload_preserves_4_5_and_16_9():
    """Verify wavespeed.build_payload emits exact requested aspect_ratio for GPT Image edit models."""
    schema = {
        "properties": {
            "prompt": {"type": "string"},
            "images": {"type": "array", "items": {"type": "string"}},
            "aspect_ratio": {"type": "string", "enum": ["1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9"]},
            "resolution": {"type": "string", "enum": ["1k", "2k"]},
        },
        "required": ["prompt", "images"],
    }
    for model_id, ratio, w, h in [
        ("openai/gpt-image-2/edit", "4:5", 1638, 2048),
        ("openai/gpt-image-2.6-flare/edit", "16:9", 2048, 1152),
    ]:
        p_ratio = await build_payload(
            None, schema,
            {"prompt": "test", "images": ["https://example.com/hero.png"], "ratio": ratio},
            model=model_id,
        )
        assert p_ratio["aspect_ratio"] == ratio
        p_px = await build_payload(
            None, schema,
            {"prompt": "test", "images": ["https://example.com/hero.png"], "ratio": ratio, "width": w, "height": h},
            model=model_id,
        )
        assert p_px["aspect_ratio"] == ratio


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_append_wait_refs_hint_adds_valid_json_hint_for_placed_shapes(lang):
    from ComfyArt.bot.local_llm import _append_wait_refs_hint

    raw = json.dumps({
        "status": "done",
        "results": [{
            "id": "shape:task1",
            "status": "done",
            "placed": True,
            "generation_succeeded": True,
            "delivered": 1,
            "shapes": ["shape:hero_placed_1"],
        }],
    })
    out = _append_wait_refs_hint(raw, lang)
    parsed = json.loads(out)
    assert parsed["results"] == json.loads(raw)["results"]
    assert ("未返回成品像素" if lang == "zh" else "no output pixels") in parsed["review_hint"]
    assert "refs_hint" in parsed
    assert "shape:hero_placed_1" in parsed["refs_hint"]
    assert "arguments.refs" in parsed["refs_hint"]
    assert "quote_plan" in parsed["refs_hint"]

    # Idempotent if already present
    assert _append_wait_refs_hint(out, lang) == out


def test_append_wait_refs_hint_skips_running_or_failed_or_non_json():
    from ComfyArt.bot.local_llm import _append_wait_refs_hint

    running = json.dumps({"status": "running", "results": [{"id": "shape:1", "status": "running"}]})
    assert _append_wait_refs_hint(running, "zh") == running

    failed = json.dumps({
        "status": "done",
        "results": [{"id": "shape:1", "status": "done", "placed": False, "generation_succeeded": False}],
    })
    assert _append_wait_refs_hint(failed, "en") == failed

    assert _append_wait_refs_hint("not json", "zh") == "not json"


def test_plan_quote_rule_and_packaging_skill_require_refs_and_no_invented_facts():
    from ComfyArt.bot.local_llm import _PLAN_QUOTE_RULE

    assert "steps[].arguments.refs" in _PLAN_QUOTE_RULE
    assert "quote_plan prices the image-edit model" in _PLAN_QUOTE_RULE

    skills_ts = Path("src/skills.ts").read_text(encoding="utf-8")
    assert "When files are uploaded, pass shape ids in refs (ref_modes content) on every generate_image call." not in skills_ts
    assert "once a hero or front image is placed on the canvas, also pass that placed shape id in refs" in skills_ts
    assert "Do not invent facts the brief did not provide" in skills_ts


async def test_quote_plan_with_refs_back_panel_and_scene_routes_edit_model_ratio_and_credits():
    """PM check: quote_plan for back panel (3:4, 4:5 dense Chinese) & scene (16:9) with hero refs
    routes to Chinese-capable edit models, preserves ratio, and produces reasonable credit quotes."""
    from ComfyArt.bot.plan_quote import build_quote

    cfg = load_config()
    price_table = {
        "openai/gpt-image-2/edit": 0.09,
        "openai/gpt-image-2.6-flare/edit": 0.09,
        "openai/gpt-image-2.6-sunburst/edit": 0.09,
    }
    seen_priced: list[tuple[str, dict]] = []

    async def pricer(model_id: str, inputs: dict):
        seen_priced.append((model_id, dict(inputs)))
        return (price_table[model_id], "quote")

    async def models_for(tool: str):
        return [(k, v) for k, v in price_table.items()]

    def router(tool: str, arguments: dict, index: int = 0):
        return canvas.quote_route(tool, arguments, cfg)

    back_3_4 = (
        "Back panel of the same matte kraft stand-up coffee pouch, 250g medium roast beans, "
        "dense Chinese typography: 栖木咖啡 QIMU COFFEE，风味：坚果 · 焦糖 · 柑橘，烘焙度：中度烘焙，净含量 250g"
    )
    scene_16_9 = (
        "Warm editorial lifestyle photograph of the same matte kraft coffee pouch from the reference "
        "on a wooden counter beside a pour-over dripper in morning light, keeping the front 栖木咖啡 label"
    )

    steps = [
        {
            "text": "背面信息版 3:4",
            "tool": "generate_image",
            "arguments": {"prompt": back_3_4, "refs": ["shape:hero_placed_1"], "ratio": "3:4", "count": 1},
        },
        {
            "text": "生活场景延展 16:9",
            "tool": "generate_image",
            "arguments": {"prompt": scene_16_9, "refs": ["shape:hero_placed_1"], "ratio": "16:9", "count": 1},
        },
    ]

    q = await build_quote(
        steps, pricer=pricer, models_for=models_for, router=router,
        threshold=0.05, lang="zh",
    )
    assert len(seen_priced) == 2
    assert seen_priced[0][0] == "openai/gpt-image-2/edit"
    assert seen_priced[0][1].get("ratio") == "3:4"
    assert seen_priced[0][1].get("images") == ["ref-1"]
    assert seen_priced[1][0] in ("openai/gpt-image-2/edit", "openai/gpt-image-2.6-flare/edit")
    assert seen_priced[1][1].get("ratio") == "16:9"
    assert seen_priced[1][1].get("images") == ["ref-1"]
    # 2 steps × $0.09 = $0.18 = 18 credits (each step 9 credits <= 15 credits cap)
    assert round(q.total, 4) == 0.18
    assert q.units == 2
    assert q.total_credits == 18
    assert q.lines[0].price == "9 积分"
    assert q.lines[1].price == "9 积分"
    assert "GPT Image 2" in q.lines[0].text
    assert "1:1" not in str(seen_priced[0][1]) and "2048" not in str(seen_priced[0][1])
    assert "1:1" not in str(seen_priced[1][1]) and "2048" not in str(seen_priced[1][1])

    # Also verify 4:5 back panel + pure-English 16:9 lifestyle scene with refs
    seen_priced.clear()
    q2 = await build_quote(
        [
            {
                "text": "背面 4:5",
                "tool": "generate_image",
                "arguments": {"prompt": back_3_4, "refs": ["shape:hero_placed_1"], "ratio": "4:5", "count": 1},
            },
            {
                "text": "Lifestyle scene 16:9",
                "tool": "generate_image",
                "arguments": {
                    "prompt": "Warm lifestyle shot of the coffee pouch from reference on a cafe wooden counter",
                    "refs": ["shape:hero_placed_1"],
                    "ratio": "16:9",
                    "count": 1,
                },
            },
        ],
        pricer=pricer, models_for=models_for, router=router,
        threshold=0.05, lang="en",
    )
    assert seen_priced[0][0] == "openai/gpt-image-2/edit"
    assert seen_priced[0][1].get("ratio") == "4:5"
    assert seen_priced[1][0] in ("openai/gpt-image-2/edit", "openai/gpt-image-2.6-flare/edit")
    assert seen_priced[1][1].get("ratio") == "16:9"
    assert q2.total_credits == 18


async def test_canvas_review_preserves_one_pixel_color_in_small_previews(monkeypatch):
    import base64
    import io
    from PIL import Image, ImageDraw, JpegImagePlugin

    def line(width):
        png = io.BytesIO()
        image = Image.new("RGB", (width, 512), "#1b1c20")
        ImageDraw.Draw(image).line((17, 8, 17, 55), fill="#e02d64")
        image.save(png, "PNG")
        return "data:image/png;base64," + base64.b64encode(png.getvalue()).decode()

    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")

    async def relay(*_):
        return "{}", [line(513), line(512)]

    async def emit(_):
        pass

    monkeypatch.setattr(provider, "_mcp_call_tool", relay)
    turn = SimpleNamespace(chat_id="thin-line", user_text="", mcp_endpoint="unused")
    item = {"id": "read", "skill_key": "", "cached": False, "name": "view_canvas", "args": {"thumbnail_width": 512}}
    result = await provider._emit_mcp(item, session=None, turn=turn, emit=emit, handle=TurnHandle(),
                                      done=[], lang="en", skill_cache={}, llm_model="test")
    _, overview, thumbnail = result[-1]["content"]
    for part, sampling in ((overview, 2), (thumbnail, 0)):
        data = part["image_url"]["url"].split(",", 1)[1]
        with Image.open(io.BytesIO(base64.b64decode(data))) as image:
            assert JpegImagePlugin.get_sampling(image) == sampling
            if part is thumbnail:
                assert image.getpixel((17, 30)) == pytest.approx((224, 45, 100), abs=25)


def test_planner_sheet_preserves_thin_type_only_within_budget(monkeypatch):
    import base64
    from io import BytesIO
    from PIL import Image, JpegImagePlugin
    from ComfyArt.api import bot_media

    art = Image.new("RGB", (720, 440), "#009a9a")
    art.paste("#ee3244", (31, 20, 32, 80))
    buf = BytesIO()
    art.save(buf, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    def preview(flag):
        sent = local_llm._tool_preview_url("view_canvas", url, {"contact_sheet": flag})
        return base64.b64decode(sent.split(",", 1)[1])

    ordinary = preview(False)
    sheet = preview(True)
    with Image.open(BytesIO(sheet)) as image:
        assert image.size == art.size and JpegImagePlugin.get_sampling(image) == 0
        assert image.getpixel((31, 44)) == pytest.approx((238, 50, 68), abs=25)
    assert preview("true") == ordinary != sheet
    monkeypatch.setattr(bot_media, "_PLANNER_444_MAX_BYTES", len(sheet))
    assert preview(True) == sheet
    monkeypatch.setattr(bot_media, "_PLANNER_444_MAX_BYTES", len(sheet) - 1)
    assert preview(True) == ordinary


def test_planner_preserves_bounded_motion_sheet_chroma_only_for_video():
    import base64
    from io import BytesIO
    from PIL import Image, JpegImagePlugin

    def sheet(sampling):
        buf = BytesIO()
        art = Image.new("RGB", (768, 400), "#114fc7")
        art.paste("#e81b25", (27, 12, 28, 48))
        art.save(buf, "JPEG", quality=85, subsampling=sampling, comment=b"source-only")
        return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()

    for name, source, expected in (("view_video", 0, 0), ("view_video", 2, 2),
                                   ("view_canvas", 0, 2), ("other", 0, 2)):
        url = local_llm._tool_preview_url(name, sheet(source))
        raw = base64.b64decode(url.split(",", 1)[1])
        if name == "view_video":
            assert b"source-only" not in raw
        with Image.open(BytesIO(raw)) as image:
            assert JpegImagePlugin.get_sampling(image) == expected
            if expected == 0:
                assert image.getpixel((27, 30))[0] > 180


def test_planner_converts_profile_before_compositing():
    import base64
    from io import BytesIO
    from PIL import Image, features

    if not features.check("littlecms2"):
        pytest.skip("Pillow without LittleCMS")
    from PIL import ImageCms

    # Swap red/blue primaries in an in-memory matrix profile. No system
    # profiles or third-party fixture files required.
    matrix = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    red, blue = matrix.index(b"rXYZ"), matrix.index(b"bXYZ")
    matrix[red:red + 4], matrix[blue:blue + 4] = b"bXYZ", b"rXYZ"
    source = Image.new("RGBA", (96, 32), (210, 80, 30, 255))
    source.paste((210, 80, 30, 0), (48, 0, 96, 32))
    for profile, expected in [(bytes(matrix), (30, 80, 210)), (b"invalid", (210, 80, 30))]:
        png = BytesIO()
        source.save(png, "PNG", icc_profile=profile)
        url = local_llm.planner_image_url("data:image/png;base64," + base64.b64encode(png.getvalue()).decode())
        with Image.open(BytesIO(base64.b64decode(url.split(",")[1]))) as preview:
            assert preview.format == "JPEG" and not preview.info.get("icc_profile")
            assert preview.getpixel((12, 16)) == pytest.approx(expected, abs=4)
            assert preview.getpixel((74, 16)) == pytest.approx((229,) * 3, abs=4)

        data = base64.b64encode(png.getvalue()).decode()
        request = canvas.thumbnail_request({"thumbnail_only": True, "thumbnail_px": 64})
        _, thumb = canvas._review_thumbnail(data, request)
        sheet = canvas._compose_sheet([("a", data), ("b", data)], 2, 100, None, [{}, {}])
        for result, pos in [(thumb, (8, 8)), (sheet["_images"][0], (14, 50))]:
            with Image.open(BytesIO(base64.b64decode(result["data"]))) as image:
                assert image.getpixel(pos)[:3] == pytest.approx(expected, abs=2)
                assert not image.info.get("icc_profile")


def test_planner_linear_gray_reference():
    import base64
    from io import BytesIO
    from PIL import Image, features

    if not features.check("littlecms2"):
        pytest.skip("Pillow without LittleCMS")
    from PIL import ImageCms

    # Give an in-memory profile a single gray tone curve with gamma 1.
    profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
    profile[16:20] = b"GRAY"
    tag = profile.index(b"rTRC")
    profile[tag:tag + 4] = b"kTRC"
    start = int.from_bytes(profile[tag + 4:tag + 8], "big")
    profile[start:start + 16] = b"para" + bytes(8) + (65536).to_bytes(4, "big")
    for mode, fmt, value, level in [("L", "JPEG", 128, 188), ("LA", "PNG", (128, 128), 208),
                                    ("I;16", "PNG", 32768, 188)]:
        buf = BytesIO()
        Image.new(mode, (32, 32), value).save(buf, fmt, icc_profile=bytes(profile))
        uri = f"data:image/{fmt.lower()};base64," + base64.b64encode(buf.getvalue()).decode()
        result = local_llm.planner_image_url(uri)
        with Image.open(BytesIO(base64.b64decode(result.split(",")[1]))) as preview:
            assert preview.getpixel((16, 16)) == pytest.approx((level,) * 3, abs=2)


@pytest.mark.parametrize("mode,width", [("P", 3200), ("1", 3200), ("I;16", 3200), ("I;16", 240)])
def test_planner_preserves_png_tones_before_scaling(mode, width):
    import base64
    from io import BytesIO
    from PIL import Image

    source = Image.new(mode, (width, 96))
    options = {}
    if mode == "P":
        source.putpalette([20, 40, 160, 240, 150, 40])
        samples, colors = [0, 1], [(20, 40, 160), (240, 150, 40)]
    elif mode == "1":
        samples, colors = [0, 255], [(0, 0, 0), (255, 255, 255)]
    else:
        options["transparency"] = 16384
        samples = [16384, 16385, 32768, 49152]
        colors = [(v,) * 3 for v in (229, 64, 128, 191)]
    step = width // len(samples)
    for i, value in enumerate(samples):
        source.paste(Image.new(mode, (step, source.height), value), (step * i, 0))
    png = BytesIO()
    source.save(png, "PNG", **options)
    url = local_llm.planner_image_url("data:image/png;base64," + base64.b64encode(png.getvalue()).decode())
    assert url.startswith("data:image/jpeg;base64,")
    with Image.open(BytesIO(base64.b64decode(url.split(",")[1]))) as preview:
        assert preview.width == min(1568, width)
        for i, color in enumerate(colors):
            center = int((i + 0.5) * preview.width / len(colors)), preview.height // 2
            assert preview.getpixel(center) == pytest.approx(color, abs=4)


@pytest.mark.parametrize(
    "fmt,orientation,size,red_at,blue_at,background_at",
    [
        ("JPEG", 6, (48, 64), (35, 16), (11, 48), (23, 32)),
        ("PNG", 2, (64, 48), (47, 12), (15, 36), (31, 24)),
    ],
)
def test_planner_orientation(fmt, orientation, size, red_at, blue_at, background_at):
    import base64
    from io import BytesIO

    from PIL import Image, ImageDraw

    background = (229, 229, 229)
    red, blue = (230, 30, 40), (25, 65, 230)
    transparent = fmt == "PNG"
    image = Image.new("RGBA" if transparent else "RGB", (64, 48),
                      (0, 255, 0, 0) if transparent else background)
    draw = ImageDraw.Draw(image)
    draw.rectangle((8, 4, 24, 20), fill=red)
    draw.rectangle((40, 28, 56, 44), fill=blue)
    exif = Image.Exif()
    exif[274] = orientation
    source = BytesIO()
    image.save(source, fmt, exif=exif)

    encoded = base64.b64encode(source.getvalue()).decode("ascii")
    url = local_llm.planner_image_url(f"data:image/{fmt.lower()};base64,{encoded}")
    assert url.startswith("data:image/jpeg;base64,")
    with Image.open(BytesIO(base64.b64decode(url.split(",", 1)[1]))) as preview:
        assert preview.size == size
        for point, color in ((red_at, red), (blue_at, blue), (background_at, background)):
            assert preview.getpixel(point) == pytest.approx(color, abs=18)


async def test_dual_scale_review_uses_one_canvas_snapshot(monkeypatch):
    import base64
    import io
    from PIL import Image

    calls = []
    png = io.BytesIO()
    page = Image.new("P", (300, 500))
    page.putpalette([0, 0, 0, 255, 255, 255])
    page.putdata([0, 1] * 75000)
    page.save(png, "PNG")
    raw = base64.b64encode(png.getvalue()).decode()

    async def render(action, args, *_, **kwargs):
        calls.append((action, args))
        return {"png": raw, "width": 300, "height": 500}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    args = {"ids": ["shape:print"], "thumbnail_px": 160}
    result = await view(args)
    assert calls == [("view_canvas", {"ids": args["ids"]})]
    assert result["thumbnail"] == {"width": 96, "height": 160}
    full, small = result["_images"]
    assert full["data"] == raw
    with Image.open(io.BytesIO(base64.b64decode(small["data"]))) as image:
        assert image.size == (96, 160)
        assert 110 < image.getpixel((48, 80))[0] < 145
    key = _view_canvas_key("view_canvas", args)
    assert key and key != _view_canvas_key("view_canvas", {"ids": args["ids"]})
    assert key != _view_canvas_key("view_canvas", {**args, "thumbnail_px": 320})
    for bad in ({"thumbnail_px": True}, {"thumbnail_px": 513}, {"crop": {}}, {"contact_sheet": True}):
        with pytest.raises(ValueError, match="thumbnail_px"):
            await view({**args, **bad})
    assert len(calls) == 1
    fixed = {"ids": args["ids"], "thumbnail_width": 160}
    assert _view_canvas_key("view_canvas", fixed) not in ("", key)
    for bad in ({"thumbnail_px": 160}, {"thumbnail_width": False}, {"crop": {}}, {"contact_sheet": True}):
        with pytest.raises(ValueError, match="thumbnail_width"):
            await view({**fixed, **bad})
        assert not _view_canvas_key("view_canvas", {**fixed, **bad})
    at_width = await view(fixed)
    assert calls == [("view_canvas", {"ids": args["ids"]})] * 2
    assert at_width["thumbnail"] == {"width": 160, "height": 267}
    with Image.open(io.BytesIO(base64.b64decode(at_width["_images"][1]["data"]))) as image:
        assert image.size == (160, 267)
    for extra in ({}, {"thumbnail_px": 500}, {"thumbnail_width": 300}):
        result = await view({"ids": args["ids"], **extra})
        assert "thumbnail" not in result and len(result["_images"]) == 1

    # Even at native width, a grayscale check needs a separate image.
    color = io.BytesIO()
    Image.new("RGBA", (300, 500), (233, 45, 100, 121)).save(color, "PNG")
    raw = base64.b64encode(color.getvalue()).decode()
    gray = {**fixed, "thumbnail_grayscale": True}
    assert _view_canvas_key("view_canvas", gray) not in ("", _view_canvas_key("view_canvas", fixed))
    proof = await view({**gray, "thumbnail_width": 300})
    assert calls[-1] == ("view_canvas", {"ids": args["ids"]})
    assert proof["thumbnail"] == {"width": 300, "height": 500, "grayscale": True}
    full, mono = proof["_images"]
    assert full["data"] == raw
    with Image.open(io.BytesIO(base64.b64decode(mono["data"]))) as image:
        r, g, b, a = image.convert("RGBA").getpixel((0, 0))
        assert r == g == b and a == 121
    with pytest.raises(ValueError, match="thumbnail_grayscale"):
        await view({"thumbnail_grayscale": True})


async def test_thumbnail_only_isolates_first_read_and_allows_later_overview(monkeypatch):
    import base64
    import io
    from PIL import Image

    png = io.BytesIO()
    Image.new("RGB", (384, 512), "#234567").save(png, "PNG")
    raw = base64.b64encode(png.getvalue()).decode()
    calls = []

    async def render(action, args, *_, **kwargs):
        calls.append(args)
        return {"png": raw, "width": 384, "height": 512, "name": "Do not cue the reader"}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    frame = {"ids": ["shape:proof"]}
    pair = {**frame, "thumbnail_width": 96}
    first = {**pair, "thumbnail_only": True}
    result = await view(first)
    small, = result.pop("_images")
    assert result == {"thumbnail": {"width": 96, "height": 128}, "thumbnail_only": True}
    with Image.open(io.BytesIO(base64.b64decode(small["data"]))) as image:
        assert image.size == (96, 128)
    seen = {_view_canvas_key("view_canvas", first)}
    for other in [frame, pair, {**first, "thumbnail_grayscale": True}]:
        assert not local_llm._already_viewed(_view_canvas_key("view_canvas", other), seen)
    assert (await view(pair))["_images"] == [{"data": raw, "mime": "image/png"}, small]
    for bad in [{"thumbnail_only": True}, {**pair, "thumbnail_only": 1}]:
        with pytest.raises(ValueError, match="thumbnail_only"):
            await view(bad)
        assert not _view_canvas_key("view_canvas", bad)
    assert calls == [frame, frame]

    # A mark may be delivered as a favicon. Preserve the requested axis, even below 64 px.
    for field, limit, size in (("thumbnail_width", 32, (32, 43)), ("thumbnail_px", 16, (12, 16))):
        args = {**frame, field: limit, "thumbnail_only": True}
        proof = await view(args)
        assert proof["thumbnail"] == {"width": size[0], "height": size[1]}
        image, = proof["_images"]
        with Image.open(io.BytesIO(base64.b64decode(image["data"]))) as preview:
            assert preview.size == size
        assert not local_llm._already_viewed(_view_canvas_key("view_canvas", args), seen)
        with pytest.raises(ValueError, match=field):
            await view({**args, field: 15})
    assert calls == [frame] * 4


@pytest.mark.parametrize("external", [False, True])
@pytest.mark.parametrize("only", [False, True])
async def test_canvas_tall_thumbnail_matches_delivered_pixels(monkeypatch, external, only):
    import base64
    import io
    from PIL import Image
    from ComfyArt.api.bot_media import PLANNER_LONG_EDGE

    png = io.BytesIO()
    width = 320 if only else 384
    Image.new("RGB", (width, 1920), "#234567").save(png, "PNG")
    raw = base64.b64encode(png.getvalue()).decode()
    args = dict(ids=["shape:poster"], thumbnail_only=only, thumbnail_width=320, max_px=2048)

    async def submit(*_args, **_kwargs):
        return {"png": raw, "name": "Do not cue the reader"}

    monkeypatch.setattr(canvas, "submit_command", submit)
    view = canvas._relay("view_canvas")
    token = canvas.MCP_EXTERNAL.set(external)
    try:
        receipt = await view(dict(args))
    finally:
        canvas.MCP_EXTERNAL.reset(token)
    if only:
        image, = receipt.pop("_images")
        assert set(receipt) == {"thumbnail", "thumbnail_only"}
        assert receipt["thumbnail_only"] is True
    else:
        overview, image = receipt.pop("_images")
        assert overview["data"] == raw
    expected = (320, round(1920 * 320 / width)) if external else (round(width * PLANNER_LONG_EDGE / 1920), PLANNER_LONG_EDGE)
    with Image.open(io.BytesIO(base64.b64decode(image["data"]))) as thumbnail:
        assert thumbnail.size == expected
    assert receipt["thumbnail"] == dict(zip(("width", "height"), expected))
    if external:
        return

    url = local_llm.planner_image_url("data:image/png;base64," + image["data"], canvas_preview=True)
    assert url.startswith("data:image/jpeg;")
    with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as jpeg:
        assert jpeg.size == expected
    if only:
        source = "data:image/png;base64," + image["data"]
        size, digest, original = local_llm._thumbnail_readback(args, receipt, url, source)
        assert size == expected and digest and original


async def test_blind_canvas_missing_image_raises_without_leaking_metadata(monkeypatch):
    async def submit(*_args, **_kwargs):
        return {"name": "Do not cue the reader", "width": 320, "height": 1920}

    monkeypatch.setattr(canvas, "submit_command", submit)
    view = canvas._relay("view_canvas")
    with pytest.raises(ValueError) as exc:
        await view(dict(ids=["shape:poster"], thumbnail_only=True, thumbnail_width=320, max_px=2048))
    assert "Do not cue the reader" not in str(exc.value)


async def test_thumbnail_sampling_exposes_aliasing_without_reusing_the_normal_read(monkeypatch):
    import base64
    import io
    from PIL import Image

    # At 4:1 the two center samples are black. The area average is gray.
    buf = io.BytesIO()
    Image.frombytes("L", (320, 256), bytes([255, 0, 0, 255]) * (80 * 256)).save(buf, "PNG")

    async def render(action, options, *_, **kwargs):
        assert options == {"ids": ["shape:screen"]}
        return dict(png=base64.b64encode(buf.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    normal = dict(ids=["shape:screen"], thumbnail_only=True, thumbnail_width=80)
    stress = dict(normal, thumbnail_sampling="bilinear")
    assert local_llm._view_canvas_key("view_canvas", normal) != local_llm._view_canvas_key("view_canvas", stress)
    compare = dict(normal, thumbnail_sampling="compare", thumbnail_only=False)
    keys = {local_llm._view_canvas_key("view_canvas", a) for a in (normal, stress, compare)}
    assert all(keys) and len(keys) == 3
    pair = await view(compare.copy())
    assert pair["thumbnail"]["sampling"] == "compare"
    assert pair["thumbnail"]["peak_rgb_mae"] > 125
    assert len(pair["_images"]) == 2
    for options, other, expected in [(normal, stress, 128), (stress, normal, 0)]:
        receipt = await view(options.copy())
        preview, = receipt.pop("_images")
        url = "data:image/png;base64," + preview["data"]
        assert local_llm._valid_first_read(options, receipt, url)
        assert not local_llm._valid_first_read(other, receipt, url)
        assert preview == pair["_images"][int(options == stress)]
        with Image.open(io.BytesIO(base64.b64decode(preview["data"]))) as image:
            assert image.size == (80, 64)
            assert abs(image.convert("L").getpixel((40, 32)) - expected) <= 1

    flat = Image.new("RGB", (83, 65))
    peak = flat.copy()
    peak.paste("white", (51, 16, 62, 24))
    info, _ = canvas._sampling_comparison(flat, peak)
    assert info["peak_box_px"] == [51, 16, 62, 24] and info["peak_rgb_mae"] == 255
    assert canvas._sampling_comparison(flat, flat)[0]["peak_box_px"] is None


def test_gray16_canvas_preserves_tone_key_and_crop_precision():
    import base64
    import io
    from PIL import Image

    def png(level):
        image = Image.new("I;16", (64, 4), level)
        image.putpixel((0, 0), 32768)
        out = io.BytesIO()
        image.save(out, "PNG", transparency=32768)
        return base64.b64encode(out.getvalue()).decode()

    data = png(32769)
    req = canvas.ThumbnailRequest("thumbnail_width", 64, False, True, None, False, None, None)
    _, preview = canvas._review_thumbnail(data, req)
    with Image.open(io.BytesIO(base64.b64decode(preview["data"]))) as image:
        assert image.getpixel((0, 0))[3] == 0
        assert image.getpixel((1, 0)) == (128, 128, 128, 255)

    crop = {"x": 0, "y": 0, "width": 64, "height": 4}
    reply = {"crop": crop, "source_width": 64, "source_height": 4, "width": 64, "height": 4}
    other = png(32770)
    digests = [canvas.read_crop_pixels({"crop": crop}, reply, p, fingerprint=True)[1] for p in (data, other)]
    assert digests[0] != digests[1]
    sheet = canvas._compose_sheet([(None, data), (None, other)], 2, 68, [(64, 4)] * 2, [reply] * 2)
    assert sheet["tiles"][1]["pixels_match_first"] is False
    assert sheet["tiles"][1]["pixel_diff_count"] == 64 * 4 - 1  # Same transparent corner.
    assert sheet["tiles"][1]["pixel_diff_bounds"] == dict(x=0, y=0, width=64, height=4)


@pytest.mark.parametrize("mode", [{"thumbnail_grayscale": True}, {"thumbnail_spread": "light"}])
def test_thumbnail_does_not_invent_contrast_between_blue_and_gray(mode):
    import base64
    import io
    from PIL import Image

    # sRGB blue has Y=0.0722, almost the same as neutral 76/255 after decoding.
    source = Image.new("RGB", (64, 32), "blue")
    source.paste((76, 76, 76), (32, 0, 64, 32))
    buf = io.BytesIO()
    source.save(buf, "PNG")
    request = canvas.thumbnail_request(dict(thumbnail_only=True, thumbnail_width=64, **mode))
    _, preview = canvas._review_thumbnail(base64.b64encode(buf.getvalue()).decode(), request)
    with Image.open(io.BytesIO(base64.b64decode(preview["data"]))) as image:
        lo, hi = image.convert("L").getextrema()
        assert 75 <= lo <= hi <= 77


@pytest.mark.parametrize("mode", [{"thumbnail_grayscale": True},
                                  {"thumbnail_spread": "dark"}, {"thumbnail_spread": "light"}])
def test_thumbnail_reduction_does_not_outline_isoluminant_ink(mode):
    import base64
    import io
    from PIL import Image

    # Both inks map to sRGB gray 127. Mixing their RGB codes first invents dark seams.
    source = Image.new("RGB", (347, 160), "#008e8e")
    for x in range(9, 325, 17):
        source.paste("#ff0000", (x, 20, x + 8, 140))
    buf = io.BytesIO()
    source.save(buf, "PNG")
    request = canvas.thumbnail_request(dict(thumbnail_only=True, thumbnail_width=93, **mode))
    _, preview = canvas._review_thumbnail(base64.b64encode(buf.getvalue()).decode(), request)
    with Image.open(io.BytesIO(base64.b64decode(preview["data"]))) as image:
        assert image.width == 93
        assert image.convert("L").getextrema() == (127, 127)


async def test_thumbnail_spread_checks_clearance_at_viewing_size(monkeypatch):
    import base64
    import io
    from PIL import Image

    source = Image.new("L", (384, 256), 255)
    source.paste(0, (0, 0, 176, 256))
    source.paste(0, (184, 0, 384, 256))
    buf = io.BytesIO()
    source.save(buf, "PNG")

    async def render(action, options, *_, **kwargs):
        assert options == {"ids": ["shape:poster"]}
        return dict(png=base64.b64encode(buf.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    normal = dict(ids=["shape:poster"], thumbnail_only=True, thumbnail_width=96)
    args = dict(normal, thumbnail_spread="dark")
    receipt = await view(args.copy())
    preview, = receipt.pop("_images")
    url = "data:image/png;base64," + preview["data"]
    assert local_llm._valid_first_read(args, receipt, url)
    assert not local_llm._valid_first_read(normal, receipt, url)
    assert not local_llm._valid_first_read(dict(normal, thumbnail_spread="light"), receipt, url)
    with Image.open(io.BytesIO(base64.b64decode(preview["data"]))) as image:
        assert image.size == (96, 64)
        assert image.getextrema()[1] < 40  # 8 source pixels become 2, then close.
    for extra in ({"thumbnail_spread": None}, {"thumbnail_vision": "tritanopia"}, {"thumbnail_glare": True},
                  {"thumbnail_grayscale": True}, {"thumbnail_only": False}):
        with pytest.raises(ValueError, match="thumbnail_spread"):
            await view({**args, **extra})


async def test_thumbnail_vision_separates_readbacks_and_preserves_source(monkeypatch):
    import base64
    import io
    from PIL import Image

    source = Image.new("RGBA", (96, 64), "red")
    frame = {"ids": ["shape:map"]}

    async def render(action, options, *_, **kwargs):
        assert options == frame
        png = io.BytesIO()
        source.save(png, "PNG")
        return dict(png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    normal = dict(frame, thumbnail_only=True, thumbnail_width=96)
    keys = {_view_canvas_key("view_canvas", normal)}
    for mode, red in [("protanopia", (109, 95, 0)), ("deuteranopia", (163, 144, 0)), ("tritanopia", (255, 0, 15))]:
        args = dict(normal, thumbnail_vision=mode)
        key = _view_canvas_key("view_canvas", args)
        assert key and key not in keys
        keys.add(key)
        receipt = await view(args)
        preview, = receipt.pop("_images")
        url = "data:image/png;base64," + preview["data"]
        assert local_llm._valid_first_read(args, receipt, url)
        assert not local_llm._valid_first_read(normal, receipt, url)
        with Image.open(io.BytesIO(base64.b64decode(preview["data"]))) as image:
            assert image.getpixel((0, 0)) == pytest.approx(red, abs=1)
    assert source.getpixel((0, 0)) == (255, 0, 0, 255)
    source.putpixel((0, 0), (0, 0, 0, 254))
    with pytest.raises(ValueError, match="opaque"):
        await view(args)
    for change in ({"thumbnail_only": False}, {"thumbnail_vision": []}, {"thumbnail_vision": "other"},
                   {"thumbnail_glare": True}, {"thumbnail_grayscale": True}):
        with pytest.raises(ValueError, match="thumbnail_vision"):
            await view({**args, **change})


async def test_thumbnail_insets_cover_only_the_declared_edges(monkeypatch):
    import base64
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (96, 160), "white").save(buf, "PNG")

    async def render(action, options, *_, **kwargs):
        assert options == {"ids": ["shape:poster"]}
        return {"id": "shape:poster", "png": base64.b64encode(buf.getvalue()).decode()}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    normal = dict(ids=["shape:poster"], thumbnail_only=True, thumbnail_width=48)
    masked = dict(normal, thumbnail_insets={"bottom": 14, "right": 5})
    assert _view_canvas_key("view_canvas", normal) != _view_canvas_key("view_canvas", masked)
    result = await view(masked.copy())
    image, = result.pop("_images")
    src = "data:image/png;base64," + image["data"]
    assert local_llm._valid_first_read(masked, result, src)
    assert not local_llm._valid_first_read(normal, result, src)
    unmasked, = (await view(normal.copy()))["_images"]
    plain = "data:image/png;base64," + unmasked["data"]
    assert not local_llm._valid_first_read(masked, result, plain)
    with Image.open(io.BytesIO(base64.b64decode(image["data"]))) as small:
        assert small.size == (48, 80)
        expected = Image.new("RGB", small.size, "#808080")
        expected.paste("white", (0, 0, 43, 66))
        assert small.convert("RGB").tobytes() == expected.tobytes()
    async def stale(*_, **kwargs):
        return {"id": "shape:other", "png": base64.b64encode(buf.getvalue()).decode()}

    monkeypatch.setattr(canvas, "submit_command", stale)
    with pytest.raises(ValueError, match="Refresh the canvas"):
        await view(masked.copy())
    monkeypatch.setattr(canvas, "submit_command", render)
    for extra in ({"thumbnail_insets": {"top": 80}}, {"thumbnail_insets": {"left": True}},
                  {"thumbnail_only": False}, {"thumbnail_width": 128}):
        with pytest.raises(ValueError, match="thumbnail_insets"):
            await view({**masked, **extra})


async def test_thumbnail_overlays_leave_space_between_controls(monkeypatch):
    import base64
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (96, 64), "white").save(buf, "PNG")

    async def render(action, options, *_, **kwargs):
        assert options == {"ids": ["shape:cover"]}
        return {"id": "shape:cover", "png": base64.b64encode(buf.getvalue()).decode()}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    normal = dict(ids=["shape:cover"], thumbnail_only=True, thumbnail_width=48)
    button = dict(x=40, y=0, width=8, height=8)
    controls = [button, dict(x=36, y=26, width=12, height=6)]
    masked = dict(normal, thumbnail_overlays=controls)
    assert _view_canvas_key("view_canvas", normal) != _view_canvas_key("view_canvas", masked)
    reordered = dict(normal, thumbnail_overlays=[dict(reversed(list(r.items()))) for r in controls])
    assert _view_canvas_key("view_canvas", reordered) == _view_canvas_key("view_canvas", masked)
    result = await view(masked.copy())
    image, = result.pop("_images")
    src = "data:image/png;base64," + image["data"]
    assert local_llm._valid_first_read(masked, result, src)
    assert not local_llm._valid_first_read(normal, result, src)
    with Image.open(io.BytesIO(base64.b64decode(image["data"]))) as small:
        expected = Image.new("RGB", (48, 32), "white")
        expected.paste("#808080", (40, 0, 48, 8))
        expected.paste("#808080", (36, 26, 48, 32))
        assert small.convert("RGB").tobytes() == expected.tobytes()
    for boxes in ([], [dict(button, x=True)], [dict(button, y=25)], [button] * 9,
                  [dict(x=x, y=0, width=24, height=32) for x in (0, 24)]):
        with pytest.raises(ValueError, match="thumbnail_overlays"):
            await view(dict(normal, thumbnail_overlays=boxes))


async def test_squint_keeps_a_separate_composition_read(monkeypatch):
    import base64
    import io
    from PIL import Image

    async def render(action, options, *_, **kwargs):
        assert options == {"ids": ["shape:poster"]}
        return {"png": base64.b64encode(buf.getvalue()).decode()}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    normal = dict(ids=["shape:poster"], thumbnail_only=True, thumbnail_px=120)
    squint = dict(normal, thumbnail_squint=True)
    assert _view_canvas_key("view_canvas", normal) != _view_canvas_key("view_canvas", squint)
    for extra in ({"thumbnail_only": False}, {"thumbnail_glare": True}, {"thumbnail_squint": 1}):
        with pytest.raises(ValueError, match="squint"):
            await view({**squint, **extra})

    # A narrow strip still needs visible softening at native size.
    buf = io.BytesIO()
    Image.frombytes("L", (5, 120), (bytes(5) + b"\xff" * 5) * 60).save(buf, "PNG")
    result = await view(squint)
    image, = result.pop("_images")
    src = "data:image/png;base64," + image["data"]
    assert local_llm._valid_first_read(squint, result, src)
    assert not local_llm._valid_first_read(normal, result, src)
    with Image.open(io.BytesIO(base64.b64decode(image["data"]))) as small:
        assert small.size == (5, 120)
        assert 110 < small.convert("L").getpixel((2, 60)) < 145


async def test_thumbnail_glare_is_a_separate_opaque_first_read(monkeypatch):
    import base64
    import io
    from PIL import Image

    source = Image.new("RGBA", (96, 64), (0, 128, 255, 255))
    frame = {"ids": ["shape:slide"]}

    async def render(action, options, *_, **kwargs):
        assert options == frame
        png = io.BytesIO()
        source.save(png, "PNG")
        return dict(png=base64.b64encode(png.getvalue()).decode(), name="no hints")

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    normal = dict(frame, thumbnail_only=True, thumbnail_width=96)
    glare = dict(normal, thumbnail_glare=True)
    assert _view_canvas_key("view_canvas", glare) != _view_canvas_key("view_canvas", normal)
    result = await view(glare)
    preview, = result.pop("_images")
    assert result == {"thumbnail_only": True, "thumbnail": {"width": 96, "height": 64, "glare": True}}
    with Image.open(io.BytesIO(base64.b64decode(preview["data"]))) as image:
        assert image.getpixel((0, 0)) == (62, 138, 255)
    source.putpixel((0, 0), (0, 0, 0, 254))
    with pytest.raises(ValueError, match="opaque"):
        await view(glare)


def _first_read_png(width=96, height=64):
    import base64
    import io
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), "gray").save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()


async def test_first_read_rejects_overview_or_cues_before_caching(monkeypatch):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    args = dict(thumbnail_only=True, thumbnail_px=96)
    info = dict(width=96, height=64)
    receipt = dict(thumbnail_only=True, thumbnail=info)
    small = _first_read_png()

    async def relay(*_, **kwargs):
        return {"result": {"content": [{"type": "text", "text": json.dumps(reply)},
                                       {"type": "image", "data": pixels}]}}

    monkeypatch.setattr(provider, "_request_auxiliary_json", relay)
    tall = dict(receipt, thumbnail=dict(info, height=120)), _first_read_png(96, 120)
    for reply, pixels in [(receipt, _first_read_png(480, 320)), (receipt, small[:-40]),
                          (dict(receipt, title="cue"), small), (dict(receipt, thumbnail=dict(info, id="cue")), small),
                          tall]:
        text, images = await provider._mcp_call_tool(None, "unused", "view_canvas", args)
        assert text.startswith("[tool error]") and "cue" not in text and not images
    reply, pixels = tall
    width = dict(thumbnail_only=True, thumbnail_width=96)
    assert (await provider._mcp_call_tool(None, "unused", "view_canvas", width))[1]


def test_first_read_checks_visible_color_and_opacity():
    import base64
    import io
    from PIL import Image

    def accepts(image, **modes):
        buf = io.BytesIO()
        image.save(buf, "PNG")
        args = dict(ids=["loose:1"], thumbnail_only=True, thumbnail_width=96, **modes)
        info = dict(width=96, height=64, **{k.removeprefix("thumbnail_"): v for k, v in modes.items()})
        url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        return local_llm._valid_first_read(args, dict(thumbnail_only=True, thumbnail=info), url)

    art = Image.new("RGBA", (96, 64), "gray")
    assert accepts(art, thumbnail_spread="dark")
    art.putpixel((95, 63), (128, 128, 129, 255))
    assert not accepts(art, thumbnail_spread="dark")
    assert not accepts(art, thumbnail_grayscale=True)
    art.putpixel((95, 63), (129, 128, 128, 1))
    assert not accepts(art, thumbnail_grayscale=True)
    art.putpixel((95, 63), (129, 128, 128, 0))
    assert accepts(art, thumbnail_grayscale=True)
    assert not accepts(art, thumbnail_background="#ffffff")
    assert not accepts(art, thumbnail_glare=True)
    assert accepts(art)


async def test_thumbnail_glare_requires_both_requested_modes(monkeypatch):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    info = {"width": 96, "height": 64, "glare": True}

    async def relay(*_, **kwargs):
        return {"result": {"content": [
            {"type": "text", "text": json.dumps({"thumbnail_only": True, "thumbnail": info})},
            {"type": "image", "data": _first_read_png()}]}}

    monkeypatch.setattr(provider, "_request_auxiliary_json", relay)
    args = dict(thumbnail_width=96, thumbnail_only=True, thumbnail_glare=True, thumbnail_grayscale=True)
    call = provider._mcp_call_tool
    assert not (await call(None, "unused", "view_canvas", args))[1]
    info["grayscale"] = True
    assert (await call(None, "unused", "view_canvas", args))[1]


async def test_upload_preview_tracks_current_file_and_region(monkeypatch):
    import base64
    import io
    from PIL import Image
    from ComfyArt.api import bot_turns

    alias = "loose:7"
    upload = {alias: "/api/view?filename=first.png"}
    monkeypatch.setattr(bot_turns, "loose_src_map", lambda *a, **kw: upload)
    png = io.BytesIO()
    Image.new("RGB", (96, 64), "blue").save(png, "PNG")

    async def render(action, args, *_, **kw):
        assert args["_attached_image"] == upload[alias]
        return {"png": base64.b64encode(png.getvalue()).decode(), **echo}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    rect = dict(x=4, y=0, width=96, height=64)
    args = {"ids": [alias]}
    first = dict(args, thumbnail_width=96, thumbnail_only=True)
    detail = dict(args, crop=rect)
    assert not any(_view_canvas_key("view_canvas", a) for a in (args, first, detail))
    echo = {"id": alias}
    assert (await view(args))["id"] == alias
    upload[alias] = "/api/view?filename=second.png"
    for echo in ({}, {"id": "loose:8"}, {"id": alias, "skill_image": {}}, {"id": alias, "crop": rect}):
        with pytest.raises(ValueError, match="Unconfirmed upload"):
            await view(first)
    echo = dict(id=alias, crop=rect, width=96, height=64, source_width=100, source_height=64)
    assert (await view(detail))["crop"] == rect
    echo["crop"] = dict(rect, x=0)
    with pytest.raises(ValueError, match="Unconfirmed upload crop"):
        await view(detail)


async def test_thumbnail_background_on_transparent_mark(monkeypatch):
    import base64
    import io
    from PIL import Image
    from ComfyArt.api import bot_turns

    source = Image.new("RGBA", (96, 64), (230, 0, 0, 0))
    source.putpixel((1, 0), (255, 255, 255, 128))
    source.putpixel((2, 0), (255, 255, 255, 255))
    png = io.BytesIO()
    source.save(png, "PNG")
    upload = "/api/view?filename=wordmark.png"
    monkeypatch.setattr(bot_turns, "loose_src_map", lambda *_, **kw: {"loose:0": upload})

    async def render(action, args, *_, **kwargs):
        assert action == "view_canvas" and args == expected
        return {"png": base64.b64encode(png.getvalue()).decode(), **echo}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    first = {"thumbnail_width": 96, "thumbnail_only": True, "thumbnail_background": "#10204A"}
    skill = {"skill_image": {"id": "kit", "path": "wordmark.png"}}
    loose = {"ids": ["loose:0"]}
    expected, echo = skill, skill
    result = await view({**first, **skill})
    assert result["thumbnail"] == {"width": 96, "height": 64, "background": "#10204a"}
    with Image.open(io.BytesIO(base64.b64decode(result["_images"][0]["data"]))) as image:
        assert [image.getpixel((x, 0)) for x in range(3)] == [
            (16, 32, 74, 255), (136, 144, 165, 255), (255, 255, 255, 255)]
    expected, echo = {**loose, "_attached_image": upload}, {}
    with pytest.raises(ValueError, match="Unconfirmed"):
        await view({**first, **loose})
    echo = {"id": "loose:0"}
    result = await view({**first, **loose, "thumbnail_grayscale": True})
    with Image.open(io.BytesIO(base64.b64decode(result["_images"][0]["data"]))) as image:
        assert image.getpixel((0, 0)) == (34, 255)  # sRGB luminance of #10204a

    # Transparent ink must land on the same surface for both sampling methods.
    compare = {**loose, "thumbnail_width": 64, "thumbnail_sampling": "compare"}
    with pytest.raises(ValueError, match="opaque"):
        await view(compare.copy())
    pair = await view({**compare, "thumbnail_background": "#10204A"})
    assert pair["thumbnail"]["background"] == "#10204a"
    for index, mode in enumerate(({}, {"thumbnail_sampling": "bilinear"})):
        single = await view({**first, **loose, "thumbnail_width": 64, **mode})
        assert pair["_images"][index] == single["_images"][0]

    def appearance(color):
        return canvas.thumbnail_request({**first, **loose, "thumbnail_background": color})

    assert appearance("#10204a") == appearance("#10204A") != appearance("#ffffff")
    assert not _view_canvas_key("view_canvas", {**first, **loose})
    for extra in ({}, {"ids": ["shape:proof"]}, {**loose, "thumbnail_only": False},
                  {**loose, "thumbnail_background": "#abc"}, {**loose, "thumbnail_background": None}):
        with pytest.raises(ValueError, match="thumbnail_background"):
            await view({**first, **extra})


async def test_sampling_pair_requires_the_requested_surface(monkeypatch):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    info = {"sampling": "compare"}

    async def reply(*_, **kwargs):
        content = [{"type": "text", "text": json.dumps({"thumbnail": info})},
                   {"type": "image", "data": "normal"}, {"type": "image", "data": "stress"}]
        return {"result": {"content": content}}

    monkeypatch.setattr(provider, "_request_auxiliary_json", reply)
    args = {"ids": ["loose:0"], "thumbnail_px": 144, "thumbnail_sampling": "compare",
            "thumbnail_background": "#10204A"}
    for surface in (None, "#ffffff", "#10204a"):
        if surface:
            info["background"] = surface
        text, images = await provider._mcp_call_tool(None, "unused", "view_canvas", args)
        assert len(images) == (2 if surface == "#10204a" else 0)
        assert text.startswith("[tool error]") == (not images)


async def test_older_thumbnail_relay_cannot_attach_overview_to_first_read(monkeypatch):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")

    async def legacy(*_, **kwargs):
        content = [{"type": "text", "text": '{"thumbnail":{"width":144}}'},
                   {"type": "image", "data": "overview"}]
        if "thumbnail_sampling" in kwargs["json_body"]["params"]["arguments"]:
            content.append({"type": "image", "data": "small"})
        return {"result": {"content": content}}

    monkeypatch.setattr(provider, "_request_auxiliary_json", legacy)
    for mode in ({"thumbnail_only": True}, {"thumbnail_sampling": "compare"}):
        text, images = await provider._mcp_call_tool(None, "unused", "view_canvas", {"thumbnail_px": 144, **mode})
        assert text.startswith("[tool error]") and not images


@pytest.mark.parametrize("metadata", [{}, {"background": "#f0e0c0"}, {"background": "#10204a"}])
async def test_thumbnail_relay_requires_matching_background_receipt(monkeypatch, metadata):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    receipt = {"thumbnail_only": True, "thumbnail": {"width": 96, "height": 64, **metadata}}

    async def relay(*_, **kwargs):
        return {"result": {"content": [{"type": "text", "text": json.dumps(receipt)},
                                       {"type": "image", "data": _first_read_png()}]}}

    monkeypatch.setattr(provider, "_request_auxiliary_json", relay)
    text, images = await provider._mcp_call_tool(None, "unused", "view_canvas", {
        "ids": ["loose:0"], "thumbnail_px": 96, "thumbnail_only": True, "thumbnail_background": "#10204A",
    })
    if metadata.get("background") == "#10204a":
        assert json.loads(text) == receipt and images == ["data:image/png;base64," + _first_read_png()]
    else:
        assert text.startswith("[tool error]") and not images


async def test_upload_crop_sheet_resolves_only_the_chat_tile(monkeypatch):
    import base64
    import io
    from PIL import Image
    from ComfyArt.api import bot_turns

    source = "/api/view?filename=mark.png"
    ids = ["loose:2", "shape:f"]
    args = dict(contact_sheet=True, ids=ids, tile_crops=[dict(x=x, y=0, width=3, height=2) for x in (0, 7)])
    png = io.BytesIO()
    Image.new("RGB", (3, 2), "green").save(png, "PNG")
    calls = []

    async def render(action, options, *_, **kwargs):
        target, = options["ids"]
        calls.append(target)
        assert options.get("_attached_image") == (source if target == ids[0] else None)
        return dict(id=target, crop=options["crop"], source_width=10, source_height=2,
                    width=3, height=2, png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    monkeypatch.setattr(bot_turns, "loose_src_map", lambda *a, **kw: {ids[0]: source})
    view = canvas._relay("view_canvas")
    assert not _view_canvas_key("view_canvas", args)
    tiles = (await view(args))["tiles"]
    assert calls == ids and tiles[1]["pixels_match_first"] and source not in json.dumps(tiles)
    with pytest.raises(ValueError):
        await view({**args, "ids": ids[::-1]})
    assert calls == ids


async def test_skill_source_and_placed_crop_contact_sheet(monkeypatch):
    import base64
    import io
    from PIL import Image

    source = {"id": "kit", "path": "brand.png"}
    crops = [dict(x=x, y=y, width=4, height=3) for x, y in ((2, 5), (9, 12))]
    args = dict(contact_sheet=True, skill_image=source, ids=["shape:f"], tile_crops=crops)
    calls = []
    fault = None

    async def render(action, options, *_, **kwargs):
        is_source = "skill_image" in options
        assert action == "view_canvas"
        assert options.get("ids") == (None if is_source else ["shape:f"])
        assert options.get("skill_image") == (source if is_source else None)
        assert options["crop"] == crops[0 if is_source else 1] and options["max_px"] >= 4
        calls.append(is_source)
        image = Image.new("RGBA", (2, 2) if fault == "scaled" and not is_source else (4, 3), "red")
        if not is_source and differs:
            image.putpixel((0, 0), (255, 0, 0, 254))
            image.putpixel((2, 1), (254, 0, 0, 255))
        png = io.BytesIO()
        image.save(png, "PNG")
        reply = dict(crop=options["crop"], width=4, height=3,
                     source_width=20 if is_source else 40, source_height=30,
                     png=base64.b64encode(png.getvalue()).decode())
        if not is_source:
            return dict(reply, id="shape:f")
        if fault == "page":
            return reply
        return dict(reply, skill_image={**source, "path": "other.png"} if fault == "source" else source)

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    for differs in (True, False):
        result = await view(args)
        first, final = result["tiles"]
        assert first["skill_image"] == source and "id" not in first
        assert final["id"] == "shape:f" and final["pixels_match_first"] is (not differs)
        if differs:
            assert final["pixel_diff_count"] == 2
            assert final["pixel_diff_bounds"] == dict(x=9, y=12, width=3, height=2)
        else:
            assert "pixel_diff_bounds" not in final and "pixel_diff_count" not in final
        assert [(t["source_width"], t["source_height"], t["crop"]) for t in (first, final)] == [
            (20, 30, crops[0]), (40, 30, crops[1])]
        assert result["_images"][0]["mime"] == "image/png"
    assert calls == [True, False] * 2
    for fault in ("page", "source", "scaled"):
        with pytest.raises(ValueError):
            await view(args)
    calls.clear()
    with pytest.raises(ValueError):
        await view({**args, "skill_image": {"id": "kit"}})
    assert not calls


async def test_contact_sheet_keeps_order_and_refuses_incomplete_previews(monkeypatch):
    import base64
    import io
    from PIL import Image

    ids = ["shape:b", "shape:a"]
    args = {"contact_sheet": True, "ids": ids, "max_px": 201}
    key = _view_canvas_key("view_canvas", args)
    assert key != _view_canvas_key("view_canvas", {"ids": ids})
    assert key != _view_canvas_key("view_canvas", {**args, "ids": ids[::-1]})
    assert key != _view_canvas_key("view_canvas", {**args, "max_px": 2048})
    crops = [
        {"x": 10, "y": 20, "width": 96, "height": 48},
        {"x": 30, "y": 40, "width": 96, "height": 48},
    ]
    cropped_args = {**args, "tile_crops": crops}
    cropped_key = _view_canvas_key("view_canvas", cropped_args)
    assert cropped_key and cropped_key != key
    assert cropped_key != _view_canvas_key("view_canvas", {**cropped_args, "tile_crops": crops[::-1]})

    preview_limit = 96
    requested_crops = []
    preview_metadata = {}
    sources = [
        {"id": ids[0], "source_width": 192, "source_height": 96},
        {"id": ids[1], "source_width": 384, "source_height": 192},
    ]

    async def render(action, options, *_, **kwargs):
        assert action == "view_canvas" and options["max_px"] == preview_limit
        shape, = options["ids"]
        if shape not in ids:
            return {}
        png = io.BytesIO()
        tile = Image.new("RGB", (96, 48), "red" if shape == ids[0] else "blue")
        tile.putpixel((95, 47), (7, 19, 31))
        # Different encoder metadata must not count as a pixel change.
        tile.save(png, "PNG", dpi=(72 + len(requested_crops), 72))
        reply = {"png": base64.b64encode(png.getvalue()).decode()}
        if "crop" in options:
            requested_crops.append((shape, options["crop"]))
            reply.update({**sources[ids.index(shape)], "crop": options["crop"], **preview_metadata})
        else:
            reply.update(sources[ids.index(shape)])
        return reply

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    result = await view(args)
    block, = result["_images"]
    with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as image:
        assert image.size == (200, 100)
        assert [tile["id"] for tile in result["tiles"]] == ids
        assert [image.getpixel((t["x"], t["y"])) for t in result["tiles"]] == [(255, 0, 0), (0, 0, 255)]
    assert [(tile["width"], tile["height"]) for tile in result["tiles"]] == [(96, 48)] * 2
    assert [t["mean_luminance"] for t in result["tiles"]] == [0.2126, 0.0722]
    assert [(tile["source_width"], tile["source_height"]) for tile in result["tiles"]] == [
        (192, 96), (384, 192),
    ]
    # Whole designs can be reviewed at a common viewing width without guessing crops.
    whole = {**args, "tile_width": 64}
    assert _view_canvas_key("view_canvas", whole) != key
    preview_limit = 197
    small = await view(whole)
    preview_limit = 96
    assert (small["width"], small["height"]) == (136, 36)
    assert [(t["id"], t["width"], t["height"]) for t in small["tiles"]] == [(sid, 64, 32) for sid in ids]
    assert all("crop" not in t and "pixels_match_first" not in t for t in small["tiles"])
    assert not requested_crops
    original = sources[1]
    for metadata in ({}, {"source_width": 384, "source_height": 192}, {"id": ids[1]}, {"id": ids[1], "source_width": 384},
                     {**original, "source_width": True}, {**original, "source_height": 0},
                     {**original, "source_width": 2**53}):
        sources[1] = metadata
        first, second = (await view(args))["tiles"]
        assert (first["source_width"], first["source_height"]) == (192, 96)
        assert (second["width"], second["height"]) == (96, 48)
        assert {"source_width", "source_height"}.isdisjoint(second)
    for metadata in (sources[0], {**original, "crop": crops[1]}):
        sources[1] = metadata
        with pytest.raises(ValueError, match="Unexpected preview"):
            await view(args)
    sources[1] = original
    with pytest.raises(ValueError, match="No preview"):
        await view({**args, "ids": ids + ["shape:missing"]})
    with pytest.raises(ValueError, match="skill_image alone"):
        await view({**args, "skill_image": {}})
    for invalid in ({"crop": {}}, {"ids": ids * 2}, {"ids": ["loose:0", ids[0]]}):
        with pytest.raises(ValueError, match="distinct"):
            await view({**args, **invalid})
    cropped = await view(cropped_args)
    assert requested_crops == list(zip(ids, crops))
    assert [(tile["id"], tile["crop"]) for tile in cropped["tiles"]] == list(zip(ids, crops))
    with Image.open(io.BytesIO(base64.b64decode(cropped["_images"][0]["data"]))) as image:
        assert image.size == (cropped["width"], cropped["height"]) == (200, 52)
        assert [(t["x"], t["y"]) for t in cropped["tiles"]] == [(2, 2), (102, 2)]
        assert image.getpixel((197, 49)) == (7, 19, 31)
    first, second = cropped["tiles"]
    assert "pixels_match_first" not in first and second["pixels_match_first"] is False
    assert [t["source_width"] for t in (first, second)] == [192, 384]
    assert [t["crop_area_percent"] for t in (first, second)] == [25, 6.25]
    assert first["crop_margins_px"] == dict(left=10, top=20, right=86, bottom=28)
    assert second["crop_margins_px"] == dict(left=30, top=40, right=258, bottom=104)
    for missing in (None, 125):
        preview_metadata["source_width"] = missing
        tile = (await view(cropped_args))["tiles"][1]
        assert "pixels_match_first" not in tile
        assert tile["crop"] == crops[1]
        assert {"source_width", "source_height", "crop_area_percent", "crop_margins_px"}.isdisjoint(tile)
    preview_metadata.clear()
    for invalid in (
        {"tile_crops": crops[:1]},
        {"tile_crops": [{**crops[0], "x": -1}, crops[1]]},
        {"contact_sheet": False},
    ):
        with pytest.raises(ValueError):
            await view({**cropped_args, **invalid})
    for field, value in (("id", ids[1]), ("crop", crops[1])):
        preview_metadata[field] = value
        with pytest.raises(ValueError):
            await view(cropped_args)
        preview_metadata.clear()

    same = {**cropped_args, "ids": [ids[0], ids[0]]}
    requested_crops.clear()
    pair = await view(same)
    assert requested_crops == [(ids[0], rect) for rect in crops]
    assert pair["tiles"][1]["pixels_match_first"] is True
    assert [tile["crop"] for tile in pair["tiles"]] == crops
    assert [t["crop_margins_px"]["bottom"] for t in pair["tiles"]] == [28, 8]
    with pytest.raises(ValueError, match="distinct"):
        await view({**same, "tile_crops": [crops[0], dict(reversed(list(crops[0].items())))]})
    assert len(requested_crops) == 2

    sized = {**args, "max_px": 143, "tile_width": 64, "tile_crops": [crops[0], {**crops[1], "height": 208}]}
    sized_key = _view_canvas_key("view_canvas", sized)
    assert sized_key and sized_key != _view_canvas_key("view_canvas", {**sized, "tile_width": 48})
    requests = []
    sizes = [(64, 32), (64, 139)]

    async def render_sized(action, options, *_, **kwargs):
        requests.append(options["max_px"])
        shape, = options["ids"]
        png = io.BytesIO()
        Image.new("RGB", sizes[ids.index(shape)]).save(png, "PNG")
        return dict(id=shape, crop=options["crop"], source_width=192, source_height=384,
                    png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render_sized)
    result = await view(sized)
    assert requests == [64, 139]
    assert "pixels_match_first" not in result["tiles"][1]
    assert [t["crop_area_percent"] for t in result["tiles"]] == [6.25, 27.0833]
    assert [(t["width"], t["height"]) for t in result["tiles"]] == sizes
    assert (result["width"], result["height"]) == (136, 143)
    assert [(t["x"], t["y"]) for t in result["tiles"]] == [(2, 55), (70, 2)]
    for invalid in ({**args, "tile_width": True}, {**sized, "max_px": 130}, {**sized, "max_px": 142},
                    {**sized, "tile_width": 97, "max_px": 1024}, {**sized, "contact_sheet": False}):
        with pytest.raises(ValueError):
            await view(invalid)
    assert requests == [64, 139]
    for bad_size in ((63, 139), (64, 138)):
        sizes[1] = bad_size
        with pytest.raises(ValueError):
            await view(sized)


@pytest.mark.parametrize(("crop_height", "max_px", "sheet_size"), [
    (780, 1024, (912, 784)),
    (168, 912, (912, 172)),  # Three adjacent views, including gutters.
    (168, 911, (608, 344)),
    (100, 320, (304, 312)),
])
async def test_contact_sheet_fits_same_image_crops_without_resizing(monkeypatch, crop_height, max_px, sheet_size):
    import base64
    import io
    from PIL import Image

    crops = [dict(x=x, y=0, width=300, height=crop_height) for x in (600, 0, 300)]
    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]

    async def render(action, options, *_, **kwargs):
        crop = options["crop"]
        png = io.BytesIO()
        Image.new("RGB", (crop["width"], crop["height"]), colors[crops.index(crop)]).save(png, "PNG")
        return dict(id="shape:a", crop=crop, source_width=900, source_height=crop_height,
                    png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    result = await canvas._relay("view_canvas")({
        "contact_sheet": True, "ids": ["shape:a"] * 3, "tile_crops": crops,
        "tile_width": 300, "max_px": max_px,
    })

    assert [tile["crop"] for tile in result["tiles"]] == crops
    assert [(tile["width"], tile["height"]) for tile in result["tiles"]] == [(300, crop_height)] * 3
    block, = result["_images"]
    with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as image:
        assert image.size == sheet_size
        positions = [(tile["x"], tile["y"]) for tile in result["tiles"]]
        assert positions == sorted(positions, key=lambda point: (point[1], point[0]))
        assert [image.getpixel(point) for point in positions] == colors


@pytest.mark.parametrize("cropped", [False, True])
async def test_sheet_mixed_heights_keep_requested_width_and_order(monkeypatch, cropped):
    import base64
    import io
    from PIL import Image

    ids = ["shape:a", "shape:b", "shape:c", "shape:d"]
    heights = [12, 104, 104, 12]
    calls = []

    async def render(action, options, *_, **kwargs):
        shape = options["ids"][0]
        calls.append(shape)
        i = ids.index(shape)
        png = io.BytesIO()
        Image.new("RGB", (60, heights[i]), (i * 50, 0, 0)).save(png, "PNG")
        return dict(id=shape, crop=options.get("crop"), source_width=60, source_height=heights[i],
                    png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    args = dict(contact_sheet=True, ids=ids, tile_width=60, max_px=140)
    if cropped:
        args["tile_crops"] = [dict(x=0, y=0, width=60, height=h) for h in heights]
    sheet = await view(args)
    positions = [(34, 2), (2, 18), (66, 18), (34, 126)]
    assert [(t["id"], t["width"], t["height"]) for t in sheet["tiles"]] == list(zip(ids, [60] * 4, heights))
    assert [(t["x"], t["y"]) for t in sheet["tiles"]] == positions
    with Image.open(io.BytesIO(base64.b64decode(sheet["_images"][0]["data"]))) as image:
        assert image.size == (128, 140)
        assert [image.getpixel(pos) for pos in positions] == [(i * 50, 0, 0) for i in range(4)]

    calls.clear()
    with pytest.raises(ValueError, match="cannot fit"):
        await view({**args, "max_px": 139})
    if cropped:
        assert not calls


@pytest.mark.parametrize("cropped", [False, True])
async def test_sheet_tile_width_survives_planner_resize(monkeypatch, cropped):
    import base64
    import io
    from PIL import Image

    png = io.BytesIO()
    Image.new("RGB", (800, 350), "navy").save(png, "PNG")

    async def render(action, options, *_, **kwargs):
        return dict(id=options["ids"][0], crop=options.get("crop"), source_width=800, source_height=350,
                    png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    args = dict(contact_sheet=True, ids=["shape:a", "shape:b"], tile_width=800, max_px=2048)
    if cropped:
        args["tile_crops"] = [dict(x=0, y=0, width=800, height=350)] * 2
    sheet = await view(args)
    assert [(t["id"], t["width"], t["y"]) for t in sheet["tiles"]] == [
        ("shape:a", 800, 2), ("shape:b", 800, 356)]
    url = "data:image/png;base64," + sheet["_images"][0]["data"]
    jpeg = local_llm.planner_image_url(url, canvas_preview=True)
    with Image.open(io.BytesIO(base64.b64decode(jpeg.split(",")[1]))) as preview:
        assert preview.size == (sheet["width"], sheet["height"]) == (804, 708)

    token = canvas.MCP_EXTERNAL.set(True)
    try:
        external = await view(args)
        assert (external["width"], external["height"]) == (1608, 354)
    finally:
        canvas.MCP_EXTERNAL.reset(token)


async def test_crop_pixels_compare_first_real_readback_across_edits(monkeypatch):
    import base64
    import io
    from PIL import Image

    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    turn = SimpleNamespace(chat_id="c", user_text="test", mcp_endpoint="unused")
    crop = dict(x=3, y=4, width=2, height=2)
    args = dict(ids=["shape:a"], crop=crop)
    baselines, viewed = {}, set()
    color, level, size = "red", 0, 2

    async def render(session, endpoint, name, options):
        if name != "view_canvas":
            return "{}", []
        png = io.BytesIO()
        Image.new("RGB", (size, size), color).save(png, "PNG", compress_level=level)
        meta = dict(id=options["ids"][0], crop=crop, width=size, height=size, source_width=20, source_height=10)
        return json.dumps(meta), ["data:image/png;base64," + base64.b64encode(png.getvalue()).decode()]

    monkeypatch.setattr(provider, "_mcp_call_tool", render)

    async def emit(event):
        pass

    async def call(name="view_canvas", **options):
        item = dict(name=name, args=options, id="tc", skill_key="", cached=False)
        out = await provider._emit_mcp(item, session=None, turn=turn, emit=emit, handle=TurnHandle(),
                                       done=[], lang="en", skill_cache={}, llm_model="test",
                                       viewed_canvas=viewed, crop_baselines=baselines)
        return out[0]["content"]

    first = json.loads(await call(**args))
    assert first["crop_pixels"] == "baseline"
    assert first["crop_area_percent"] == 2
    assert first["crop_margins_px"] == {"left": 3, "top": 4, "right": 15, "bottom": 4}
    assert await call(**args) == _VIEW_CANVAS_UNCHANGED_NOTE["en"]
    await call("update_shapes")
    color, size = "blue", 1
    scaled = json.loads(await call(**args, max_px=1))
    assert scaled["crop_area_percent"] == first["crop_area_percent"]
    assert scaled["crop_margins_px"] == first["crop_margins_px"]
    assert "crop_pixels" not in scaled and len(baselines) == 1
    mismatched = json.loads(await call(**args, max_px=2))
    assert not {"crop_pixels", "crop_area_percent", "crop_margins_px"}.intersection(mismatched)
    await call("update_shapes")
    size = 2
    assert json.loads(await call(**args))["crop_pixels"] == "changed"
    assert json.loads(await call(ids=["shape:b"], crop=crop))["crop_pixels"] == "baseline"
    await call("update_shapes")
    color, level = "red", 9
    assert json.loads(await call(**args))["crop_pixels"] == "unchanged"


def test_thumbnail_quadrants_include_odd_edges():
    import base64
    import io
    from PIL import Image

    def parts(corner):
        png = Image.new("RGB", (97, 65), "white")
        if corner:
            png.putpixel(corner, (0, 0, 0))
        out = io.BytesIO()
        png.save(out, "PNG")
        source = "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()
        url = local_llm.planner_image_url(source, canvas_preview=True)
        args = dict(ids=["shape:proof"], thumbnail_only=True, thumbnail_width=97)
        reply = dict(thumbnail_only=True, thumbnail=dict(width=97, height=65))
        return local_llm._thumbnail_readback(args, reply, url, source)[1]

    original = parts(None)
    for index, point in enumerate([(0, 0), (96, 0), (0, 64), (96, 64)]):
        assert [i for i, (a, b) in enumerate(zip(original, parts(point))) if a != b] == [index]


async def test_thumbnail_pixels_compare_latest_real_readback_across_edits(monkeypatch):
    import base64
    import io
    from PIL import Image

    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    turn = SimpleNamespace(chat_id="c", user_text="test", mcp_endpoint="unused")
    args = dict(ids=["shape:a"], thumbnail_only=True, thumbnail_width=96)
    baselines, viewed = {}, set()
    color, level, width, height = "red", 0, 95, 64
    dot = None

    async def render(session, endpoint, name, options):
        if name != "view_canvas":
            return "{}", []
        png = io.BytesIO()
        frame = Image.new("RGB", (96, height), color)
        if dot:
            frame.putpixel((71, 46), dot)
        frame.save(png, "PNG", compress_level=level)
        thumbnail = dict(width=width, height=height)
        if options.get("thumbnail_grayscale"):
            thumbnail["grayscale"] = True
        receipt = dict(thumbnail_only=options.get("thumbnail_only", False), thumbnail=thumbnail)
        return json.dumps(receipt), ["data:image/png;base64," + base64.b64encode(png.getvalue()).decode()]

    monkeypatch.setattr(provider, "_mcp_call_tool", render)

    async def emit(event):
        pass

    async def call(name="view_canvas", *, png_regions=None, previous_height=None, **options):
        item = dict(name=name, args=options, id="tc", skill_key="", cached=False)
        out = await provider._emit_mcp(item, session=None, turn=turn, emit=emit, handle=TurnHandle(),
                                       done=[], lang="en", skill_cache={}, llm_model="test",
                                       viewed_canvas=viewed, crop_baselines=baselines)
        latest = json.loads(out[0]["content"])
        assert latest.get("thumbnail_png_changed_regions") == png_regions
        expected = None if previous_height is None else {"width": 96, "height": previous_height}
        assert latest.get("thumbnail_previous_size") == expected
        if expected:
            assert "thumbnail_changed_regions" not in latest
        return latest.get("thumbnail_pixels"), out[1:]

    assert (await call(**args))[0] is None and not baselines
    await call("update_shapes")
    width = 96
    assert (await call(**{**args, "thumbnail_only": False}))[0] is None and not baselines
    assert (await call(**args))[0] == "baseline"
    await call("update_shapes")
    color = "blue"
    status, changed_image = await call(**args)
    assert status == "changed" and changed_image[0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;")
    assert (await call(**{**args, "ids": ["shape:b"]}))[0] == "baseline"
    assert (await call(**args, thumbnail_grayscale=True))[0] == "baseline"
    await call("update_shapes")
    level = 9
    assert await call(**args) == ("unchanged", changed_image)
    # The one-level blue edit disappears in the planner JPEG.
    await call("update_shapes")
    dot = (0, 0, 254)
    assert await call(**args, png_regions=["bottom_right"]) == ("unchanged", changed_image)
    await call("update_shapes")
    await call(**args)
    # Same request, changed aspect ratio, then restore the exact earlier artwork.
    for height, previous_height in ((128, 64), (64, 128)):
        await call("update_shapes")
        assert (await call(**args, previous_height=previous_height))[0] == "baseline"
    await call("update_shapes")
    assert (await call(**args))[0] == "unchanged"


@pytest.mark.parametrize("flag,count", [("ON", 1), ("ON", 8), ("OFF", 2), ("", 2)])
async def test_wait_suggests_only_placed_image_previews_for_review(monkeypatch, flag, count):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    ids = [f"shape:pic{i}" for i in range(count)]
    image = {"status": "done", "placed": True, "delivered_size": {"width": 800, "height": 600}}
    results = [
        {**image, "id": "shape:holder", "shapes": []},
        {"status": "done", "shapes": ["shape:clip"]},
        {**image, "placed": False, "shapes": ["shape:missing"]},
        {**image, "shapes": ids + ids, "prompt": "x" * 5000},
    ]

    async def wait(*args):
        return json.dumps({"status": "done", "results": results})

    async def emit(event):
        pass

    monkeypatch.setattr(provider, "_wait_stage_done", wait)
    prefix = f"[Review: {flag}]\n\n" if flag else ""
    turn = SimpleNamespace(chat_id="c", mcp_endpoint="", user_text=prefix + "Check [Review: ON]")
    item = dict(name="wait_generation", args={}, id="w", skill_key="", cached=False)
    [reply] = await provider._emit_mcp(
        item, session=None, turn=turn, emit=emit, handle=TurnHandle(), done=[], lang="en",
        skill_cache={}, llm_model="local",
    )
    receipt = json.loads(reply["content"])
    assert receipt["results"][-1]["shapes"] == ids + ids
    if flag == "ON":
        args = {"ids": ids[:6]}
        if count > 1:
            args["contact_sheet"] = True
        assert receipt["review_next"] == {"name": "view_canvas", "arguments": args}
        assert "thumbnail_only=true" in receipt["review_hint"]
    else:
        assert "thumbnail_only" not in receipt["review_hint"]
        assert "review_next" not in receipt


def test_review_step_yields_to_delivery_records_at_result_limit(monkeypatch):
    row = {"placed": True, "status": "done", "shapes": ["shape:art"],
           "delivered_size": {"width": 400, "height": 300}}
    row["prompt"] = "猫"
    raw = json.dumps({"status": "done", "results": [row]})
    normal = local_llm._append_wait_refs_hint(raw, "zh")
    monkeypatch.setattr(local_llm, "TOOL_RESULT_CAP", len(normal))
    text = local_llm._append_wait_refs_hint(raw, "zh", review=True)
    receipt = json.loads(local_llm.cap_tool_result(text, "wait_generation", {}, "zh"))
    assert receipt == json.loads(normal)
    assert "未返回成品像素" in receipt["review_hint"]

@pytest.mark.parametrize("step, refresh", [("ask_user", True), ("update_shapes", True), ("get_canvas", False)])
async def test_canvas_refresh_after_interaction_or_missing_reply(monkeypatch, step, refresh):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    views = 0

    async def relay(session, endpoint, name, args):
        nonlocal views
        if name == "ask_user":
            return '{"status":"answered"}', []
        if name == step:
            raise TimeoutError("reply lost")
        views += 1
        return '{"width":320}', ["data:image/png;base64,iVBORw0KGgo="]

    monkeypatch.setattr(provider, "_mcp_call_tool", relay)
    turn = SimpleNamespace(chat_id="proof", user_text="", mcp_endpoint="unused")
    seen = set()

    async def emit(_):
        pass

    for i, name in enumerate(("view_canvas", step, "view_canvas", "view_canvas")):
        args = {"ids": ["shape:poster"]} if name == "view_canvas" else {}
        item = {"name": name, "args": args, "id": str(i), "skill_key": "", "cached": False}
        result = await provider._emit_mcp(item, session=None, turn=turn, emit=emit, handle=TurnHandle(),
                                          done=[], lang="en", skill_cache={}, llm_model="", viewed_canvas=seen)
        assert len(result) == (2 if i == 0 or (i == 2 and refresh) else 1)
    assert views == 1 + int(refresh)


async def test_canvas_pair_is_read_again_when_only_the_thumbnail_survives(monkeypatch):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    turn = SimpleNamespace(chat_id="two-scales", user_text="", mcp_endpoint="unused")
    loop = {"last_key": "", "repeat": 0, "cache_hits": 0, "gens": {}, "keep_screenshots": 2}
    messages, calls = [], []

    async def relay(session, endpoint, name, args):
        calls.append(args["ids"][0])
        count = 2 if "thumbnail_px" in args else 1
        return "{}", ["data:image/png;base64,iVBORw0KGgo="] * count

    async def emit(_):
        pass

    monkeypatch.setattr(provider, "_mcp_call_tool", relay)
    pair = {"ids": ["shape:poster"], "thumbnail_px": 192}
    for i, args in enumerate((pair, {"ids": ["shape:logo"]}, pair, pair)):
        call = {"id": str(i), "function": {"name": "view_canvas", "arguments": json.dumps(args)}}
        await provider._dispatch_tools(
            [call], session=None, turn=turn, emit=emit, handle=TurnHandle(), messages=messages,
            done=[], lang="en", skill_cache={}, loop=loop, gate=local_llm._PlanGate(turn.chat_id),
            usage=None, llm_model="test",
        )
    assert calls == ["shape:poster", "shape:logo", "shape:poster"]
    assert messages[-1]["content"] == _VIEW_CANVAS_UNCHANGED_NOTE["en"]


async def test_bundled_reference_sheet_checks_each_source_before_selection(monkeypatch):
    import base64
    import io
    from PIL import Image

    refs = [{"id": kit, "path": "marks/sign.png"} for kit in ("cobalt", "coral")]
    args = {"contact_sheet": True, "skill_images": refs, "tile_width": 32}
    assert not _view_canvas_key("view_canvas", args)
    view = canvas._relay("view_canvas")
    calls = []
    fault = None

    async def render(action, options, *_, **kwargs):
        ref = options["skill_image"]
        calls.append(ref)
        assert action == "view_canvas" and set(options) == {"skill_image", "max_px"}
        w, h, color = (64, 32, "blue") if ref == refs[0] else (48, 72, "red")
        png = io.BytesIO()
        Image.new("RGB", (w, h + int(fault == "png" and ref == refs[1])), color).save(png, "PNG")
        return dict(skill_image=refs[0] if fault == "alias" else ref,
                    source_width=w, source_height=h, width=w, height=h,
                    png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    for bad in ({"ids": []}, {"skill_images": refs[:1]}, {"skill_images": refs * 2},
                {"tile_crops": []}, {"skill_images": [refs[0], {}]}, {"contact_sheet": False}):
        with pytest.raises(ValueError, match="skill_images"):
            await view({**args, **bad})
    assert not calls
    result = await view(args)
    assert calls == refs == [t["skill_image"] for t in result["tiles"]]
    assert [t["height"] for t in result["tiles"]] == [16, 48]
    with Image.open(io.BytesIO(base64.b64decode(result["_images"][0]["data"]))) as sheet:
        assert [sheet.getpixel((t["x"], t["y"])) for t in result["tiles"]] == [(0, 0, 255), (255, 0, 0)]
    from ComfyArt.bot.agent_loop import _matches_bundle_preview

    proof = {**args, "tile_background": "#AbCdEf"}
    tinted = await view(proof)
    assert _matches_bundle_preview(proof, tinted, "coral")
    assert not _matches_bundle_preview(args, tinted, "coral")
    assert not _matches_bundle_preview(proof, result, "coral")
    for fault in ("alias", "png"):
        with pytest.raises(ValueError, match="skill image|tile size"):
            await view(args)


async def test_preview_palette_measures_only_exact_opaque_pixels(monkeypatch):
    import base64
    import io
    from PIL import Image

    preview = Image.new("RGBA", (5, 1))
    preview.putdata([(10, 20, 30, a) for a in (255, 255, 254, 0)] + [(10, 20, 31, 255)])
    buf = io.BytesIO()
    preview.save(buf, "PNG")
    data = base64.b64encode(buf.getvalue()).decode()
    frame = {"ids": ["shape:poster"]}

    async def render(action, args, *_, **kwargs):
        assert action == "view_canvas" and args == frame
        return {"png": data, "palette": {"spoof": True}}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    query = dict(frame, check_palette=["#0A141E", "#800000"])
    response = await view(query)
    assert response["palette"] == {
        "width": 5, "height": 1, "opaque_pixels": 3, "exact_pixels": {"#0a141e": 2, "#800000": 0},
        "largest_other": {"color": "#0a141f", "pixels": 1},
    }
    assert response["_images"][0]["data"] == data
    assert "palette" not in await view(frame)
    assert _view_canvas_key("view_canvas", frame) != _view_canvas_key("view_canvas", query)
    for invalid in ([], ["#fff"], ["#ABCDEF", "#abcdef"], list(range(9))):
        with pytest.raises(ValueError, match="check_palette"):
            await view(dict(frame, check_palette=invalid))
    for bad in ({"contact_sheet": True}, {"thumbnail_width": 160, "thumbnail_only": True}):
        with pytest.raises(ValueError, match="check_palette"):
            await view({**query, **bad})


def test_palette_cache_separates_swatches_without_logging_them():
    args = {"ids": ["shape:key"], "check_palette": ["#abcdef"]}
    key = _view_canvas_key("view_canvas", args)
    assert key and "#abcdef" not in key
    assert key != _view_canvas_key("view_canvas", dict(args, check_palette=["#123456"]))
    assert key != _view_canvas_key("view_canvas", dict(args, max_px=720))
    assert not _view_canvas_key("view_canvas", dict(args, ids=["loose:1"]))


async def test_sheet_background_changes_preview_not_source_comparison(monkeypatch):
    import base64
    import io
    from PIL import Image

    ids = ["shape:a", "shape:b"]
    box = dict(x=0, y=0, width=3, height=1)
    args = dict(ids=ids, contact_sheet=True, tile_crops=[box, box])
    dark = {**args, "tile_background": "#0000FF"}
    view = canvas._relay("view_canvas")
    calls = []

    async def render(action, options, *_, **kwargs):
        assert "tile_background" not in options
        sid = options["ids"][0]
        calls.append(sid)
        im = Image.new("RGBA", (3, 1), (0, 0, 255, 0 if sid == ids[0] else 255))
        im.putpixel((1, 0), (255, 0, 0, 128))
        im.putpixel((2, 0), (255, 255, 255, 255))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return dict(id=sid, crop=box, source_width=3, source_height=1,
                    png=base64.b64encode(buf.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    for bad in ({"tile_background": "blue"}, {"tile_background": None}, {"contact_sheet": False}):
        with pytest.raises(ValueError, match="tile_background"):
            await view({**dark, **bad})
        assert not _view_canvas_key("view_canvas", {**dark, **bad})
    assert not calls
    key = _view_canvas_key("view_canvas", dark)
    assert key and key != _view_canvas_key("view_canvas", args)
    assert key == _view_canvas_key("view_canvas", {**dark, "tile_background": "#0000ff"})
    assert key != _view_canvas_key("view_canvas", {**dark, "tile_background": "#ffffff"})
    result = await view(dark)
    assert result["tile_background"] == "#0000ff"
    # The two composited rows look identical despite different transparent source pixels.
    # Mean of blue, half red over blue and white in linear sRGB, excluding the gray gutters.
    assert [tile["mean_luminance"] for tile in result["tiles"]] == [0.3778, 0.3778]
    assert [tile.get("same_preview_as") for tile in result["tiles"]] == [None, 1]
    assert result["tiles"][1]["pixels_match_first"] is False
    with Image.open(io.BytesIO(base64.b64decode(result["_images"][0]["data"]))) as sheet:
        assert sheet.getpixel((0, 0)) == (229, 229, 229)
        for tile in result["tiles"]:
            row = [sheet.getpixel((tile["x"] + i, tile["y"])) for i in range(3)]
            assert row == [(0, 0, 255), (128, 0, 127), (255, 255, 255)]

    # On the default background the transparent tile stands apart from the three blue ones.
    series = await view({**args, "ids": [*ids, "shape:c", "shape:d"], "tile_crops": [box] * 4})
    assert [tile.get("same_preview_as") for tile in series["tiles"]] == [None, None, 2, 2]
