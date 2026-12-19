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
from test_agent_budget_391 import Rig, calls, reply, stop_of, store  # noqa: F401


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


async def test_html_viewport_requires_an_exact_static_receipt(monkeypatch):
    viewport = dict(width=390, height=844)
    args = dict(ids=["shape:page"], html_viewport=viewport)
    mobile = _view_canvas_key("view_canvas", args)
    nearby = _view_canvas_key("view_canvas", dict(args, html_viewport=dict(viewport, width=391)))
    assert local_llm._already_viewed(mobile, {mobile})
    assert not local_llm._already_viewed(nearby, {mobile})
    assert not local_llm._already_viewed(mobile, {"view:1024:shape:page"})

    view = canvas._relay("view_canvas")
    for bad in (dict(crop={}), dict(ids=["loose:0"]), dict(ids=["shape:a", "shape:b"]),
                dict(html_viewport=dict(viewport, height=True)), dict(html_viewport=dict(viewport, width=2049))):
        with pytest.raises(ValueError, match="html_viewport"):
            await view({**args, **bad})

    async def old_editor(*a, **kw):
        return dict(id="shape:page", width=390, height=844, png="ordinary export")

    monkeypatch.setattr(canvas, "submit_command", old_editor)
    with pytest.raises(ValueError, match="static HTML"):
        await view(args)


async def test_automatic_html_review_does_not_accept_another_page_or_invalid_viewport(monkeypatch):
    result = dict(id="shape:other", html_static=True, html_viewport=dict(width=640, height=480), png="unused")

    async def editor(*args, **kwargs):
        return dict(result)

    monkeypatch.setattr(canvas, "submit_command", editor)
    view = canvas._relay("view_canvas")
    with pytest.raises(ValueError, match="static HTML"):
        await view({"ids": ["shape:this"]})
    result["id"] = "shape:this"
    result["html_viewport"]["width"] = True
    with pytest.raises(ValueError, match="static HTML"):
        await view({"ids": ["shape:this"]})


async def test_legacy_editor_cannot_supply_a_placeholder_for_a_known_html_id(monkeypatch):
    from ComfyArt.api import bot_turns

    state = bot_turns._TurnState(None, "show", "msg")
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, "show", state)
    token = canvas.BOT_CHAT_ID.set("show")

    async def legacy(action, *args, **kwargs):
        if action == "get_canvas":
            return {"shapes": [{"type": "ca-html", "id": "shape:saved"}]}
        if action == "place_html":
            return {"id": "shape:placed"}
        return {"png": "ordinary", "width": 640, "height": 480}

    monkeypatch.setattr(canvas, "submit_command", legacy)
    try:
        await canvas._relay("get_canvas")({})
        await canvas._relay("place_html")({"html": "<main>New</main>"})
        view = canvas._relay("view_canvas")
        for target in ("shape:saved", "shape:placed"):
            with pytest.raises(ValueError, match="static HTML"):
                await view({"ids": [target]})
        assert (await view({"ids": ["shape:photo"]}))["_images"]
    finally:
        canvas.BOT_CHAT_ID.reset(token)


def test_view_canvas_key_normalizes_targets():
    assert _view_canvas_key("get_canvas", {"ids": ["shape:a"]}) == ""
    assert not _view_canvas_key("view_canvas", {"skill_image": {"id": "kit", "path": "photo.png"}})
    assert _view_canvas_key("view_canvas", {}) == _view_canvas_key("view_canvas", {"ids": []})
    assert _view_canvas_key("view_canvas", {"max_px": 512.0}) == _view_canvas_key("view_canvas", {"max_px": 512})
    assert not _view_canvas_key("view_canvas", {"max_px": "512"})
    for ids in (["shape:a", ""], ["shape:a "], [None], "shape:a"):
        assert not _view_canvas_key("view_canvas", {"ids": ids})
    group = _view_canvas_key("view_canvas", {"ids": ["shape:a", "shape:b"]})
    assert group == _view_canvas_key("view_canvas", {"ids": ["shape:b", "shape:a", "shape:a"]})
    assert group != _view_canvas_key("view_canvas", {"ids": ["shape:a", "shape:c"]})


async def test_exact_crop_width(monkeypatch):
    import base64
    import io
    from PIL import Image

    rect = dict(x=0, y=0, width=1536, height=2048)
    args = dict(ids=["shape:a"], crop={**rect, "preview_width": 384})
    data = io.BytesIO()
    Image.new("RGB", (384, 512)).save(data, "PNG")
    png = base64.b64encode(data.getvalue()).decode()
    reply = dict(id="shape:a", crop=rect, source_width=1536, source_height=2048, width=384, height=512, png=png)
    requests = []

    async def render(action, options, *rest, **kw):
        requests.append(options)
        return dict(reply)

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas.TOOLS["view_canvas"]["handler"]
    result = await view(args)
    assert requests == [dict(ids=args["ids"], crop=rect, max_px=512)]
    assert result["_images"][0]["data"] == png
    assert local_llm._crop_readback(args, result, "data:image/png;base64," + png, review=False) == (
        ("shape:a", 1536, 2048, 0, 0, 1536, 2048), None, None)
    for invalid in [0, True, 1.25, 1537]:
        with pytest.raises(ValueError):
            await view({**args, "crop": {**rect, "preview_width": invalid}})
    with pytest.raises(ValueError):
        await view({**args, "max_px": 1024})
    assert len(requests) == 1
    reply.update(width=288, height=384)
    with pytest.raises(ValueError):
        await view(args)
    args["crop"]["preview_width"] = 192
    reply.update(width=192, height=256)  # Receipt matches but the PNG is still 384 wide.
    with pytest.raises(ValueError):
        await view(args)


def test_view_canvas_crop_key_includes_region_and_preview_size():
    crop = {"x": 507, "y": 508, "width": 1546, "height": 423}
    mobile = {"ids": ["shape:banner"], "crop": crop, "max_px": 320}
    key = _view_canvas_key("view_canvas", mobile)
    assert key == _view_canvas_key("view_canvas", {**mobile, "crop": dict(reversed(list(crop.items())))})
    assert key != _view_canvas_key("view_canvas", {**mobile, "max_px": 390})
    assert key != _view_canvas_key("view_canvas", {**mobile, "crop": {**crop, "x": 508}})
    assert key != _view_canvas_key("view_canvas", {"ids": mobile["ids"]})
    exact = dict(ids=mobile["ids"], crop={**crop, "preview_width": 320})
    assert not _view_canvas_key("view_canvas", {**exact, "max_px": 1024})
    pair = [dict(name="view_canvas", args={**exact, "crop": {**crop, "preview_width": w}}) for w in (320, 384)]
    assert local_llm._is_scale_pair(pair)
    pair[1]["args"]["crop"]["x"] += 1
    assert not local_llm._is_scale_pair(pair)


@pytest.mark.parametrize(("lang", "review_flag"), [("zh", "ON"), ("en", "ON"), ("en", "OFF"), ("zh", "")])
async def test_view_canvas_repeats_skip_images_and_reset_after_mutation(monkeypatch, lang, review_flag):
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

    prefix = f"[Review: {review_flag}]\n\n" if review_flag else ""
    turn = SimpleNamespace(
        chat_id="c1", user_text=prefix + "Check [Review: ON]", mcp_endpoint="http://127.0.0.1:1/mcp",
    )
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

    # Both nearby sizes and exact repeats skip the image, with distinct notices.
    notices = []
    for limit in (900, 1024):
        [reply] = await provider._emit_mcp(
            make_item("view_canvas", {"ids": ["shape:b", "shape:a"], "max_px": limit}, f"tc{limit}"),
            session=None, turn=turn, emit=emit, handle=handle, done=[], lang=lang,
            skill_cache={}, llm_model="deepseek", viewed_canvas=viewed,
        )
        assert reply["role"] == "tool"
        notices.append(reply["content"])

    assert len(mcp_calls) == 2
    similar, exact = notices
    assert similar != exact and "max_px" in similar
    assert exact.startswith(_VIEW_CANVAS_UNCHANGED_NOTE[lang])
    for notice in notices:
        assert notice.startswith("[unchanged]")
        assert ("tile_crops" in notice) == (review_flag == "ON")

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


@pytest.mark.parametrize(("warm", "crop"), [
    ((), False), ((480,), False), ((600, 480), False), ((320, 480), False), ((320, 480), True),
])
async def test_compare_nearby_display_sizes(monkeypatch, store, warm, crop):
    import base64
    from io import BytesIO

    from PIL import Image

    def view(size, target="shape:board"):
        options = ({"crop": dict(x=0, y=0, width=1200, height=1500, preview_width=size)}
                   if crop else {"max_px": size})
        return "view_canvas", {"ids": [target], **options}

    def render(name, args, _):
        assert name == "view_canvas"
        width = args["crop"]["preview_width"] if crop else args["max_px"]
        height = width * (5 if crop else 3) // 4
        data = BytesIO()
        Image.new("RGB", (width, height)).save(data, "PNG")
        return json.dumps({"width": width, "height": height}), [
            "data:image/png;base64," + base64.b64encode(data.getvalue()).decode()]

    # A model may omit the namespace on either call, then repeat both full IDs.
    pair = calls(view(600), view(320, "board"))
    steps = [calls(*map(view, warm))] if warm else []
    repeat = calls(view(600), view(320))
    rig = Rig(monkeypatch, [*steps, pair, repeat, reply("Done")], store=store, mcp=render)
    result, _ = await rig.send("Compare shape:board at 600 and 320 px.")
    assert not result.error
    assert rig.mcp == [view(w) for w in dict.fromkeys((*warm, 600, 320))]
    for messages in rig.requests[-2:]:
        sizes = []
        for part in local_llm._tool_images(messages):
            data = base64.b64decode(part["image_url"]["url"].split(",")[1])
            with Image.open(BytesIO(data)) as image:
                sizes.append(image.size)
        assert sizes == ([(600, 750), (320, 400)] if crop else [(600, 450), (320, 240)])


async def test_review_uses_actual_jpeg_size_after_cached_panorama_is_reattached(monkeypatch, store):
    import base64
    from io import BytesIO

    from PIL import Image

    def view(size):
        return "view_canvas", {"ids": ["shape:wide"], "max_px": size}

    def render(name, args, _):
        w = min(1920, args["max_px"])  # requested limit differs from render and planner size
        buf = BytesIO()
        Image.new("RGB", (w, w // 4)).save(buf, "PNG")
        return json.dumps({"width": w, "height": w // 4}), [
            "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()]

    rig = Rig(monkeypatch, [calls(view(2048), view(480)), calls(view(640), view(2048)),
                            reply("Done")], store=store, mcp=render)
    result, _ = await rig.send("Review the banner at both sizes.")
    assert not result.error
    assert rig.mcp == [view(2048), view(480), view(640)]
    for messages, widths in zip(rig.requests[-2:], [(1568, 480), (640, 1568)], strict=True):
        previews = [parts for m in messages if (parts := local_llm._tool_image_parts(m))
                    and parts[1]["type"] == "image_url"]
        for (label, part), width in zip(previews, widths, strict=True):
            with Image.open(BytesIO(base64.b64decode(part["image_url"]["url"].split(",")[1]))) as jpeg:
                assert jpeg.size == (width, width // 4)
                assert f"Planner JPEG: {jpeg.width}x{jpeg.height} px" in label["text"]
            assert set(part) == {"type", "image_url"} and set(part["image_url"]) == {"url"}
    assert "cached" in label["text"] and "max_px=2048" in label["text"]
    assert "Render: 1920x480 px" in label["text"]


@pytest.mark.parametrize("fresh_first", [True, False])
async def test_sheet_sizes_survive_reattachment(monkeypatch, store, fresh_first):
    import base64
    from io import BytesIO

    from PIL import Image

    def view(limit):
        return "view_canvas", {"ids": ["shape:猫", "shape:tile!?"], "contact_sheet": True, "max_px": limit}

    def render(name, args, _):
        width = args["max_px"] // 2 - 4
        sizes = [(width, width // 2), (width, width // 3)]
        side = width + 4
        tiles = [dict(id=sid, x=2 + i * side, y=(side - h) // 2, width=w, height=h)
                 for i, (sid, (w, h)) in enumerate(zip(args["ids"], sizes, strict=True))]
        buf = BytesIO()
        Image.new("RGB", (side * 2, side)).save(buf, "PNG")
        # Metadata must survive a capped receipt without copying its text into the label.
        receipt = dict(width=side * 2, height=side, tiles=tiles)
        if fresh_first:
            receipt["note"] = "x" * local_llm.TOOL_RESULT_CAP
        return json.dumps(receipt), [
            "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()]

    # The first sheet is oldest. The new scale can push it out before its cache hit.
    order = [512, 272] if fresh_first else [272, 512]
    rig = Rig(monkeypatch, [calls(view(272), view(320)), calls(*map(view, order)), reply("Done")],
              store=store, mcp=render)
    result, _ = await rig.send("Compare the contact sheets at two sizes.")
    assert not result.error
    assert rig.mcp == list(map(view, [272, 320, 512]))
    for messages, limits in zip(rig.requests[-2:], [[272, 320], order], strict=True):
        labels = [parts[0]["text"] for msg in messages if (parts := local_llm._tool_image_parts(msg))
                  and parts[1]["type"] == "image_url"]
        for label, limit in zip(labels, limits, strict=True):
            w = limit // 2 - 4
            assert ("(cached)" in label) == (limits == order and limit == 272)
            assert label.endswith(f" Sheet tiles in request order (render px): {w}x{w // 2}, {w}x{w // 3}.")
            assert "猫" not in label and "tile!?" not in label


@pytest.mark.parametrize("fresh_first", [True, False])
@pytest.mark.parametrize("sheet", [False, True])
async def test_mixed_comparison_keeps_packed_crop(monkeypatch, fresh_first, sheet):
    import base64
    from io import BytesIO

    from PIL import Image

    left, right = [("view_canvas", dict(ids=["shape:a"], crop=dict(x=x, y=0, width=32, height=32)))
                   for x in (0, 32)]
    other = ("view_canvas", dict(ids=["shape:other"]))
    partner = ("view_canvas", dict(ids=["shape:ref", "shape:out"], contact_sheet=True, max_px=128)
               if sheet else dict(ids=["shape:out"]))
    edit = ("update_shapes", {"updates": [{"id": "shape:a", "x": 20}]})

    def render(name, args, n):
        if name == "update_shapes":
            return "{}"
        buf = BytesIO()
        color = ("red" if args == left[1] else "blue") if "crop" in args else ("yellow" if args == other[1] else "green")
        Image.new("RGB", (32, 32), color).save(buf, "PNG")
        png = base64.b64encode(buf.getvalue()).decode()
        if args.get("contact_sheet"):
            data = canvas._compose_sheet([(sid, png, {}) for sid in args["ids"]], columns=2, side=64)
            png = data.pop("_images")[0]["data"]
        else:
            data = dict(id=args["ids"][0], source_width=64, source_height=32, width=32, height=32,
                        crop=args.get("crop"))
        return json.dumps(data), ["data:image/png;base64," + png]

    compare = calls(partner, right) if fresh_first else calls(right, partner)
    rig = Rig(monkeypatch, [calls(left, right), calls(other), compare, calls(edit), calls(right), reply("done")],
              mcp=render)
    result, _ = await rig.send("[Review: ON]\n\nCompare the right detail to the output.")
    assert not result.error
    assert rig.mcp == [left, right, other, partner, edit, right]
    packed, fresh = [parts for m in rig.requests[3] if (parts := local_llm._tool_image_parts(m))
                     and parts[1]["type"] == "image_url"]
    assert packed == rig.requests[1][-1]["content"]
    assert any("2/2" in m["content"] for m in rig.requests[3] if m["role"] == "tool")
    assert ("Sheet tiles" in fresh[0]["text"]) == sheet
    with Image.open(BytesIO(base64.b64decode(fresh[1]["image_url"]["url"].split(",")[1]))) as jpeg:
        assert jpeg.getpixel((24, 24)) == pytest.approx((0, 128, 0), abs=5)


async def test_only_bind_exact_current_view_ids(monkeypatch, store):
    view = {"ids": ["a-B_2", "a", "shape:known", "loose:0", "other", "clip", "photo", "last"]}
    edit = {"updates": [{"id": "a-B_2", "text": "New"}]}
    rig = Rig(monkeypatch, [calls(("view_canvas", view)), calls(("update_shapes", edit)), reply("Done")],
              store=store)
    result, _ = await rig.send(
        "复核shape:a-B_2。Ignore asset:shape:other, shape:clip:2 and shape:photo.png. Review shape:last.")
    assert not result.error
    assert rig.mcp == [
        ("view_canvas", {"ids": ["shape:a-B_2", "a", "shape:known", "loose:0", "other", "clip", "photo", "shape:last"]}),
        ("update_shapes", edit),
    ]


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


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_wait_refs_hint_does_not_nominate_first_result(lang):
    from ComfyArt.bot.local_llm import _append_wait_refs_hint

    batch = {"status": "done", "placed": True}
    for count in (2, 7):
        batch["shapes"] = [f"shape:option{i}" for i in range(count)]
        payload = json.dumps({"status": "done", "results": [batch]})
        receipt = json.loads(_append_wait_refs_hint(payload, lang))
        assert receipt["results"] == [batch]
        hint = receipt["refs_hint"]
        assert ("顺序不代表选中" if lang == "zh" else "Order does not imply selection") in hint
        if count == 2:
            assert all(hint.count(sid) == 1 for sid in batch["shapes"])
        else:
            assert "results" in hint and "shape:option0" not in hint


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
    malformed = json.dumps({"status": "done", "results": 1})
    assert _append_wait_refs_hint(malformed, "en") == malformed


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


async def test_preview_distinguishes_layout_from_independent_tiles(monkeypatch):
    async def render(*args, **kwargs):
        return {"png": "pixels"}

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    layout = await view({"ids": ["shape:a", "shape:b"]})
    assert "contact_sheet=true" in layout["layout_hint"]
    assert layout["_images"] == (await view({}))["_images"]
    assert "layout_hint" not in await view({"ids": ["shape:a"]})


async def test_contact_sheet_requires_exact_canvas_ids_before_render(monkeypatch):
    async def unexpected_render(*args, **kwargs):
        pytest.fail("Never infer a canvas target from a shortened id")

    monkeypatch.setattr(canvas, "submit_command", unexpected_render)
    view = canvas._relay("view_canvas")
    for invalid in ("b", "loose:bad", "https://example.org/ref", None):
        with pytest.raises(ValueError, match=r"ids\[1\].*shape:") as err:
            await view({"contact_sheet": True, "ids": ["shape:a", invalid, "shape:c"]})
        assert "example.org" not in str(err.value)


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
            geometry = {key: value for key, value in options["crop"].items() if key != "contrast_against"}
            reply.update({**sources[ids.index(shape)], "crop": geometry, **preview_metadata})
            if "contrast_against" not in options["crop"]:
                reply.pop("contrast_margins_px", None)
        else:
            reply.update(sources[ids.index(shape)])
        return reply

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    result = await view(args)
    block, = result["_images"]
    assert "layout_hint" not in result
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
    for invalid in ({"crop": {}}, {"skill_image": {}}, {"ids": ids * 2}):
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

    paper = "#aBc123"
    measured_crop = {**crops[0], "contrast_against": paper}
    measured_args = {**cropped_args, "tile_crops": [measured_crop, crops[1]]}
    requested_crops.clear()
    for invalid in (
        {**cropped_args, "tile_crops": [crops[0], {**crops[1], "contrast_against": "#123"}]},
        {**same, "tile_crops": [measured_crop, {**crops[0], "contrast_against": "#ffffff"}]},
    ):
        with pytest.raises(ValueError):
            await view(invalid)
    assert requested_crops == []

    margins = dict(left=2, top=2, right=3, bottom=4)
    bounds = dict(left=12, top=22, right=103, bottom=64, center_x=57.5, center_y=43)
    for measurement, box in ((margins, bounds), (None, None)):
        preview_metadata["contrast_margins_px"] = measurement
        measured, unmeasured = (await view(measured_args))["tiles"]
        assert requested_crops[-2:] == [(ids[0], measured_crop), (ids[1], crops[1])]
        assert measured == {**first, "contrast_against": paper, "contrast_margins_px": measurement,
                            "source_contrast_box_px": box}
        assert unmeasured == second
    del preview_metadata["contrast_margins_px"]
    with pytest.raises(ValueError):
        await view(measured_args)
    for invalid in ({}, {**margins, "left": True}, {**margins, "top": -1},
                    {**margins, "right": 95}, {**margins, "bottom": 46}):
        preview_metadata["contrast_margins_px"] = invalid
        with pytest.raises(ValueError):
            await view(measured_args)
    preview_metadata.clear()

    sized = {**args, "max_px": 143, "tile_width": 64, "tile_crops": [crops[0], {**crops[1], "height": 208}]}
    sized_key = _view_canvas_key("view_canvas", sized)
    assert sized_key and sized_key != _view_canvas_key("view_canvas", {**sized, "tile_width": 48})
    requests = []
    sizes = [(64, 32), (64, 139)]

    async def render_sized(action, options, *_, **kwargs):
        requests.append(options["max_px"])
        shape, = options["ids"]
        crop = dict(options["crop"])
        paper = crop.pop("contrast_against", None)
        size = sizes[ids.index(shape)]
        metadata = {}
        if paper is None:
            tile = Image.new("RGB", size)
        else:
            assert paper == "#ffffff"
            tile = Image.new("RGBA", size)
            tile.putpixel((5, 7), (0, 0, 0, 63))
            tile.putpixel((13, 21), (0, 0, 0, 64))
            metadata["contrast_margins_px"] = dict(left=20, top=31, right=74, bottom=175)
        png = io.BytesIO()
        tile.save(png, "PNG")
        return dict(id=shape, crop=crop, source_width=192, source_height=384,
                    png=base64.b64encode(png.getvalue()).decode(), **metadata)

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
    measured_sized = {**sized, "tile_crops": [crops[0], {**sized["tile_crops"][1], "contrast_against": "#ffffff"}]}
    unmeasured, scaled = (await view(measured_sized))["tiles"]
    assert unmeasured == result["tiles"][0]
    assert "preview_contrast_margins_px" not in result["tiles"][1]
    assert scaled == {
        **result["tiles"][1], "contrast_against": "#ffffff",
        "contrast_margins_px": dict(left=20, top=31, right=74, bottom=175),
        "source_contrast_box_px": dict(left=50, top=71, right=52, bottom=73, center_x=51, center_y=72),
        "preview_contrast_margins_px": dict(left=13, top=21, right=50, bottom=117),
    }
    for bad_size in ((63, 139), (64, 138)):
        sizes[1] = bad_size
        with pytest.raises(ValueError):
            await view(sized)


@pytest.mark.parametrize(("dimensions", "limit", "maximum"), [
    ([(190, 200), (140, 210), (160, 210)], 2048, 140),
    ([(96, 48), (96, 208)], 142, 63),
    ([(900, 900)] * 6, 1024, 337),
])
def test_tile_width_error_offers_largest_usable_size(dimensions, limit, maximum):
    crops = [dict(width=w, height=h) for w, h in dimensions]
    for width in (680, maximum + 1):
        with pytest.raises(ValueError, match=rf"tile_width={maximum}\b"):
            canvas._tile_layout(crops, width, 2, limit)
    sizes, *_ = canvas._tile_layout(crops, maximum, 2, limit)
    assert [w for w, _ in sizes] == [maximum] * len(crops)


@pytest.mark.parametrize(("crop_heights", "max_px", "sheet_size", "positions", "suggested_limit"), [
    ((780, 780, 780), 1024, (912, 784), [(2, 2), (306, 2), (610, 2)], None),
    ((100, 100, 100), 320, (304, 312), [(2, 2), (2, 106), (2, 210)], None),
    ((533, 533, 169), 710, (608, 710), [(2, 2), (306, 2), (2, 539)], None),
    ((533, 533, 169), 709, None, None, 710),
    ((2045, 533, 169), 2048, None, None, None),
])
async def test_contact_sheet_fits_same_image_crops_without_resizing(
    monkeypatch, crop_heights, max_px, sheet_size, positions, suggested_limit,
):
    import base64
    import io
    from PIL import Image

    crops = [dict(x=x, y=0, width=300, height=height) for x, height in zip((600, 0, 300), crop_heights)]
    margins = dict(left=5, top=7, right=294, bottom=crop_heights[-1] - 8)
    requested_crops = [*crops[:2], {**crops[2], "contrast_against": "#ffffff"}]
    requests = []
    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255)]

    async def render(action, options, *_, **kwargs):
        requests.append(options)
        crop = dict(options["crop"])
        paper = crop.pop("contrast_against", None)
        size = crop["width"], crop["height"]
        color = colors[crops.index(crop)]
        metadata = {}
        if paper:
            assert paper == "#ffffff"
            tile = Image.new("RGBA", size)
            tile.putpixel((5, 7), (*color, 255))
            metadata["contrast_margins_px"] = margins
        else:
            tile = Image.new("RGB", size, color)
        png = io.BytesIO()
        tile.save(png, "PNG")
        return dict(id="shape:a", crop=crop, source_width=900, source_height=max(crop_heights),
                    png=base64.b64encode(png.getvalue()).decode(), **metadata)

    monkeypatch.setattr(canvas, "submit_command", render)
    view = canvas._relay("view_canvas")
    args = {
        "contact_sheet": True, "ids": ["shape:a"] * 3, "tile_crops": requested_crops,
        "tile_width": 300, "max_px": max_px,
    }
    if sheet_size is None:
        with pytest.raises(ValueError) as error:
            await view(args)
        assert requests == []
        message = str(error.value)
        assert re.search(r"\btile_width=299\b", message)
        if suggested_limit is None:
            assert "2048" in message
            assert not re.search(r"\bmax_px=\d+", message)
        else:
            assert re.search(rf"\bmax_px={suggested_limit}\b", message)
        return

    result = await view(args)

    assert [request["crop"] for request in requests] == requested_crops
    assert [request["max_px"] for request in requests] == [max(300, h) for h in crop_heights]
    assert [tile["crop"] for tile in result["tiles"]] == crops
    assert all("contrast_margins_px" not in tile for tile in result["tiles"][:2])
    measured = result["tiles"][2]
    assert measured["contrast_against"] == "#ffffff"
    assert measured["contrast_margins_px"] == margins
    assert measured["source_contrast_box_px"] == dict(
        left=305, top=7, right=306, bottom=8, center_x=305.5, center_y=7.5,
    )
    assert [(tile["width"], tile["height"]) for tile in result["tiles"]] == [(300, height) for height in crop_heights]
    block, = result["_images"]
    with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as image:
        assert image.size == sheet_size
        assert [(tile["x"], tile["y"]) for tile in result["tiles"]] == positions
        assert [image.getpixel(point) for point in positions[:2]] == colors[:2]
        x, y = positions[2]
        assert image.getpixel((x, y)) == (255, 255, 255)
        assert image.getpixel((x + 5, y + 7)) == colors[2]


@pytest.mark.parametrize(("limit", "sheet_size", "caps"), [
    (1024, (654, 1000), [360, 370, 370, 310, 650]),  # one compact column
    (1568, (1308, 682), [360, 370, 370, 310, 650]),
    (2048, (1308, 682), [360, 370, 370, 310, 650]),  # avoid a second planner resize
    (999, (738, 682), [360, 370, 370, 310, 650]),  # variable-width rows
    (737, (735, 246), [241] * 5),  # every crop fits alone, but no partition fits
])
async def test_mixed_detail_sheet_avoids_downscaling_when_it_fits(monkeypatch, limit, sheet_size, caps):
    import base64
    import io
    from PIL import Image

    sizes = [(360, 160), (370, 175), (370, 175), (310, 150), (650, 320)]
    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (0, 255, 255)]
    crops = [dict(x=i, y=0, width=w, height=h) for i, (w, h) in enumerate(sizes)]
    requests = []

    async def render(action, options, *_, **kwargs):
        crop = options["crop"]
        requests.append(options["max_px"])
        w, h = sizes[crop["x"]]
        width = min(w, options["max_px"])
        png = io.BytesIO()
        Image.new("RGB", (width, round(h * width / w)), colors[crop["x"]]).save(png, "PNG")
        return dict(id="shape:a", crop=crop, source_width=700, source_height=400,
                    png=base64.b64encode(png.getvalue()).decode())

    monkeypatch.setattr(canvas, "submit_command", render)
    result = await canvas._relay("view_canvas")({
        "contact_sheet": True, "ids": ["shape:a"] * len(crops), "tile_crops": crops, "max_px": limit,
    })
    assert requests == caps
    assert (result["width"], result["height"]) == sheet_size
    assert [t["crop"] for t in result["tiles"]] == crops
    if limit >= 999:
        assert [(t["width"], t["height"]) for t in result["tiles"]] == sizes
    if limit == 999:
        positions = [(2, 9), (366, 2), (2, 181), (376, 193), (2, 360)]
        assert [(t["x"], t["y"]) for t in result["tiles"]] == positions
        block, = result["_images"]
        with Image.open(io.BytesIO(base64.b64decode(block["data"]))) as image:
            assert image.size == sheet_size
            for (x, y), (width, height), color in zip(positions, sizes, colors):
                assert image.crop((x, y, x + width, y + height)).getcolors() == [(width * height, color)]


async def test_crop_pixels_compare_first_real_readback_across_edits(monkeypatch):
    import base64
    import io
    from PIL import Image

    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    turn = SimpleNamespace(chat_id="c", user_text="[Review: ON]\n\ntest", mcp_endpoint="unused")
    crop = dict(x=3, y=4, width=2, height=2)
    args = dict(ids=["shape:a"], crop=crop)
    baselines, viewed = {}, set()
    color, level, size = "red", 0, 2

    async def render(session, endpoint, name, options):
        nonlocal color
        if name == "get_canvas":
            raise TimeoutError("read timed out")
        if name == "update_shapes" and options.get("updates"):
            color = options["updates"][0]["color"]
            if color == "green":
                raise TimeoutError("lost reply")
            return "[tool error] BrowserReplyUncertain: check get_canvas before retrying", []
        if name == "update_shapes" and options.get("lost_receipt"):
            raise TimeoutError("edit may already be applied")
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
    assert (await call("get_canvas")).startswith("[error]")
    assert await call(**args) == _VIEW_CANVAS_UNCHANGED_NOTE["en"]
    # The browser applied the edit, but neither kind of missing acknowledgement
    # can prove the old pixels are still current. Keep the original baseline.
    for fill, error, delta in (("green", "[error]", "changed"), ("red", "[tool error]", "unchanged")):
        result = await call("update_shapes", updates=[{"id": "shape:a", "color": fill}])
        assert result.startswith(error)
        assert json.loads(await call(**args))["crop_pixels"] == delta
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
    await call("update_shapes", lost_receipt=True)
    color, level = "red", 9
    assert json.loads(await call(**args))["crop_pixels"] == "unchanged"


@pytest.mark.parametrize("flag,count,has_size,batches", [
    ("ON", 1, True, (1,)),
    ("ON", 6, True, (6,)),
    ("ON", 7, True, (4, 4)),
    ("ON", 8, True, (4, 5)),
    ("ON", 11, True, (6, 6)),
    ("ON", 12, True, (4, 5, 5)),
    ("ON", 13, True, (5, 5, 5)),
    ("OFF", 8, True, ()),
    ("", 8, True, ()),
    ("ON", 2, False, ()),
])
async def test_wait_suggests_only_placed_image_previews_for_review(monkeypatch, flag, count, has_size, batches):
    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    ids = [f"shape:pic{i}" for i in range(count)]
    image = {"status": "done", "placed": True}
    if has_size:
        image["delivered_size"] = {"width": 800, "height": 600}
    results = [
        {**image, "id": "shape:holder", "shapes": []},
        {"status": "done", "shapes": ["shape:clip"]},
        {**image, "id": "shape:job", "shapes": [None, {}, "not-a-shape", "shape:has space"]},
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
    if count + 1 <= 6:  # The clip also occupies one place in the list of shapes.
        hint = receipt["refs_hint"]
        assert ids[-1] in hint and "shape:holder" not in hint and "shape:job" not in hint
        assert "not-a-shape" not in hint and "shape:has space" not in hint
    if not batches:
        assert "review_next" not in receipt
        assert "review_more" not in receipt
        return
    actions = [receipt["review_next"], *receipt.get("review_more", [])]
    assert ("review_more" in receipt) == (len(batches) > 1)
    assert tuple(len(step["arguments"]["ids"]) for step in actions) == batches
    start = 0
    for step, batch in zip(actions, batches, strict=True):
        assert step["name"] == "view_canvas"
        args = step["arguments"]
        assert args["ids"] == ids[start:start + batch]
        assert args.get("contact_sheet") is (True if batch > 1 else None)
        if len(batches) > 1 and batch >= 5:
            assert args["max_px"] == 1536
        else:
            assert "max_px" not in args
        start += batch - 1
    assert start == len(ids) - 1


@pytest.mark.parametrize("case", ["matching", "review_off", "other_job", "url_ref", "copies", "cancelled", "tight"])
async def test_wait_suggests_review_comparison_for_matching_canvas_inputs(monkeypatch, store, case):
    job = "shape:other" if case == "other_job" else "shape:job"
    url = "https://example.com/private-style.png"
    ref = url if case == "url_ref" else "shape:style"
    flag = "OFF" if case == "review_off" else "ON"
    edit = dict(prompt="Edit the box.", base="shape:source", refs=[ref], ref_modes=["style"])
    outputs = ["shape:out", "shape:copy"] if case == "copies" else ["shape:out"]
    row = dict(id=job, status="done", placed=True, delivered=1, generation_succeeded=True,
               shapes=outputs, delivered_size={"width": 800, "height": 600})
    if case == "tight":
        row["note"] = ""
        raw = json.dumps({"status": "done", "results": [row]})
        normal = local_llm._append_wait_refs_hint(raw, "zh", review=True)
        row["note"] = "x" * (local_llm.TOOL_RESULT_CAP - len(normal))

    def mcp(name, args, index):
        if name == "generate_image":
            result = {"ids": ["shape:job"]}
            if case == "cancelled":
                result["cancelled"] = True
            return json.dumps(result)
        if name == "wait_generation":
            return json.dumps({"status": "done", "results": [row]})
        assert name == "get_canvas"
        return json.dumps({"shapes": [{"id": sid, "type": "image"} for sid in outputs]})

    script = [calls(("generate_image", edit)), calls(("wait_generation", {"ids": [job]})), reply("Done")]
    rig = Rig(monkeypatch, script, store=store, mcp=mcp)
    res, events = await rig.send(f"[Review: {flag}]\n\n画一张外盒图")
    assert not res.error
    assert [name for name, _ in rig.mcp if name != "get_canvas"] == ["generate_image", "wait_generation"]
    content = next(e.text for e in events if e.t == "tool_result" and e.name == "wait_generation")
    assert url not in content
    receipt = json.loads(content)
    assert receipt["results"] == [row]
    if flag == "ON":
        assert receipt["review_next"]["arguments"]["ids"] == outputs
    else:
        assert "review_next" not in receipt
    if case == "matching":
        assert receipt["review_compare"] == {
            "name": "view_canvas",
            "arguments": {"ids": ["shape:source", "shape:style", "shape:out"], "contact_sheet": True},
        }
        assert receipt["review_roles"] == ["base", "style", "output"]
        assert any("review_compare" in msg.get("content", "") for msg in rig.requests[-1] if msg["role"] == "tool")
    else:
        assert "review_compare" not in receipt and "review_roles" not in receipt


@pytest.mark.parametrize("case", [
    "two_jobs", "long_prompts", "six_tiles", "too_many_tiles", "unknown_job", "different_roles",
    "different_order", "invalid_row", "duplicate_job", "duplicate_output", "input_collision", "job_collision", "tight",
])
def test_wait_review_comparison_for_separate_jobs(monkeypatch, case):
    count = {"six_tiles": 4, "too_many_tiles": 5}.get(case, 2)
    inputs = ["shape:content", "shape:style"]
    roles = ["content", "style"]
    jobs = [f"shape:job{i}" for i in range(count)]
    outputs = [f"shape:out{i}" for i in reversed(range(count))]
    index = {}
    for job in jobs:
        refs = inputs[::-1] if case == "different_order" and job == jobs[-1] else inputs
        modes = roles[::-1] if case == "different_roles" and job == jobs[-1] else roles
        local_llm._remember_review_inputs(index, {"refs": refs, "ref_modes": modes}, json.dumps({"ids": [job]}))

    rows = [
        dict(id=job, status="done", placed=True, delivered=1, generation_succeeded=True,
             shapes=[output], delivered_size={"width": 800, "height": 600})
        for job, output in zip(reversed(jobs), outputs)
    ]
    if case == "unknown_job":
        rows[-1]["id"] = "shape:unknown"
    if case == "invalid_row":
        rows[-1]["delivered"] = 2
    if case == "duplicate_job":
        rows[-1]["id"] = rows[0]["id"]
    if case == "duplicate_output":
        outputs[-1] = outputs[0]
        rows[-1]["shapes"] = [outputs[-1]]
    if case in ("input_collision", "job_collision"):
        outputs[-1] = inputs[0] if case == "input_collision" else jobs[-1]
        rows[-1]["shapes"] = [outputs[-1]]

    if case == "long_prompts":
        for row in rows:
            row["prompt"] = "x" * 2100
    raw = json.dumps({"status": "done", "results": rows})
    if case == "tight":
        fallback = local_llm._append_wait_refs_hint(raw, review=True)
        monkeypatch.setattr(local_llm, "TOOL_RESULT_CAP", len(fallback))
    receipt = json.loads(local_llm._append_wait_refs_hint(raw, review=True, review_inputs=index))
    # The optional comparison must not change what the ordinary receipt retains.
    assert receipt["results"] == json.loads(local_llm._append_wait_refs_hint(raw, review=True))["results"]
    assert receipt["review_next"]["arguments"]["ids"] == list(dict.fromkeys(outputs))
    if case in ("two_jobs", "long_prompts", "six_tiles"):
        args = {"ids": inputs + outputs, "contact_sheet": True}
        if case == "six_tiles":
            args["max_px"] = 1536
        assert receipt["review_compare"] == {"name": "view_canvas", "arguments": args}
        assert receipt["review_roles"] == roles + ["output"] * count
    else:
        assert "review_compare" not in receipt and "review_roles" not in receipt


@pytest.mark.parametrize("count", [1, 8])
def test_review_step_yields_to_delivery_records_at_result_limit(monkeypatch, count):
    row = {"placed": True, "status": "done", "shapes": [f"shape:art{i}" for i in range(count)],
           "delivered_size": {"width": 400, "height": 300}}
    row["prompt"] = "猫"
    raw = json.dumps({"status": "done", "results": [row]})
    normal = local_llm._append_wait_refs_hint(raw, "zh")
    monkeypatch.setattr(local_llm, "TOOL_RESULT_CAP", len(normal))
    text = local_llm._append_wait_refs_hint(raw, "zh", review=True)
    receipt = json.loads(local_llm.cap_tool_result(text, "wait_generation", {}, "zh"))
    assert receipt == json.loads(normal)
    assert "未返回成品像素" in receipt["review_hint"]

    # Even the basic hints can push a complete result past the tool limit.
    monkeypatch.setattr(local_llm, "TOOL_RESULT_CAP", len(raw))
    for review in (False, True):
        text = local_llm._append_wait_refs_hint(raw, "zh", review=review)
        assert json.loads(local_llm.cap_tool_result(text, "wait_generation", {}, "zh")) == json.loads(raw)


def test_job_id_without_canvas_output_is_never_a_reference():
    row = {"id": "shape:job", "status": "done", "placed": True, "shapes": []}
    raw = json.dumps({"status": "done", "results": [row]})
    assert local_llm._append_wait_refs_hint(raw, review=True) == raw


def _wait_receipt(count, lang="en", notices=False, review=True):
    from ComfyArt.bot.generation_bind import annotate_wait_generation_results
    from ComfyArt.bot.self_check import check

    jobs = [f"shape:job{i:018d}" for i in range(count)]
    shapes = [f"shape:out{i:018d}" for i in range(count)]
    rows = []
    for i, job in enumerate(jobs):
        w, h = (2048, 1152) if i % 2 else (1536, 2048)
        row = dict(id=job, status="done", placed=True, generation_succeeded=True, delivered=1,
                   urls=[f"/api/view?filename={i:032d}.png&subfolder=wavespeed&type=output"],
                   shapes=[shapes[i]], delivered_size=dict(width=w, height=h),
                   label=f"View {i}", prompt="details " * 80)
        if notices and i < 4:
            row.update(size_info=f"Output is smaller than expected ({w}×{h}). Delivered as generated.",
                       note="1 image(s) generated and placed on the canvas: report this as a success "
                            "with the image delivered. size_info is a neutral note you may pass on as is.")
        rows.append(row)
    raw = json.dumps(annotate_wait_generation_results(dict(status="done", results=rows), []))
    text = local_llm._append_wait_refs_hint(raw, lang, review=review)
    text = local_llm.cap_tool_result(text, "wait_generation", {}, lang)
    assert len(text) <= local_llm.TOOL_RESULT_CAP
    receipt = json.loads(text)
    blocks = [{"type": "tool_use", "name": "generate_image", "input": {"count": count}},
              {"type": "tool_result", "name": "generate_image", "text": json.dumps({"ids": jobs})},
              {"type": "tool_result", "name": "wait_generation", "text": text}]
    result = check(f"生成{count}张海报", blocks)
    assert (result.generated, result.placed, result.pending) == (count, count, 0)
    return receipt, shapes, rows


@pytest.mark.parametrize("lang", ["en", "zh"])
@pytest.mark.parametrize("notices", [False, True])
def test_eight_jobs_keep_receipts_and_review_at_normal_id_lengths(lang, notices):
    receipt, shapes, rows = _wait_receipt(8, lang, notices)
    assert receipt["review_next"] == {
        "name": "view_canvas", "arguments": {"ids": shapes[:4], "contact_sheet": True},
    }
    # Size notices leave room for the two original sheets without overlap.
    following = ({"ids": shapes[4:], "contact_sheet": True} if notices else
                 {"ids": shapes[3:], "contact_sheet": True, "max_px": 1536})
    assert receipt["review_more"] == [{"name": "view_canvas", "arguments": following}]
    assert receipt.get("prompts_omitted") or all(row.get("prompt_omitted") for row in receipt["results"])
    for before, after in zip(rows, receipt["results"], strict=True):
        assert all(after[key] == val for key, val in before.items() if key not in ("prompt", "note"))
        assert after["job_id"] == before["id"] and after["shape_id"] == before["shapes"][0]


@pytest.mark.parametrize("count, review", [(10, True), (11, True), (12, True), (12, False)])
def test_long_wait_preserves_all_job_bindings_and_urls(count, review):
    receipt, shapes, rows = _wait_receipt(count, review=review)
    assert receipt["id_aliases"] == {"job_id": "id", "shape_id": "shapes[0]"}
    for original, item in zip(rows, receipt["results"], strict=True):
        assert receipt.get("prompts_omitted") or item.get("prompt_omitted")
        restored = dict(item, job_id=item["id"], shape_id=item["shapes"][0])
        assert all(restored[k] == v for k, v in original.items() if k != "prompt")
    if count == 10:
        steps = [receipt["review_next"], *receipt["review_more"]]
        assert [s["arguments"]["ids"] for s in steps] == [shapes[:5], shapes[4:]]
    elif review:
        assert "view_canvas" in receipt["review_hint"]
    else:
        assert "review_next" not in receipt and "review_more" not in receipt


def test_wait_aliases_must_match_every_original_id_and_single_output():
    row = dict(id="job", job_id="job", shapes=["shape:a"], shape_id="shape:a")
    for changes in ({"job_id": "other"}, {"shape_id": "shape:b"}, {"shapes": ["shape:a", "shape:b"]}):
        assert local_llm._fold_wait_ids({"results": [row, {**row, **changes}]}) is None
