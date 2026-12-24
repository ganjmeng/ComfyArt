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


def test_image_refs_skip_media_even_when_they_fill_the_first_six_slots():
    def result(key, url):
        return {"status": "done", "placed": True, "urls": [url], "shapes": ["shape:" + key]}

    batch = [result(f"clip{i}", f"/api/view?type=output&filename=cut{i}%2EMP4") for i in range(5)]
    batch.append(result("voice", "https://example.org/audio.wav?download=1"))
    for add_cover in (False, True):
        rows = batch + ([result("cover", "/api/view?filename=front.png")] if add_cover else [])
        raw = json.dumps({"status": "done", "results": rows})
        reply = json.loads(local_llm._append_wait_refs_hint(raw))
        assert reply["results"] == rows and "review_next" not in reply
        assert re.findall(r"shape:\w+", reply.get("refs_hint", "")) == (["shape:cover"] if add_cover else [])


def test_hidden_outputs_keep_placement_but_are_not_suggested(monkeypatch):
    from ComfyArt.api import bot_media

    checked = []
    monkeypatch.setattr(bot_media, "motion_preview", lambda url: checked.append(url) or False)
    row = dict(status="done", placed=True, delivered=1, urls=["a.png"], shapes=["shape:a", "shape:b"],
               delivered_size={"width": 300, "height": 400}, hidden_shapes=["shape:a"])

    def review(**changes):
        checked.clear()
        receipt = {"status": "done", "results": [{**row, **changes}]}
        reply = json.loads(local_llm._append_wait_refs_hint(json.dumps(receipt), review=True))
        assert reply["results"] == receipt["results"] and "hidden_shapes" in reply["review_hint"]
        return reply

    visible = review()
    assert "shape:a" not in visible["refs_hint"] and visible["review_next"]["arguments"] == {"ids": ["shape:b"]}
    for changes in (dict(hidden_shapes=row["shapes"]), dict(delivered=2, urls=["a.png", "b.mp4"])):
        reply = review(**changes)
        assert "refs_hint" not in reply and "review_next" not in reply and not checked


def test_canvas_gaps_survive_compaction_without_reviewing_missing_files(monkeypatch):
    from ComfyArt.api import bot_media

    seen = []
    monkeypatch.setattr(bot_media, "motion_preview", lambda url: seen.append(url) or url.endswith(".mp4"))
    row = dict(status="done", placed=True, generation_succeeded=True, delivered=3,
               urls=["a.png", "b.mp4", "c.mp4"], shapes=["shape:a", "shape:copy", "shape:c"],
               unmatched_url_indices=[1], placed_url_indices=[0, 2], prompt="x" * 5000)

    def review(**changes):
        seen.clear()
        raw = json.dumps({"status": "done", "results": [{**row, **changes}]})
        compact = local_llm.cap_tool_result(raw, "wait_generation", {}, "en")
        return json.loads(local_llm._append_wait_refs_hint(compact, review=True))

    result = review()
    assert seen == ["a.png", "c.mp4"] and "refs_hint" not in result
    assert result["review_next"]["arguments"] == {"url": "c.mp4"}
    assert result["results"][0]["unmatched_url_indices"] == [1]
    for changes in (dict(placed=False, shapes=[], unmatched_url_indices=[0, 1, 2]),
                    dict(unmatched_url_indices=[True]), dict(prompt="", placed_url_indices=[0, 1])):
        reply = review(**changes)
        assert "review_next" not in reply and not seen
        assert "unmatched_url_indices" in reply["review_hint"]
    overflow = review(urls=["a.png", "x" * 5000, "c.mp4"])
    assert overflow["receipt_incomplete"] and overflow["fallback_blocked"] and not seen


def test_review_resolves_unmapped_stills_after_motion(monkeypatch):
    from ComfyArt.api import bot_media

    monkeypatch.setattr(bot_media, "motion_preview", lambda url: url.endswith(".mp4"))
    ids = ["shape:wide", "shape:copy", "shape:clip", "shape:portrait"]
    row = dict(status="done", placed=True, shapes=ids, delivered=3,
               urls=["loop.mp4", "portrait.png", "wide.png"], placed_url_indices=[0, 1, 2])

    def review(**changes):
        raw = json.dumps({"status": "done", "results": [{**row, **changes}]})
        return json.loads(local_llm._append_wait_refs_hint(raw, review=True))

    resolve = {"name": "get_canvas", "arguments": {"ids": ids}}
    mixed = review()
    assert mixed["review_next"] == {"name": "view_video", "arguments": {"url": "loop.mp4"}}
    assert mixed["review_remaining"] == [resolve] and "refs_hint" not in mixed
    assert "view_canvas" in mixed["review_hint"]
    stills = review(urls=["logo.png", "portrait.png", "wide.png"])
    assert stills["review_next"] == resolve and "review_remaining" not in stills
    assert "review_remaining" not in review(urls=["loop.mp4", "dub.wav", "track.mp3"])
    assert "review_remaining" not in review(placed_url_indices=[0, 1])
    assert "review_next" not in review(hidden_shapes=["shape:wide"])
    assert "review_next" not in review(cancelled=True)


def test_mixed_media_review_requires_a_matching_source(monkeypatch):
    from ComfyArt.api import bot_media

    seen = []

    def preview(url):
        seen.append(url)
        return url.endswith(".mp4")

    monkeypatch.setattr(bot_media, "motion_preview", preview)
    row = dict(status="done", placed=True, shapes=["shape:one", "shape:copy"],
               urls=["cover.png", "missing.mp4", "cut.mp4"], delivered=3)

    def receipt(indices, review=True):
        seen.clear()
        raw = json.dumps({"status": "done", "results": [{**row, "placed_url_indices": indices}]})
        return json.loads(local_llm._append_wait_refs_hint(raw, review=review))

    result = receipt([0, 2])
    assert result["review_next"] == {"name": "view_video", "arguments": {"url": "cut.mp4"}}
    assert seen == ["cover.png", "cut.mp4"] and "refs_hint" not in result
    assert "review_next" not in receipt([0])
    for invalid in (None, [True], [-1], [3], [1, 1], [0, 1, 2]):
        assert "review_next" not in receipt(invalid) and not seen
    assert "review_next" not in receipt([0, 2], review=False) and not seen
    row["urls"] = ["cut.mp4", "cut.mp4", "other.mp4"]
    assert "review_remaining" not in receipt([0, 1]) and seen == ["cut.mp4"]


def test_wait_anchor_matches_sources_before_recommending_multi_output_refs():
    row = {"status": "done", "placed": True, "delivered": 2,
           "urls": ["east.png", "west.png"], "shapes": ["shape:east", "shape:eastCopy"]}
    solo = {"status": "done", "placed": True, "shapes": ["shape:cover"]}
    for batch in (row, {**row, "shapes": ["shape:east"]}, {**row, "urls": []}):
        raw = json.dumps({"status": "done", "results": [batch, solo]})
        result = json.loads(local_llm._append_wait_refs_hint(raw, review=False))
        assert result["results"] == [batch, solo]
        assert "get_canvas" in result["review_hint"] and "review_next" not in result
        assert re.findall(r"shape:\w+", result["refs_hint"]) == ["shape:cover"]

    complete = {**row, "shapes": ["shape:west", "shape:east"], "delivered_size": {"width": 80, "height": 80}}
    raw = json.dumps({"status": "done", "results": [complete]})
    receipt = json.loads(local_llm._append_wait_refs_hint(raw, "zh", review=True))
    assert "refs_hint" not in receipt and "get_canvas" in receipt["review_hint"]
    assert receipt["review_next"]["arguments"] == {"ids": complete["shapes"], "contact_sheet": True}


def test_wait_refs_require_confirmed_canvas_ids():
    done = {"status": "done", "placed": True, "delivered_size": {"width": 315, "height": 420}}
    missing = dict(done, id="shape:job", shapes=[])
    gap = json.loads(local_llm._append_wait_refs_hint(json.dumps({"status": "done", "results": [missing]}),
                                                      review=True))
    assert gap["results"] == [missing] and "get_canvas" in gap["review_hint"]
    assert "refs_hint" not in gap and "review_next" not in gap
    rows = [missing, dict(done, id="shape:gone"), dict(done, shapes=["shape:failed"], cancelled=True),
            dict(done, shapes=["shape:unknown"], placed="true"),
            dict(done, shapes=[None, "shape:", "bad id", "shape:proof", "shape:proof"])]
    raw = json.dumps({"status": "done", "results": rows})
    result = json.loads(local_llm._append_wait_refs_hint(raw, review=True))
    assert result["results"] == rows
    assert re.findall(r"shape:\w+", result["refs_hint"]) == ["shape:proof"]
    assert result["review_next"]["arguments"] == {"ids": ["shape:proof"]}


@pytest.mark.parametrize("review", [True, False])
def test_wait_suggestions_preserve_a_receipt_that_fits_without_whitespace(monkeypatch, review):
    row = dict(status="done", placed=True, shapes=["shape:new"], prompt="海岸" * 600,
               delivered_size=dict(width=770, height=410))
    data = {"status": "done", "results": [row]}
    limit = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    monkeypatch.setattr(local_llm, "TOOL_RESULT_CAP", limit)
    raw = json.dumps(data, ensure_ascii=False)
    hinted = local_llm._append_wait_refs_hint(raw, review=review)
    packed = local_llm.cap_tool_result(hinted, "wait_generation", {}, "en")
    assert len(packed) <= limit and json.loads(packed) == data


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
    if flag == "ON" and count > 6:
        assert receipt["review_remaining"] == [
            {"name": "view_canvas", "arguments": {"ids": ids[6:], "contact_sheet": True}}]
    else:
        assert "review_remaining" not in receipt
    if flag == "ON":
        args = {"ids": ids[:6]}
        if count > 1:
            args["contact_sheet"] = True
        assert receipt["review_next"] == {"name": "view_canvas", "arguments": args}
    else:
        assert "review_next" not in receipt


async def test_review_follows_motion_in_a_mixed_delivery(fresh_user_dir):
    from PIL import Image
    from ComfyArt.api.bot_media import motion_preview
    from ComfyArt.api.mcp_tools.media import TOOLS
    from test_bot_send import _video

    clip = _video(fresh_user_dir)
    folder = fresh_user_dir / "output"
    still = "/api/view?filename=still.webp&type=output"
    animation = "/api/view?filename=orbit.png&type=output"
    frame = Image.new("RGB", (32, 32), "blue")
    frame.save(folder / "still.webp")
    frame.save(folder / "orbit.png", save_all=True, loop=1, duration=100,
               append_images=[Image.new("RGB", frame.size, "white")])
    assert not motion_preview("https://example.org" + animation)

    def next_step(urls, raster=True):
        row = {"status": "done", "placed": True, "shapes": ["shape:b", "shape:a"], "urls": urls}
        if raster:
            row["delivered_size"] = {"width": 32, "height": 32}
        raw = json.dumps({"status": "done", "results": [row]})
        return json.loads(local_llm._append_wait_refs_hint(raw, review=True)).get("review_next")

    assert next_step([still])["name"] == "view_canvas"
    assert next_step([clip], raster=False) == {"name": "view_video", "arguments": {"url": clip}}
    assert next_step([still, animation], raster=False) is None  # no proof both sources were placed
    step = next_step([still, animation])
    assert step == {"name": "view_video", "arguments": {"url": animation}}
    review = await TOOLS[step["name"]]["handler"](step["arguments"])
    assert review["play_count"] == 1

    # A still and an animation can share one job without any one-to-one URL/shape mapping.
    mixed = {"status": "done", "placed": True, "shapes": ["shape:b", "shape:a"],
             "urls": [still, animation], "delivered_size": {"width": 32, "height": 32}}
    movie = {"status": "done", "placed": True, "shapes": ["shape:c"], "urls": [clip]}
    raw = json.dumps({"status": "done", "results": [mixed, movie, movie]})
    receipt = json.loads(local_llm._append_wait_refs_hint(raw, review=True))
    assert receipt["review_next"] == step
    assert receipt["review_remaining"] == [
        {"name": "view_video", "arguments": {"url": clip}},
        {"name": "view_canvas", "arguments": {"ids": mixed["shapes"], "contact_sheet": True}},
    ]
    assert "requested size" in receipt["review_hint"]
    assert "逐张" in json.loads(local_llm._append_wait_refs_hint(raw, "zh", review=True))["review_hint"]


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
