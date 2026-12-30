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


async def test_installed_region_requires_crop_receipt(monkeypatch):
    selector = {"id": "lookbook", "path": "layout.png"}
    rect = {"x": 0, "y": 12, "width": 18, "height": 24}
    args = {"skill_image": selector, "crop": {**rect, "y": 12.0, "contrast_against": "#ffffff"}}
    reply = {"skill_image": selector, "png": "QUJD"}

    async def render(action, options, *_, **kwargs):
        assert action == "view_canvas" and options["skill_image"] == selector
        return dict(reply)

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    for invalid in (None, {**rect, "y": 11}, {**rect, "x": False}):
        reply["crop"] = invalid
        with pytest.raises(ValueError, match="Unconfirmed installed image crop"):
            await view(args)
    reply["crop"] = rect
    with pytest.raises(ValueError, match="Unconfirmed installed image crop"):
        await view({"skill_image": selector})
    result = await view(args)
    assert result["crop"] == rect and result["_images"] == [{"data": "QUJD", "mime": "image/png"}]
    assert not _view_canvas_key("view_canvas", args)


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

    requested_crops = []
    preview_metadata = {}
    sources = [
        {"id": ids[0], "source_width": 192, "source_height": 96},
        {"id": ids[1], "source_width": 384, "source_height": 192},
    ]

    async def render(action, options, *_, **kwargs):
        assert action == "view_canvas" and options["max_px"] == 96
        shape, = options["ids"]
        if shape not in ids:
            return {}
        png = io.BytesIO()
        tile = Image.new("RGB", (96, 48), "red" if shape == ids[0] else "blue")
        tile.putpixel((95, 47), (7, 19, 31))
        tile.save(png, "PNG")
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
    assert [(tile["source_width"], tile["source_height"]) for tile in result["tiles"]] == [
        (192, 96), (384, 192),
    ]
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
    for invalid in ({"crop": {}}, {"skill_image": {}}, {"ids": ids * 2}, {"ids": ["loose:0", ids[0]]}):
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
    assert [t["source_width"] for t in (first, second)] == [192, 384]
    assert [t["crop_area_percent"] for t in (first, second)] == [25, 6.25]
    assert first["crop_margins_px"] == dict(left=10, top=20, right=86, bottom=28)
    assert second["crop_margins_px"] == dict(left=30, top=40, right=258, bottom=104)
    for missing in (None, 125):
        preview_metadata["source_width"] = missing
        tile = (await view(cropped_args))["tiles"][1]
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
    assert [t["crop_area_percent"] for t in result["tiles"]] == [6.25, 27.0833]
    assert [(t["width"], t["height"]) for t in result["tiles"]] == sizes
    assert (result["width"], result["height"]) == (136, 143)
    assert [(t["x"], t["y"]) for t in result["tiles"]] == [(2, 55), (70, 2)]
    for invalid in ({**args, "tile_width": 64}, {**sized, "max_px": 130}, {**sized, "max_px": 142},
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

    write_error = None

    async def render(session, endpoint, name, options):
        if name != "view_canvas":
            if isinstance(write_error, Exception):
                raise write_error
            return write_error or "{}", []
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

    # The edit lands, but the browser or the transport loses the acknowledgement.
    for write_error, color, expected in (
        ("[tool error] command timed out", "#0000ff", "changed"),
        (TimeoutError("no reply"), "#ff0000", "unchanged"),
    ):
        error = await call("update_shapes", updates=[{"id": "shape:a", "color": color}])
        assert error.startswith(("[tool error]", "[error]"))
        fresh = await call(**args)
        assert fresh != _VIEW_CANVAS_UNCHANGED_NOTE["en"]
        assert json.loads(fresh)["crop_pixels"] == expected
        assert await call(**args) == _VIEW_CANVAS_UNCHANGED_NOTE["en"]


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
    else:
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


async def _installed_previews(monkeypatch, store, skill, urls):
    from test_agent_budget_391 import reply

    # The middle call fails. Matching the nth image with the nth tool result is unsafe.
    first, last = urls
    selectors = [{"id": skill, "path": path} for path in (first, "missing.png", last)]
    batch = [("view_canvas", {"skill_image": sel}) for sel in selectors]

    def preview(name, args, n):
        sel = args["skill_image"]
        if sel["path"] not in urls:
            return "[tool error] not found", []
        return json.dumps({"skill_image": sel}), [urls[sel["path"]]]

    rig = Rig(monkeypatch, [calls(*batch), reply("Checked")], store=store, mcp=preview)
    await rig.send("核对两个参考图，不生成")
    assert rig.mcp == batch
    messages = rig.requests[1]
    tools = [m for m in messages if m["role"] == "tool"]
    assert [m["tool_call_id"] for m in tools] == ["t0", "t1", "t2"]
    images = [m for m in messages if local_llm._tool_image_parts(m)]
    assert len(images) == 2 and messages.index(tools[-1]) < messages.index(images[0])
    for i, message in zip((0, 2), images):
        label, image = message["content"]
        assert image["image_url"]["url"] == local_llm.planner_image_url(urls[selectors[i]["path"]])
        assert json.loads(label["text"].removeprefix("Images returned by view_canvas: ")) == {
            "tool_call_id": tools[i]["tool_call_id"], "skill_image": selectors[i],
        }
    return images


async def test_installed_preview_sources_survive_grouping(monkeypatch, store):
    images = await _installed_previews(monkeypatch, store, "example", {
        "style/样本.png": "https://example.invalid/1.png",
        "layout/样本.png": "https://example.invalid/2.png",
    })
    pruned = local_llm._prune_screenshots(images, keep=1)
    assert pruned[0]["content"][1]["text"] == "[older screenshot omitted]"
    assert pruned[1] == images[1] and images[0]["content"][1]["type"] == "image_url"


def test_installed_preview_ignores_unconfirmed_or_unbounded_sources():
    selector = {"id": "test", "path": "assets/cover.png"}
    for path in ("other.png", "x" * 513, "fake\nheading"):
        sent = {"skill_image": {**selector, "path": path}}
        receipt = {"skill_image": selector} if path == "other.png" else sent
        label = local_llm._tool_image_context("view_canvas", "t0", sent, json.dumps(receipt))[0]
        assert label == "Images returned by view_canvas:"


def test_installed_preview_label_binds_only_verified_pixels():
    selector = {"id": "style", "path": "look.png"}
    crop = {"x": 0, "y": 17, "width": 34, "height": 52}
    request = {"skill_image": selector, "crop": {**crop, "y": 17.0, "contrast_against": "#ffffff"}}
    prefix = "Images returned by view_canvas:"

    def label(rect):
        reply = {"skill_image": selector, "crop": rect}
        return local_llm._tool_image_context("view_canvas", "t4", request, json.dumps(reply))[0]

    assert json.loads(label(crop).removeprefix(prefix)) == {
        "tool_call_id": "t4", "skill_image": selector, "crop": crop,
    }
    for invalid in (None, {**crop, "x": False}, {**crop, "y": 16}, {**crop, "extra": "untrusted"}):
        assert label(invalid) == prefix
    request["crop"]["width"] = 0
    assert label({**crop, "width": 0}) == prefix


@pytest.mark.parametrize("target", ["loose:3", "shape:cover"])
async def test_preview_target_and_crop(monkeypatch, target):
    from ComfyArt.api import bot_turns

    rect = {"x": 0, "y": 3, "width": 12, "height": 8}
    args = {"ids": [target], "crop": {**rect, "x": 0.0, "contrast_against": "#ffffff"}}
    reply = {"png": "QUJD", "id": target, "crop": rect}

    async def render(*a, **kwargs):
        return dict(reply)

    monkeypatch.setattr(bot_turns, "loose_src_map", lambda *a, **kw: {target: "/api/view?filename=a.png&type=input"})
    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    for bad in ({"id": "shape:other"}, {"id": None}, {"crop": {**rect, "x": False}},
                {"crop": {**rect, "x": 8}}, {"crop": None}, {"skill_image": {"id": "other"}}):
        with monkeypatch.context() as patch:
            for k, v in bad.items():
                patch.setitem(reply, k, v)
            with pytest.raises(ValueError, match="Unconfirmed"):
                await view(dict(args))
    assert (await view(dict(args)))["_images"][0]["data"] == "QUJD"
    with pytest.raises(ValueError, match="Unconfirmed"):
        await view({"ids": [target]})
    del reply["crop"], reply["id"]
    if target.startswith("loose:"):
        with pytest.raises(ValueError, match="Unconfirmed"):
            await view({"ids": [target]})
    else:
        # Rotated and trimmed shapes may omit the source metadata on a whole view.
        for ids in ([target], [], [target, "shape:other"]):
            assert (await view({"ids": ids}))["_images"]


def test_preview_label_uses_only_confirmed_ids():
    prefix = "Images returned by view_canvas:"
    for sid in ("shape:art", "loose:2"):
        def label(data):
            return local_llm._tool_image_context("view_canvas", "tc", {"ids": [sid]}, json.dumps(data))[0]

        assert json.loads(label({"id": sid}).removeprefix(prefix)) == {"tool_call_id": "tc", "id": sid}
        for receipt in ({}, {"id": "loose:5"}, {"id": sid, "crop": {}}, {"id": sid, "skill_image": {}}):
            assert label(receipt) == prefix
    for sid in ("/api/view?filename=private.png", "loose:0\n", "shape:" + "x" * 512):
        assert local_llm._tool_image_context("view_canvas", "tc", {"ids": [sid]}, json.dumps({"id": sid}))[0] == prefix


async def test_installed_crop_paper_stays_with_each_planner_image(monkeypatch, store):
    import base64
    import io
    from PIL import Image
    from test_agent_budget_391 import reply

    stream = io.BytesIO()
    Image.new("RGBA", (20, 12), (255, 255, 255, 0)).save(stream, "PNG")
    url = "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()
    selector = {"id": "studio", "path": "assets/mark.png"}
    rect = {"x": 2, "y": 3, "width": 40, "height": 24}
    receipt = dict(skill_image=selector, crop=rect, source_width=60, source_height=30,
                   width=20, height=12, contrast_margins_px=None)
    papers = ["#10283D", "#faf7ee"]
    batch = [("view_canvas", dict(skill_image=selector, max_px=20,
                                  crop=dict(rect, contrast_against=paper))) for paper in papers]
    rig = Rig(monkeypatch, [calls(*batch), reply("Checked")], store=store,
              mcp=lambda *args: (json.dumps(receipt), [url]))
    await rig.send("Check both backgrounds")
    messages = [m for m in rig.requests[1] if local_llm._tool_image_parts(m)]
    assert len(messages) == len(papers)
    for message, paper in zip(messages, papers):
        label, image = message["content"]
        jpeg = base64.b64decode(image["image_url"]["url"].split(",")[1])
        rgb = Image.open(io.BytesIO(jpeg)).getpixel((2, 2))
        assert max(abs(a - b) for a, b in zip(rgb, bytes.fromhex(paper[1:]))) <= 2
        assert json.loads(label["text"].split(": ", 1)[1])["contrast_against"] == paper

    # A stale or ambiguous reply must never lend its image the requested paper.
    args = batch[0][1]
    default = local_llm.planner_image_url(url)
    for request, result, images in [
        (args, dict(receipt, width=10), [url]),
        (args, dict(receipt, skill_image=dict(selector, path="other.png")), [url]),
        (args, dict(receipt, crop=dict(rect, y=2)), [url]),
        (args, dict(receipt, id="shape:other"), [url]),
        (args, receipt, [url, url]),
        (dict(args, crop=rect), receipt, [url]),
        (dict(args, crop=dict(rect, contrast_against="red")), receipt, [url]),
    ]:
        message = local_llm._tool_image_message("view_canvas", "t0", request, json.dumps(result), images)
        assert "contrast_against" not in message["content"][0]["text"]
        assert all(item["image_url"]["url"] == default for item in message["content"][1:])

    long_ref = dict(selector, path="art/" * 106 + "mark.png")
    label, paper = local_llm._tool_image_context(
        "view_canvas", "t1", dict(args, skill_image=long_ref),
        json.dumps(dict(receipt, skill_image=long_ref)), [url],
    )
    assert paper == papers[0]
    assert json.loads(label.split(": ", 1)[1]) == {"tool_call_id": "t1", "contrast_against": paper}


async def test_contact_sheet_default_crop_geometry(monkeypatch):
    """No tile_width. Check the PNG, even if the receipt advertises expected dimensions."""
    import base64
    import io
    from PIL import Image

    crops = [dict(x=0, y=0, width=120, height=45), dict(x=32, y=3, width=8, height=17)]
    args = dict(ids=["shape:art"] * 2, contact_sheet=True, tile_crops=crops, max_px=128)
    sizes = [(60, 23), (8, 17)]  # 22.5 rounds up. Small details must not be enlarged.
    actual = sizes.copy()
    extra = {}

    async def render(action, options, *_, **kwargs):
        assert options["max_px"] == 60
        i = crops.index(options["crop"])
        png = io.BytesIO()
        Image.new("RGB", actual[i]).save(png, "PNG")
        return {**dict(id="shape:art", crop=options["crop"], width=sizes[i][0], height=sizes[i][1],
                       png=base64.b64encode(png.getvalue()).decode()), **extra}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    result = await view(args)
    assert [(t["width"], t["height"]) for t in result["tiles"]] == sizes
    assert (result["width"], result["height"]) == (128, 27)
    for bad in ([(60, 22), sizes[1]], [sizes[0], (17, 8)]):
        actual[:] = bad
        with pytest.raises(ValueError, match="Unexpected tile size"):
            await view(args)
    actual[:] = sizes
    for extra in ({"crop": {**crops[0], "x": False}}, {"skill_image": {"id": "other"}}):
        with pytest.raises(ValueError, match="Unconfirmed crop"):
            await view(args)


@pytest.mark.parametrize("installed", [False, True])
async def test_preview_contrast_uses_scaled_composited_pixels(monkeypatch, installed):
    import base64
    import io
    import json
    from PIL import Image

    target = {"skill_image": {"id": "studio", "path": "logo.png"}} if installed else {"ids": ["shape:a"]}
    rect = dict(x=3, y=7, width=8, height=2)
    args = dict(target, crop=dict(rect, contrast_against="#ffffff"), max_px=4.0)
    buf = io.BytesIO()
    image = Image.new("RGBA", (4, 1))
    image.putdata([(0, 0, 0, 0), (0, 0, 0, 128), (118, 118, 118, 255), (119, 119, 119, 255)])
    image.save(buf, "PNG")
    payload = base64.b64encode(buf.getvalue()).decode()
    receipt = dict(target if installed else {"id": "shape:a"}, crop=rect, source_width=20, source_height=10,
                   width=4, height=1, png=payload, contrast_margins_px=None, preview_contrast={"forged": True})

    async def render(*a, **kwargs):
        return dict(receipt)

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    result = await view(args)
    assert result["_images"][0]["data"] == payload
    assert result["contrast_margins_px"] is None
    # #767676 clears 4.5 on white, #777777 does not. Hidden black must not count.
    assert json.loads(json.dumps(result["preview_contrast"])) == {
        "paper": "#ffffff", "peak_ratio": 4.54, "pixels_ge_3": 3, "pixels_ge_4_5": 1,
    }
    assert "preview_contrast" not in await view(dict(args, crop=rect))
    for changed in ({"source_width": 10}, {"height": True}, {"png": "QUJD"}, {"width": 8}):
        with monkeypatch.context() as patch:
            for key, value in changed.items():
                patch.setitem(receipt, key, value)
            assert "preview_contrast" not in await view(args)

@pytest.mark.parametrize("installed", [False, True])
async def test_flat_ink_preview_uses_verified_crop_and_current_palette(monkeypatch, installed):
    import base64
    import io
    from PIL import Image
    from ComfyArt.api import mcp

    target = {"skill_image": {"id": "press", "path": "mark.png"}} if installed else {"ids": ["shape:logo"]}
    rect = dict(x=4, y=3, width=2, height=260)
    image = Image.new("RGBA", (1, 130), "#fff0dc")
    image.putpixel((0, 0), (0, 0, 0, 128))  # ink tint
    image.putpixel((0, 1), (0, 255, 0, 0))  # hidden color
    image.putpixel((0, 2), (254, 232, 210, 255))  # paper variation
    image.putpixel((0, 129), (255, 0, 0, 255))
    buf = io.BytesIO()
    image.save(buf, "PNG")
    png = base64.b64encode(buf.getvalue()).decode()
    receipt = dict(target if installed else {"id": "shape:logo"}, crop=rect, source_width=6, source_height=263,
                   width=1, height=130, png=png, preview_contrast={"ink_check": {"outside_pixels": 0}})

    async def render(*a, **kw):
        return dict(receipt)

    monkeypatch.setattr(canvas, "submit_command", render)
    crop = dict(rect, contrast_against="#fff0dc")

    async def read(**options):
        args = dict(target, crop={**crop, **options}, max_px=130)
        reply = await mcp._tools_call({"name": "view_canvas", "arguments": args})
        assert not reply["isError"]
        text, picture = reply["content"]
        assert picture["data"] == png
        return json.loads(text["text"]).get("preview_contrast", {})

    legacy = await read()
    assert "ink_check" not in legacy
    measured = await read(flat_inks=["#000000"])
    assert measured.pop("ink_check") == {
        "inks": ["#000000"], "outside_pixels": 1, "sample_pixels": 130,
        "worst_pixel": {"x": 0, "y": 129, "rgb": "#ff0000"},
    }
    assert measured == legacy
    both = await read(flat_inks=["#000000", "#ff0000"])
    assert both["ink_check"]["outside_pixels"] == 0 and "worst_pixel" not in both["ink_check"]
    if not installed:
        bounds = dict(inside=0, crossing=0, outside=0, unmeasured=0)
        receipt.update(text_bounds=bounds, region_fit={"forged": True})
        audit = dict(crop, flat_inks=["#000000"], check_text_bounds=True, keep_regions=[rect])
        request = dict(target, crop=audit, max_px=130)
        key = _view_canvas_key("view_canvas", request)
        result = await canvas.TOOLS["view_canvas"]["handler"](request)
        assert result["region_fit"]["nearest_crop"] == rect
        assert result["preview_contrast"]["ink_check"]["outside_pixels"] == 1
        assert result["_images"][0]["data"] == png
        assert key == _view_canvas_key("view_canvas", request)
        assert key != _view_canvas_key("view_canvas", dict(request, crop=dict(audit, keep_regions=[dict(rect, x=3)])))
        for change in ({"width": True}, {"text_bounds": {}}, {"text_bounds": None}):
            with monkeypatch.context() as patch:
                for name, value in change.items():
                    patch.setitem(receipt, name, value)
                with pytest.raises(ValueError):
                    await canvas.TOOLS["view_canvas"]["handler"](request)
    receipt["width"] = True
    assert not await read(flat_inks=["#000000"])


@pytest.mark.parametrize("inks", [[], "#000000", ["#000"], ["#000000"] * 5, [True]])
async def test_flat_ink_invalid_list_does_not_render(monkeypatch, inks):
    monkeypatch.setattr(canvas, "submit_command", lambda *_: pytest.fail("unexpected preview"))
    crop = dict(x=0, y=0, width=1, height=1, contrast_against="#ffffff", flat_inks=inks)
    with pytest.raises(ValueError, match="flat_inks"):
        await canvas._relay("view_canvas")({"ids": ["shape:logo"], "crop": crop})


def test_flat_ink_palette_change_needs_a_fresh_preview():
    def key(*inks):
        crop = dict(x=0, y=0, width=40, height=50, contrast_against="#ffffff", flat_inks=list(inks))
        return _view_canvas_key("view_canvas", {"ids": ["shape:logo"], "crop": crop})

    first = key("#000000")
    assert local_llm._already_viewed(first, {first})
    assert not local_llm._already_viewed(key("#000000", "#aa0000"), {first})


async def test_artboard_crop_keeps_subject_and_text_together(monkeypatch):
    import base64
    import io
    from PIL import Image

    def preview(width):
        stream = io.BytesIO()
        Image.new("RGB", (width, 30), "white").save(stream, format="PNG")
        return base64.b64encode(stream.getvalue()).decode("ascii")

    png = preview(40)
    bounds = {"inside": 1, "crossing": 0, "outside": 0, "unmeasured": 0,
              "text_fit_origin_px": {"minX": 4, "maxX": 10, "minY": 2, "maxY": 6}}
    crop = {"x": 4, "y": 2, "width": 40, "height": 30, "check_text_bounds": True}
    args = {"ids": ["shape:frame"], "crop": crop}
    handler = canvas.TOOLS["view_canvas"]["handler"]

    async def relay(action, payload, *rest, **kwargs):
        assert action == "view_canvas" and "keep_regions" not in payload["crop"]
        return {"id": "shape:frame", "source_width": 80, "source_height": 60,
                "crop": {k: crop[k] for k in ("x", "y", "width", "height")},
                "text_bounds": bounds.copy(), "width": 40, "height": 30, "png": png}

    monkeypatch.setattr(canvas, "submit_command", relay)
    plain = await handler(args)
    assert "region_fit" not in plain
    a = {"x": 45, "y": 30, "width": 5, "height": 6}
    b = {"x": 10, "y": 6, "width": 2, "height": 1}
    crop["keep_regions"] = [b]
    limits = bounds["text_fit_origin_px"]
    for invalid in ({"inside": 0, "crossing": 1}, {"inside": 0, "outside": 1},
                    {"text_fit_origin_px": None}, {"text_fit_origin_px": dict(limits, minY=3)}):
        with monkeypatch.context() as patch:
            for key, value in invalid.items():
                patch.setitem(bounds, key, value)
            with pytest.raises(ValueError, match="Inconsistent text fit"):
                await handler(args)
    with monkeypatch.context() as patch:
        patch.setitem(bounds, "inside", 0)
        patch.setitem(bounds, "crossing", 1)
        patch.setitem(bounds, "text_fit_origin_px", dict(limits, minX=5))
        assert (await handler(args))["region_fit"]["nearest_crop"]["x"] == 5
    for png in ("QUJD", preview(39)):
        for options in ({}, {"contrast_against": "#ffffff"}):
            with pytest.raises(ValueError, match="Invalid preview PNG"):
                await handler(dict(args, crop=dict(crop, **options)))
    png = preview(40)
    crop["keep_regions"] = [a, b]
    result = await handler(args)
    assert result["_images"] == plain["_images"]
    assert result["region_fit"] == {
        "clipped_indices": [0], "origin_px": {"minX": 10, "maxX": 10, "minY": 6, "maxY": 6},
        "nearest_crop": {"x": 10, "y": 6, "width": 40, "height": 30},
    }
    a["width"] += 1
    assert (await handler(args))["region_fit"] == {
        "clipped_indices": [0], "origin_px": None, "extra_px": {"width": 1, "height": 0},
    }
    bounds.update(inside=0, crossing=1)
    bounds["text_fit_origin_px"] = None
    assert (await handler(args))["region_fit"] == {"clipped_indices": [0], "origin_px": None}
    bounds.update(crossing=0, unmeasured=1)
    with pytest.raises(ValueError, match="Unexpected text fit"):
        await handler(args)
    del bounds["text_fit_origin_px"]
    assert "origin_px" not in (await handler(args))["region_fit"]
    bounds.update(unmeasured=0)
    crop["keep_regions"] = [b]
    assert (await handler(args))["region_fit"]["nearest_crop"]["x"] == 4
    for invalid in ([], [dict(b, x=True)], [dict(b, y=59, height=2)], [dict(b, extra=0)], [b] * 13):
        crop["keep_regions"] = invalid
        with pytest.raises(ValueError, match="keep_regions"):
            await handler(args)
