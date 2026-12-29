"""#960 — skill text: paged reads, explicit truncation, and no silent repeat reads.

$0: real src/skills.ts through a node harness, plus the local-LLM loop with a scripted
LLM and a fake MCP. No WaveSpeed, no external model, no paid call.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

import pytest

from ComfyArt.bot._cli_common import TOOL_RESULT_CAP
from ComfyArt.bot.local_llm import _skill_read_key, cap_tool_result

ROOT = Path(__file__).resolve().parents[1]
needs_node = pytest.mark.skipif(
    not (ROOT / "node_modules/.bin/rolldown").exists() or not shutil.which("node"),
    reason="needs node + npm install")


@lru_cache(maxsize=1)
def report() -> dict:
    out = Path(os.environ.get("TMPDIR", "/tmp")) / f"skillpage960-{os.getpid()}.mjs"
    subprocess.run([str(ROOT / "node_modules/.bin/rolldown"), "-c", "tests/js/skillpage960/rolldown.config.mjs"],
                   cwd=ROOT, check=True, capture_output=True, env={**os.environ, "OUT": str(out)})
    return json.loads(subprocess.run(["node", str(out)], check=True, capture_output=True, text=True, timeout=60).stdout)


# --- real src/skills.ts: long skill text has a complete, usable read path ----------------

@needs_node
def test_long_skill_page1_is_not_the_whole_text_and_says_how_to_continue() -> None:
    r = report()
    assert r["page1IsWhole"] is False
    assert r["page1"]["has_more"] is True
    assert r["page1"]["offset"] == 0
    assert r["page1"]["next_offset"] == 3000
    assert r["page1"]["total_chars"] == r["total"]
    assert "next_offset" in r["page1"]["note"]
    assert "not a summary" in r["page1"]["note"]


@needs_node
def test_youtube_card1_spec_is_whole_on_page1_not_in_the_dropped_tail() -> None:
    """The QA failure had the card spec past `…[truncated]`; page 1 must carry all of card 1."""
    assert report()["page1HasCard1"] is True


@needs_node
def test_pages_join_to_the_exact_full_text() -> None:
    r = report()
    assert r["pageCount"] >= 2
    assert r["offsets"] == [0, 3000, 6000]
    assert r["contentsMatch"] is True  # every page is the real slice, not a summary
    assert r["joinedIsWhole"] is True  # no gap, no duplicate: the entire skill text is reachable
    assert r["lastHasMore"] is False and r["lastNext"] is None
    assert r["notes"] is True and r["metas"] == [r["total"]] * r["pageCount"]


@needs_node
def test_pages_fit_under_the_agent_tool_result_cap() -> None:
    r = report()
    assert r["page1Len"] < TOOL_RESULT_CAP
    assert r["file"]["len"] < TOOL_RESULT_CAP
    assert r["clampedLen"] == r["clampedCap"] == 3000
    assert r["small"]["match"] is True and r["small"]["offset"] == 10  # offset/limit honored


@needs_node
def test_long_bundled_file_is_paged_and_short_read_keeps_the_old_shape() -> None:
    r = report()
    assert r["file"]["isWhole"] is False and r["file"]["hasMore"] is True
    assert r["file"]["pages"] >= 2 and r["file"]["joined"] is True
    assert r["file"]["lastHasMore"] is False
    # a short skill still returns instructions (no consumer/test regression) and no page fields
    sr = r["shortRead"]
    assert sr["instructions"] == "short body"
    assert sr["hasContent"] is False and "hasMore" not in sr
    assert sr["jsonLen"] < TOOL_RESULT_CAP
    assert r["past"]["content"] == "" and r["past"]["hasMore"] is False
    assert "past the end" in r["past"]["note"]
    assert "notes.md" in r["missingPath"]["error"]  # no silent empty read


# --- the tool-result cap now says the tail is missing and how to fetch it -----------------

def test_truncation_marker_says_it_is_not_the_full_text_zh() -> None:
    text = "技能" * 3000
    out = cap_tool_result(text, "get_canvas", {}, "zh")
    assert len(out) > TOOL_RESULT_CAP
    assert out.startswith(text[:TOOL_RESULT_CAP])
    assert "…[truncated" in out
    assert "不是完整结果" in out and "不要把它当成全文" in out
    assert "缩小查询范围" in out


def test_canvas_pages_keep_whole_shapes_and_resume_before_browser_boundary():
    shapes = [{"id": str(i), "name": "字" * 200} for i in range(42)]
    offset = 0
    while offset < len(shapes):
        raw = json.dumps({"page": "p", "shapes": shapes[offset:], "next_offset": 42}, ensure_ascii=False)
        result = cap_tool_result(raw, "get_canvas", {"offset": float(offset)}, "en")
        page = json.loads(result)
        assert len(result) <= TOOL_RESULT_CAP and page["next_offset"] > offset
        assert page["shapes"] == shapes[offset:page["next_offset"]]
        offset = page["next_offset"]


def test_canvas_oversized_record_preserves_identity_and_reaches_next_shape():
    raw = json.dumps({"page": "p", "selection": ["z" * 4500],
                      "shapes": [{"id": "a", "url": "x" * 5000}, {"id": "b"}]})
    page = json.loads(cap_tool_result(raw, "get_canvas", {}, "en"))
    assert page["metadata_omitted"]
    assert page["shapes"] == [{"id": "a", "details_omitted": True}, {"id": "b"}]


def test_truncation_marker_on_a_skill_read_names_offset_and_limit() -> None:
    out = cap_tool_result("s" * (TOOL_RESULT_CAP + 321), "skill", {"action": "read", "id": "youtube-channel-banner"}, "en")
    assert "NOT the complete result" in out and "do not treat it as the full text" in out.lower()
    assert 'skill action="read"' in out and "offset=<chars already read>" in out and "limit=2500" in out
    assert "truncated 321 chars" in out


@pytest.mark.parametrize("lang", ["en", "zh"])
def test_truncation_continues_with_the_same_package_id_and_relative_path(lang) -> None:
    args = {"action": "read", "id": "print-proof-2", "name": "Print proof", "path": "references/ink.txt"}
    out = cap_tool_result("x" * (TOOL_RESULT_CAP + 1), "skill", args, lang)
    assert 'id="print-proof-2" name="Print proof" path="references/ink.txt"' in out


def test_truncation_marker_leaves_short_results_untouched() -> None:
    assert cap_tool_result("short", "skill", {"action": "read", "id": "x"}, "zh") == "short"


def test_agent_facing_skill_schema_documents_paging() -> None:
    """Mutation: drop offset/limit from the skill schema -> the agent cannot page."""
    canvas = (ROOT / "api/mcp_tools/canvas.py").read_text(encoding="utf-8")
    seg = canvas[canvas.index('"skill": _tool('):canvas.index('"custom_workflow"')]
    assert '"offset": {"type": "integer"' in seg and '"limit": {"type": "integer"' in seg
    assert "next_offset" in seg and "offset=next_offset" in seg


def test_agent_guide_documents_paging() -> None:
    from ComfyArt.bot.guide import AGENT_GUIDE
    assert "offset=next_offset" in AGENT_GUIDE and "has_more" in AGENT_GUIDE


# --- repeat reads: one cache entry per path/page, and an explicit recovery note -----------

@pytest.mark.parametrize("action", ["list", "resources", "read"])
@pytest.mark.parametrize("ordered", [True, False], ids=["continuous", "skipped-page"])
async def test_agent_does_not_stop_on_a_verified_skill_page_sequence(monkeypatch, store, ordered, action) -> None:
    from tests.test_agent_budget_391 import Rig, calls, reply, stop_of

    resource = {"id": "website-pack", "path": "page.html"}
    if action != "read":
        resource = {"id": "website-pack"} if action == "resources" else {}
    offsets = [0, 3, 6, 9, 12] if ordered else [0, 6, 9, 12, 15]
    total = offsets[-1] + 3

    def read_page(name, args, _):
        assert name == "skill" and args["action"] == action
        offset = args["offset"]
        end = offset + 3
        if action != "read":
            key, field = ("skills", "id") if action == "list" else ("resources", "path")
            return json.dumps({**resource, key: [{field: str(i)} for i in range(offset, end)],
                               "has_more": end < total, "next_offset": end if end < total else None})
        return json.dumps({**resource, "content": "A🌿", "offset": offset, "total_chars": total,
                           "has_more": end < total, "next_offset": end if end < total else None})

    selector = {**resource, "id": "Website-Pack"} if resource else {}
    script = [calls(("skill", {**selector, "action": action, "offset": offset})) for offset in offsets]
    rig = Rig(monkeypatch, [*script, reply("Read the whole template")], store=store, mcp=read_page)
    result, _ = await rig.send("Read the installed website template.")
    assert [args["offset"] for _, args in rig.mcp] == offsets
    assert stop_of(result)["reason" if ordered else "sub"] == ("done" if ordered else "same_tool")


def test_skill_read_cache_key_separates_pages_paths_and_limits() -> None:
    base = {"action": "read", "id": "YouTube-Channel-Banner"}
    first = _skill_read_key("skill", base)
    assert first == _skill_read_key("skill", {"id": "YouTube-Channel-Banner", "action": "read"})
    assert first != _skill_read_key("skill", {"action": "read", "name": "YouTube-Channel-Banner"})
    assert first != _skill_read_key("skill", {**base, "offset": 0})
    assert first != _skill_read_key("skill", {**base, "offset": 3000})
    assert first != _skill_read_key("skill", {**base, "path": "reference.md"})
    assert first != _skill_read_key("skill", {**base, "limit": 100})
    assert first != _skill_read_key("skill", {**base, "offset": 3000, "limit": 100})
    assert _skill_read_key("skill", {"action": "list"}) == ""
    assert _skill_read_key("ask_user", base) == ""


@needs_node
def test_case_distinct_imports_keep_their_file_pages_and_cache_entries() -> None:
    page = {"action": "read", "path": "reference.md", "offset": 0, "limit": 9}
    names = ["Case Study", "case study"]
    ids = ["case-960", "case-960-2"]
    for result, name, skill_id, text in zip(
        report()["caseDistinctPacks"], names, ids, ["Uppercase", "Lowercase"], strict=True,
    ):
        expected = {"id": skill_id, "name": name, "path": page["path"], "content": text}
        assert {key: result["byName"][key] for key in expected} == expected
        assert result["byName"] == result["byId"]
    assert _skill_read_key("skill", {**page, "name": names[0]}) != _skill_read_key("skill", {**page, "name": names[1]})
    assert _skill_read_key("skill", {**page, "id": ids[0]}) != _skill_read_key("skill", {**page, "id": ids[1]})


@pytest.fixture
def store():
    from ComfyArt.api.run_store_sqlite import SqliteRunStore
    from ComfyArt.bot.run_store import set_run_store
    saved = SqliteRunStore()
    set_run_store(saved)
    yield saved
    set_run_store(None)


CARD1 = {
    "questions": [
        {"id": "yt_delivery", "prompt": "这次横幅想怎么交付？", "allow_other": True,
         "options": [{"id": "A", "label": "先出三方向选择板，再做终稿"},
                     {"id": "B", "label": "直接出一张终稿，文字用精确排版渲染"},
                     {"id": "C", "label": "直接出一张终稿，文字由图像模型生成"}],
         "placeholder": "其它想法（比如一次出多个方向终稿）..."},
        {"id": "yt_banner_text", "prompt": "横幅上实际要出现哪些文字？", "allow_other": True,
         "options": [{"id": "A", "label": "Loomi Studio ＋ AI 绘画教程和创意工作流 ＋ 每周二/五更新"},
                     {"id": "B", "label": "Loomi Studio ＋ AI 绘画教程和创意工作流"},
                     {"id": "C", "label": "只有 Loomi Studio"}],
         "placeholder": "自己指定文案（含大小写、符号、换行）..."},
        {"id": "yt_brand_assets", "prompt": "有需要放进去的品牌资产吗？", "allow_other": True,
         "options": [{"id": "A", "label": "没有，纯图形＋文字构成识别"},
                     {"id": "B", "label": "有 Logo／头像，我上传给你"},
                     {"id": "C", "label": "需要预留真人出镜位置"}],
         "placeholder": "其它（比如指定参考图／配色）..."},
    ],
    "allow_skip": True,
    "page_count": 3,
}
ANSWERED = {"status": "answered", "selected": ["A"], "other_text": "",
            "answers": {"yt_delivery": {"selected": ["A"]}, "yt_banner_text": {"selected": ["A"]},
                        "yt_brand_assets": {"selected": ["A"]}}}


def _tool_messages(rig) -> list[str]:
    return [m["content"] for req in rig.requests for m in req
            if m.get("role") == "tool" and isinstance(m.get("content"), str)]


@needs_node
async def test_same_name_zip_resources_do_not_share_run_cache(monkeypatch, store) -> None:
    from tests.test_agent_budget_391 import Rig, calls, reply

    first, second = report()["imported"]
    assert [item["result"]["id"] for item in (first, second)] == ["print-proof", "print-proof-2"]
    assert [item["result"]["content"] for item in (first, second)] == ["Cobalt ink", "Vermilion ink"]
    results = {item["args"]["id"]: item["result"] for item in (first, second)}
    rig = Rig(monkeypatch, [calls(("skill", first["args"])), calls(("skill", second["args"])), reply("Done")],
              store=store, mcp=lambda name, args, _: json.dumps(results[args["id"]]))
    await rig.send("Compare the inks in the two imported print proof skills.")
    assert [args["id"] for name, args in rig.mcp if name == "skill"] == ["print-proof", "print-proof-2"]
    assert any("Vermilion ink" in msg for msg in _tool_messages(rig))


async def test_read_after_skill_save_in_same_batch_uses_new_body(monkeypatch, store) -> None:
    from tests.test_agent_budget_391 import Rig, calls, reply

    read = {"action": "read", "id": "print-proof"}
    save = {"action": "save", "id": "print-proof", "instructions": "UPDATED-BODY"}
    body = "OLD-BODY"

    def mcp(name, args, _):
        nonlocal body
        if args["action"] == "save":
            body = args["instructions"]
            return json.dumps({"saved": "Print proof", "id": args["id"]})
        return json.dumps({"id": args["id"], "instructions": body})

    rig = Rig(monkeypatch, [calls(("skill", read)), calls(("skill", save), ("skill", read)), reply("Done")],
              store=store, mcp=mcp)
    await rig.send("Update my print proof skill and verify its new instructions.")
    assert [args["action"] for name, args in rig.mcp if name == "skill"] == ["read", "save", "read"]
    assert any('"instructions": "UPDATED-BODY"' in msg for msg in _tool_messages(rig))


async def test_reading_the_next_page_is_not_a_cached_replay(monkeypatch, store) -> None:
    """Mutation (cache key without offset): page 2 is served from page 1's cache and the model loops."""
    from tests.test_agent_budget_391 import Rig, calls, reply, stop_of
    page1 = {"content": "PAGE-ONE " + "a" * 40, "offset": 0, "total_chars": 200, "next_offset": 100, "has_more": True}
    page2 = {"content": "PAGE-TWO " + "b" * 140, "offset": 100, "total_chars": 200, "next_offset": None, "has_more": False}

    def mcp(name, args, i):
        if name == "skill":
            return json.dumps(page2 if args.get("offset") else page1)
        if name == "ask_user":
            return json.dumps(ANSWERED)
        return "{}"

    script = [
        calls(("skill", {"action": "read", "id": "youtube-channel-banner"})),
        calls(("skill", {"action": "read", "id": "youtube-channel-banner", "offset": 100})),
        calls(("ask_user", CARD1)),
        reply("继续"),
    ]
    rig = Rig(monkeypatch, script, store=store, mcp=mcp)
    res, events = await rig.send("做 YouTube 频道横幅", goal="读一下技能说明并询问用户")
    skills = [c for c in rig.mcp if c[0] == "skill"]
    assert [c[1].get("offset") for c in skills] == [None, 100]  # page 2 really ran
    msgs = _tool_messages(rig)
    assert any("PAGE-ONE" in m for m in msgs) and any("PAGE-TWO" in m for m in msgs)
    assert not any(m.startswith("[cached]") for m in msgs)
    assert any(c[0] == "ask_user" for c in rig.mcp)  # reached the card, not stuck:repeat
    assert stop_of(res)["reason"] == "done" and res.error == ""


async def test_same_page_read_shows_cached_and_continues(monkeypatch, store, caplog) -> None:
    """Mutation (silent cache replay): the model sees identical text again with no recovery note."""
    from tests.test_agent_budget_391 import Rig, calls, reply, stop_of
    page1 = {"content": "PAGE-ONE " + "a" * 40, "offset": 0, "total_chars": 100, "next_offset": None, "has_more": False}

    def mcp(name, args, i):
        if name == "skill":
            return json.dumps(page1)
        if name == "ask_user":
            return json.dumps(ANSWERED)
        return "{}"

    script = [
        calls(("skill", {"action": "read", "id": "youtube-channel-banner"})),
        calls(("skill", {"action": "read", "id": "youtube-channel-banner"})),
        calls(("ask_user", CARD1)),
        reply("继续"),
    ]
    rig = Rig(monkeypatch, script, store=store, mcp=mcp)
    with caplog.at_level(logging.INFO, logger="ComfyArt.bot.local_llm"):
        res, _events = await rig.send("做 YouTube 频道横幅", goal="读一下技能说明并询问用户")
    assert len([c for c in rig.mcp if c[0] == "skill"]) == 1  # the repeat did not hit MCP again
    cached = [m for m in _tool_messages(rig) if m.startswith("[cached]")]
    assert cached and all(m == cached[0] for m in cached)  # one distinct cached result, re-sent each step
    assert "不要再读同一段" in cached[0] and "PAGE-ONE" in cached[0]
    assert any(c[0] == "ask_user" for c in rig.mcp)
    assert stop_of(res)["reason"] == "done"
    assert any("skill read from cache" in rec.getMessage() and "youtube-channel-banner" in rec.getMessage()
               for rec in caplog.records)


async def test_truncated_tool_result_tells_the_agent_it_is_incomplete(monkeypatch, store) -> None:
    """Mutation (bare `…[truncated N chars]`): the model cannot tell the tail is missing."""
    from tests.test_agent_budget_391 import Rig, calls, reply

    rig = Rig(monkeypatch, [calls(("get_canvas", {})), reply("ok")], store=store,
              mcp=lambda name, a, i: "C" * (TOOL_RESULT_CAP + 500))
    await rig.send("看画布")
    msg = next(m for m in _tool_messages(rig) if m.startswith("C"))
    assert "…[truncated 500 chars" in msg
    assert "不是完整结果" in msg and "不要把它当成全文" in msg
    assert "缩小查询范围" in msg


async def test_tool_error_result_is_marked_as_a_failed_step(monkeypatch, store) -> None:
    """Mutation: drop the `[tool error]` check -> an ask_user rejection looks like a success row."""
    from tests.test_agent_budget_391 import Rig, calls, reply

    rig = Rig(monkeypatch, [calls(("ask_user", {"allow_skip": True})), reply("ok")], store=store,
              mcp=lambda name, a, i: "[tool error] ValueError: prompt is required (or pass questions[])")
    _res, events = await rig.send("问用户")
    tr = next(e for e in events if e.t == "tool_result" and e.name == "ask_user")
    assert tr.is_error is True and "prompt is required" in tr.text


def test_short_bundle_discovery_advances_without_claiming_canvas_outputs():
    from ComfyArt.bot.run_budget import ProgressTracker, StepObservation

    tracker = ProgressTracker()
    skill = {"id": "print-proof"}
    plan, image = {"path": "plan.json"}, {"path": "poster.png"}
    last = {"has_more": False, "next_offset": None}
    steps = [
        ({"action": "list"}, {**last, "skills": [skill]}),
        ({"action": "read", **skill}, {**skill, "instructions": "Follow plan.json"}),
        ({"action": "resources", **skill}, {**last, **skill, "resources": [plan, image]}),
        ({"action": "read", **skill, **plan}, {**skill, **plan, "content": "Use poster.png"}),
        ({"action": "read", **skill, **image}, {**skill, **image, "skill_image": {**skill, **image}}),
    ]
    for step, (args, result) in enumerate(steps, 1):
        obs = StepObservation("skill", "skill\x00" + json.dumps(args), json.dumps(result))
        assert tracker.observe(step, [obs]) is None
        assert tracker.same_tool_run == 0 and not tracker.seen_artifacts
    tracker.observe(6, [StepObservation("skill", 'skill\x00{"action":"save"}', '{"saved":"Proof"}')])
    assert not tracker.skill_read_cursors


def test_long_wait_preserves_batch_receipts_and_goal_counts():
    from ComfyArt.bot.self_check import check

    ids = ["a", "b", "c", "d"]
    results = [{"id": key, "status": "done", "label": "稿" + key, "prompt": key * 1200,
                "shapes": ["shape:" + key], "urls": [key + ".png"],
                "delivered_size": {"width": 2560, "height": 1440}} for key in reversed(ids)]
    results[1].update(status="error", error="failed", shapes=[], urls=[])
    data = {"results": results, "refs_hint": "review the actual images"}
    text = cap_tool_result(json.dumps(data), "wait_generation", {}, "zh")
    assert len(text) <= TOOL_RESULT_CAP
    for row in results:
        del row["prompt"]
        row["prompt_omitted"] = True
    assert json.loads(text) == data
    blocks = [{"type": "tool_use", "name": "generate_image", "input": {"count": 4}},
              {"type": "tool_result", "name": "generate_image", "text": json.dumps({"ids": ids})},
              {"type": "tool_result", "name": "wait_generation", "text": text}]
    sc = check("生成四张海报", blocks)
    assert (sc.generated, sc.placed, sc.pending, sc.missing) == (3, 3, 0, 1)


@pytest.mark.parametrize("review", ["ON", "OFF"])
async def test_mixed_wait_keeps_placed_outputs_and_verbatim_errors(monkeypatch, review):
    from types import SimpleNamespace

    from ComfyArt.bot.generation_bind import annotate_wait_generation_results
    from ComfyArt.bot.local_llm import LocalLlmProvider, model_call_failed
    from ComfyArt.bot.providers import TurnHandle
    from ComfyArt.bot.run_budget import void_ids
    from ComfyArt.bot.self_check import check

    relay = ("user_message is already in the user's language; reply with it word for word (keep any link), "
             "do not paraphrase or quote a raw error")
    ids = [f"shape:{i:020d}" for i in range(8)]
    rows = []
    for i, job in enumerate(ids):
        if i in (1, 4, 7):
            rows.append(dict(id=job, status="done", placed=True, generation_succeeded=True, delivered=1,
                             shapes=[f"shape:poster{i}"], urls=[f"/api/view?filename=poster{i}.png&type=output"],
                             delivered_size={"width": 960, "height": 1280}))
            continue
        message = ("The task timed out and may have been charged about $0.10. Retrying may charge again.\n\n"
                   f"Task ID: `{i:032d}` (include it in feedback or refund requests)")
        if i == 3:
            message = "Payment refunded. See https://example.org/credits"
        rows.append(dict(id=job, status="error", error=message, user_message=message,
                         charged=True, refunded=i == 3, note=relay))
    blocks = [{"type": "tool_use", "name": "generate_image", "input": {"count": 8}},
              {"type": "tool_result", "name": "generate_image", "text": json.dumps({"ids": ids})}]
    payload = annotate_wait_generation_results({"status": "done", "results": rows}, blocks)

    async def wait(*args):
        return json.dumps(payload)

    events = []

    async def emit(event):
        events.append(event)

    provider = LocalLlmProvider(base_url="http://127.0.0.1:1/v1")
    monkeypatch.setattr(provider, "_wait_stage_done", wait)
    turn = SimpleNamespace(chat_id="c", mcp_endpoint="", user_text=f"[Review: {review}]\n\nGenerate 8 posters")
    item = dict(name="wait_generation", args={"ids": ids}, id="w", skill_key="", cached=False)
    [reply] = await provider._emit_mcp(item, session=None, turn=turn, emit=emit, handle=TurnHandle(),
                                       done=[], lang="en", skill_cache={}, llm_model="local")
    text = reply["content"]
    assert events[-1].text == text
    assert len(text) <= TOOL_RESULT_CAP
    receipt = json.loads(text)
    assert receipt["error_note"] == relay and receipt["fallback_blocked"] is True
    assert all(f"shape:poster{i}" in receipt["refs_hint"] for i in (1, 4, 7))
    assert receipt["results"] == [{k: v for k, v in row.items() if k != "note"} for row in rows]
    assert void_ids(text) == void_ids(payload) == [ids[3]]
    assert model_call_failed("wait_generation", {}, text) is None
    blocks.append({"type": "tool_result", "name": "wait_generation", "text": text})
    sc = check("Generate 8 posters", blocks)
    assert (sc.generated, sc.placed, sc.pending, sc.missing) == (3, 3, 0, 5)
