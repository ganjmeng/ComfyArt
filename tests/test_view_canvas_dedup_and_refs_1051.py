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


def test_panel_gutters_and_ambiguous_content():
    from PIL import Image
    from ComfyArt.api.canvas_preview import _panel_boxes

    # A thin cross between full-bleed images can fall between sampled lines.
    board = Image.new("RGBA", (768, 768), "white")
    boxes = [(l, t, r, b) for t, b in [(0, 202), (204, 768)]
             for l, r in [(0, 238), (240, 768)]]
    for box, color in zip(boxes, ("red", "green", "blue", "black")):
        board.paste(color, box)
    assert _panel_boxes(board) == boxes
    # Ignore an isolated hairline but keep a one-pixel crossing after downsampling.
    board = Image.new("RGBA", (120, 84), "navy")
    board.paste("white", (0, 40, 120, 41))
    assert _panel_boxes(board) == []
    board.paste("white", (58, 0, 59, 84))
    assert _panel_boxes(board) == [
        (0, 0, 58, 40), (59, 0, 120, 40), (0, 41, 58, 84), (59, 41, 120, 84)]
    board = Image.new("RGBA", (160, 100), "#202020")
    board.paste("#dc5030", (0, 0, 160, 48))
    board.paste("#3070dc", (0, 52, 160, 100))
    assert _panel_boxes(board) == [(0, 0, 160, 48), (0, 52, 160, 100)]

    # A pale middle image has visible texture, unlike a genuinely empty gap.
    board = Image.new("RGBA", (180, 100), "#cccccc")
    board.paste("navy", (5, 5, 55, 95))
    board.paste("red", (125, 5, 175, 95))
    outer = [(5, 5, 55, 95), (125, 5, 175, 95)]
    assert _panel_boxes(board) == outer
    board.paste("#bcbcbc", (66, 5, 114, 45))
    board.paste("#dcdcdc", (66, 45, 114, 95))
    assert _panel_boxes(board) == [outer[0], (66, 5, 114, 95), outer[1]]
    board.paste("white", (0, 0, 180, 100))
    board.paste("black", (15, 20, 32, 37))
    board.paste("blue", (70, 20, 87, 37))
    assert _panel_boxes(board) == []


def test_panel_boxes_with_downsampled_horizontal_dividers():
    from PIL import Image
    from ComfyArt.api.canvas_preview import _panel_boxes

    width, height = 120, 96
    source_size = (2 * width, 2 * height)
    cuts = (24, 55)
    colors = ("#304866", "#643a52", "#345747")
    board = Image.new("RGBA", source_size, colors[0])
    for y, color in zip(cuts, colors[1:]):
        board.paste(color, (0, 2 * y, 2 * width, 2 * height))

    def preview_with_lines(lines):
        source = board.copy()
        for y, right in lines:
            source.paste("white", (0, 2 * y, 2 * right, 2 * y + 1))
        return source.resize((width, height), Image.Resampling.BOX)

    # Each preview divider averages one white row with one content row.
    preview = preview_with_lines([(y, width) for y in cuts])
    expected = [
        (0, 0, width, cuts[0]),
        (0, cuts[0] + 1, width, cuts[1]),
        (0, cuts[1] + 1, width, height),
    ]
    assert _panel_boxes(preview) == expected
    assert _panel_boxes(preview.transpose(Image.Transpose.TRANSPOSE)) == [
        (t, l, b, r) for l, t, r, b in expected]
    assert _panel_boxes(preview_with_lines([(12, width)])) == []
    assert _panel_boxes(preview_with_lines([(12, width), (42, width)])) == []
    assert _panel_boxes(preview_with_lines([(y, width * 3 // 4) for y in cuts])) == []

    gradient = Image.linear_gradient("L").resize(source_size).convert("RGBA")
    assert _panel_boxes(gradient.resize((width, height), Image.Resampling.BOX)) == []


def test_flat_rules_on_pale_art_require_repeated_edges_and_distinct_neighbors():
    from PIL import Image
    from ComfyArt.api.canvas_preview import _panel_boxes

    board = Image.new("RGBA", (200, 150), "#fffbf7")
    board.paste("orange", (10, 8, 90, 37))
    board.paste("navy", (0, 46, 50, 95))
    board.paste("teal", (50, 78, 200, 95))
    board.paste("red", (92, 120, 167, 146))
    for top in (44, 95):
        board.paste("#dcdcdc", (0, top, 200, top + 2))
    # The first rule touches cream on both sides for three quarters of its length.
    boxes = [(0, 0, 200, 44), (0, 46, 200, 95), (0, 97, 200, 150)]
    assert _panel_boxes(board) == boxes
    assert _panel_boxes(board.transpose(Image.Transpose.TRANSPOSE)) == [
        (t, l, b, r) for l, t, r, b in boxes]
    # A blended edge next to the second rule belongs to that same gutter.
    board.paste("#ededed", (0, 97, 200, 98))
    assert _panel_boxes(board) == boxes[:2] + [(0, 98, 200, 150)]
    # Two rules crossing a continuous field with only localized changes.
    board.paste("#fffbf7", (18, 46, 200, 95))
    assert _panel_boxes(board) == []


async def test_panel_suggestions_from_confirmed_source_pixels(monkeypatch):
    import base64
    import io
    from PIL import Image

    # A nonzero source offset and a half-size preview with uneven panels and gutters.
    crop = dict(x=15, y=23, width=400, height=240)
    args = dict(ids=["shape:board"], crop=dict(crop, find_panels=True), max_px=200)
    assert _view_canvas_key("view_canvas", args) != _view_canvas_key("view_canvas", dict(args, crop=crop))
    result = dict(id="shape:board", source_width=512, source_height=300,
                  width=200, height=120, crop=crop)
    pixels = Image.new("RGB", (200, 120), "#f0e8dd")
    pixels.paste("navy", (4, 5, 194, 42))
    pixels.paste("red", (4, 55, 194, 113))

    async def render(action, options, *_, **kwargs):
        assert action == "view_canvas" and options["crop"] == crop
        png = io.BytesIO()
        pixels.save(png, "PNG")
        return {"png": base64.b64encode(png.getvalue()).decode(), **result}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    normal = await view(dict(args, crop=crop))
    found = await view(args)
    assert "panel_candidates" not in normal and found["_images"] == normal["_images"]
    assert found["panel_candidates"] == [
        dict(x=23, y=33, width=380, height=74), dict(x=23, y=133, width=380, height=116),
    ]
    assert args["crop"]["find_panels"] is True
    # A planner can request the entire source as a crop without knowing find_panels.
    with monkeypatch.context() as patch:
        patch.setitem(crop, "x", 0)
        patch.setitem(crop, "y", 0)
        patch.setitem(result, "source_width", 400)
        patch.setitem(result, "source_height", 240)
        full = await view(dict(args, crop=crop))
        assert full["panel_candidates"] == [
            dict(x=8, y=10, width=380, height=74), dict(x=8, y=110, width=380, height=116),
        ]
        assert "tile_crops" in full["panel_review"] and "tile_ratio" in full["panel_review"]
        assert "panel_candidates" not in await view(dict(args, crop=dict(crop, find_panels=False)))
        patch.setitem(result, "id", "shape:wrong")
        assert "panel_candidates" not in await view(dict(args, crop=crop))
        with pytest.raises(ValueError, match="Unconfirmed crop"):
            await view(dict(args, crop=dict(crop, find_panels=True)))
    pixels.paste("red", (4, 42, 194, 55))
    assert (await view(args))["panel_candidates"] == []
    pixels.paste("black", (0, 0, 200, 120))
    pixels.paste("white", (7, 6, 72, 116))
    pixels.paste("orange", (78, 6, 192, 116))
    assert (await view(args))["panel_candidates"] == [
        dict(x=29, y=35, width=130, height=220), dict(x=171, y=35, width=228, height=220),
    ]
    for change in (dict(ids=["loose:0"]), dict(ids=[]), dict(crop=dict(crop, find_panels="yes"))):
        with pytest.raises(ValueError, match="find_panels"):
            await view({**args, **change})
    for missing in (dict(crop=crop), dict(crop=args["crop"]), dict(crop=args["crop"], ids=["board"])):
        with pytest.raises(ValueError, match=r"ids=.*shape:.*get_canvas"):
            await view(missing)
    for change in (dict(id="shape:other"), dict(crop=None), dict(png="not PNG"), dict(width=199)):
        result.update(change)
        with pytest.raises(ValueError, match="crop"):
            await view(args)
        result.update(id="shape:board", crop=crop, width=200)
        result.pop("png", None)


async def test_contact_sheet_previews_target_ratio_before_scaling(monkeypatch):
    import base64
    import io
    from PIL import Image

    panels = [dict(x=7, y=2, width=42, height=23), dict(x=1, y=28, width=51, height=18)]
    expected = [dict(x=7, y=4, width=42, height=18), dict(x=5, y=28, width=42, height=18)]
    args = dict(contact_sheet=True, ids=["shape:a"] * 2, tile_crops=panels, tile_width=21)
    view = canvas._relay("view_canvas")
    requests = []

    async def render(action, options, *_, **kwargs):
        assert options["max_px"] == 21
        requests.append(options["crop"])
        png = io.BytesIO()
        Image.new("RGB", (21, 9)).save(png, "PNG")
        return dict(id="shape:a", crop=options["crop"], source_width=52, source_height=46,
                    png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    wide = dict(args, tile_ratio="21:9")
    centered = await view(wide)
    tiles = centered["tiles"]
    assert "trim_px" in centered["placement_review"] and "tile_crops" in centered["placement_review"]
    assert requests == expected == [t["crop"] for t in tiles]
    assert [t["trim_px"] for t in tiles] == [
        dict(left=0, top=2, right=0, bottom=3), dict(left=4, top=0, right=5, bottom=0),
    ]
    # Recheck a separate same-size artboard without the original board offset.
    assert [t["panel_crop"] for t in tiles] == [
        dict(x=0, y=2, width=42, height=18), dict(x=4, y=0, width=42, height=18),
    ]
    assert tiles[0]["crop_margins_px"]["top"] == 4
    assert panels[0]["height"] == 23
    keys = [_view_canvas_key("view_canvas", a) for a in (args, wide, dict(wide, tile_ratio="4:5"))]
    assert all(keys) and len(set(keys)) == 3
    for bad in (dict(contact_sheet=False), dict(tile_crops=None), dict(tile_width=43),
                dict(tile_ratio="16:0"), dict(tile_ratio=True), dict(tile_ratio="1:9999"),
                dict(tile_crops=[panels[0], expected[0]])):
        with pytest.raises(ValueError):
            await view({**wide, **bad})
    assert requests == expected
    # Exact fits and explicit reframing do not ask for another pass.
    assert "placement_review" not in await view(dict(wide, tile_crops=expected))
    shifted = [dict(expected[0], y=2), dict(expected[1], x=1)]
    explicit = await view(dict(args, tile_crops=shifted))
    assert "placement_review" not in explicit
    assert all("panel_crop" not in t for t in explicit["tiles"])
    assert requests[-2:] == shifted
    # The centered preview fits, but the declared panel spills beyond the source.
    with pytest.raises(ValueError):
        await view(dict(wide, tile_crops=[panels[0], dict(panels[1], x=2)]))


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
