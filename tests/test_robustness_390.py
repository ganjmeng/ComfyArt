"""#390-1 rolling model summary of old turns. The summary model is always mocked."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json

import pytest

from ComfyArt.bot import local_llm
from ComfyArt.bot import robustness as rb
from ComfyArt.bot.local_llm import LlmHttpError, LocalLlmProvider
from ComfyArt.bot.providers import TurnRequest

WINDOW = 8_000


@pytest.fixture(autouse=True)
def kv():
    s = rb.MemoryKeyValueStore()
    rb.set_store(s)
    yield s
    rb.set_store(rb.MemoryKeyValueStore())


def _history(n=30):
    out = []
    for i in range(n // 2):
        out.append({"role": "user", "text": f"第{i}轮需求 " + "细节" * 120})
        out.append({"role": "assistant", "text": f"第{i}轮回复 " + "细节" * 120})
    return out


def _turn(n=30, **ids):
    return TurnRequest(chat_id="c", user_text="继续", history=_history(n), **ids)


class Model:
    def __init__(self, answer="- 目标：一组猫的海报\n- 要求：16:9 水彩"):
        self.calls: list[tuple[str, str, str]] = []
        self.answer = answer

    def install(self, monkeypatch, p):
        async def summ(session, base, model, previous, new_turns):
            self.calls.append((model, previous, new_turns))
            if isinstance(self.answer, BaseException):
                raise self.answer
            if callable(self.answer):
                return await self.answer()
            return self.answer
        monkeypatch.setattr(p, "_summarize_llm", summ)
        return self


async def _hist(p, turn, model="m", window=WINDOW, reserved=0):
    return await p._history_with_model_summary(None, "http://x/v1", model, turn, window, reserved=reserved)


def _p():
    return LocalLlmProvider(base_url=lambda: "http://x/v1")


async def test_history_that_fits_makes_zero_model_calls(monkeypatch):
    p = _p()
    m = Model().install(monkeypatch, p)
    msgs = await _hist(p, _turn(4))
    assert m.calls == [] and all(x["role"] != "system" for x in msgs)


async def test_old_turns_summarized_once_then_cached(monkeypatch):
    p = _p()
    m = Model().install(monkeypatch, p)
    msgs = await _hist(p, _turn())
    assert len(m.calls) == 1 and msgs[0]["role"] == "system" and "水彩" in msgs[0]["content"]
    assert sum(1 for x in msgs if x["role"] == "user") <= local_llm._VERBATIM_TURNS
    again = await _hist(p, _turn())
    assert len(m.calls) == 1 and again == msgs  # same head: 0 recomputation


@pytest.mark.parametrize("ids", [{"workspace_id": "w2"}, {"owner_id": "u2"}, {"project_id": "p2"}])
async def test_other_workspace_owner_or_project_misses_cache(monkeypatch, ids):
    p = _p()
    m = Model().install(monkeypatch, p)
    await _hist(p, _turn())
    await _hist(p, _turn(**ids))
    assert len(m.calls) == 2


async def test_changing_summary_model_misses_cache(monkeypatch):
    p = _p()
    m = Model().install(monkeypatch, p)
    await _hist(p, _turn(), model="m")
    await _hist(p, _turn(), model="m2")
    assert [c[0] for c in m.calls] == ["m", "m2"]


async def test_changing_prompt_version_misses_cache(monkeypatch):
    p = _p()
    m = Model().install(monkeypatch, p)
    await _hist(p, _turn())
    monkeypatch.setattr(rb, "PROMPT_VERSION", "v2")
    await _hist(p, _turn())
    assert len(m.calls) == 2


async def test_one_more_turn_only_summarizes_the_newly_pushed_out_turn(monkeypatch):
    p = _p()
    m = Model().install(monkeypatch, p)
    await _hist(p, _turn(30))
    await _hist(p, _turn(32))  # one more user+assistant turn
    assert len(m.calls) == 2
    _model, previous, new_turns = m.calls[1]
    assert previous == m.answer
    assert new_turns.count("user: ") == 1  # exactly one turn, the one that just left the context
    first_new = m.calls[0][2]
    assert new_turns not in first_new


@pytest.mark.parametrize("answer", ["", LlmHttpError(503, "down"), "slow"])
async def test_empty_error_or_timeout_falls_back_without_cache_and_retries(monkeypatch, kv, answer):
    p = _p()
    if answer == "slow":
        async def slow():
            await asyncio.sleep(5)
            return "late"
        answer = slow
        monkeypatch.setitem(rb.DEFAULTS, "summary_timeout_s", 0.05)
    m = Model(answer).install(monkeypatch, p)
    turn = _turn()
    msgs = await _hist(p, turn)
    assert msgs == LocalLlmProvider._history_messages(turn.history, context_window=WINDOW)
    assert kv._data == {}  # nothing cached
    await _hist(p, turn)
    assert len(m.calls) == 2  # tried again next round


async def test_summary_cut_to_remaining_budget_and_prompt_fits_window(monkeypatch):
    p = _p()
    Model("- 目标 " + "很长的摘要" * 3000).install(monkeypatch, p)
    reserved = 900
    msgs = await _hist(p, _turn(), reserved=reserved)
    summary_tokens = local_llm.count_tokens(msgs[0]["content"])
    assert summary_tokens <= local_llm.summary_token_cap(WINDOW)
    assert local_llm._message_tokens(msgs) + reserved <= local_llm.input_token_budget(WINDOW)


@pytest.mark.parametrize("mode", ["rule", "model", "cached"])
async def test_compressed_history_preserves_user_image_bindings(monkeypatch, mode):
    from ComfyArt.api.bot_turns import _replay_history, chat_store, resolve_loose_refs

    brief = "图一控制站姿，图二只替换发型，图三提供布料。衣服版型完全不变，不添加任何配饰。"
    notes = ["[图一] 精确保持肩线、站姿与斜向投影", "只替换发型与面貌", "保持亚麻与裤褶"]
    urls = [f"/api/view?filename={name}.png" for name in ("pose", "face", "linen")]
    rows = [
        {"id": "brief", "role": "user", "status": "done", "blocks": [
            {"type": "text", "text": brief},
            *[{"type": "image", "shape": f"loose:{i}", "url": url, "notes": note}
              for i, (url, note) in enumerate(zip(urls, notes))],
        ]},
        {"id": "comparison", "role": "user", "status": "done", "blocks": [
            {"type": "text", "text": "第二组仅供对比"},
            {"type": "image", "shape": "loose:0", "url": "/api/view?filename=other.png"},
        ]},
    ]
    monkeypatch.setattr(chat_store, "list_messages", lambda chat_id: rows)
    turn = _turn(12) if mode == "rule" else _turn()
    replayed = _replay_history(turn.chat_id, "")
    ids = [ref["id"] for ref in replayed[0]["refs"]]
    assert resolve_loose_refs({"refs": ids[::-1]}, turn.chat_id)["refs"] == urls[::-1]
    if mode == "rule":
        replayed.append({"role": "assistant", "text": "背景" * 3000,
                         "result": {"failures": [{"reason": "decode_error"}]}})
    turn.history[:0] = replayed

    reserved = 900
    if mode == "rule":
        msgs = local_llm.fit_history(turn.history, context_window=WINDOW, reserved_tokens=reserved)
    else:
        p = _p()
        model = Model("- 目标：修改人物").install(monkeypatch, p)
        msgs = await _hist(p, turn, reserved=reserved)
        if mode == "cached":
            cached = await _hist(p, turn, reserved=reserved)
            assert cached == msgs
            msgs = cached
        assert len(model.calls) == 1
        assert model.answer in msgs[0]["content"]
        assert all(value not in model.calls[0][2] for value in [brief, *notes])

    assert local_llm._message_tokens(msgs) + reserved <= local_llm.input_token_budget(WINDOW)
    protected = [msg["content"] for msg in msgs if msg["role"] == "user" and brief in msg["content"]]
    assert len(protected) == 1
    assert json.loads(protected[0].split("\n", 1)[1]) == {
        "brief": brief,
        "images": [{"index": i, "id": ref_id, "notes": note}
                   for i, (ref_id, note) in enumerate(zip(ids, notes), 1)],
    }
    system = "\n".join(msg["content"] for msg in msgs if msg["role"] == "system")
    assert all(value not in system for value in [brief, *notes])
    assert local_llm._message_tokens(msgs[:2]) <= local_llm.summary_token_cap(WINDOW)
    if mode == "rule":
        assert "decode_error" in system
        tiny = local_llm.fit_history(turn.history, context_window=WINDOW, max_input_tokens=(
            local_llm._message_tokens(msgs[2:]) + 100))
        assert "decode_error" in tiny[0]["content"]
        assert tiny[1:] == msgs[2:]  # Never truncate a binding or split the verbatim tail.


async def test_summary_prompt_keeps_goals_requirements_decisions_shapes_failures(monkeypatch):
    p = _p()
    sent = {}

    async def fake(session, method, url, *, headers, json_body=None, timeout=120):
        sent["body"], sent["timeout"] = json_body, timeout
        return {"choices": [{"message": {"content": "- ok"}}]}
    monkeypatch.setattr(p, "_request_json", fake)
    out = await p._summarize_llm(None, "http://x/v1", "m", "旧摘要", "user: 新的一轮")
    assert out == "- ok" and sent["timeout"] <= 20
    system = sent["body"]["messages"][0]["content"]
    for item in ("Goals", "Requirements", "Decisions", "Canvas objects", "Failures"):
        assert item in system
    assert "旧摘要" in sent["body"]["messages"][1]["content"]


def test_store_is_scoped_and_locked():
    s = rb.MemoryKeyValueStore()
    s.put("summary", "k", "v", workspace_id="w", owner_id="o", project_id="p")
    assert s.get("summary", "k", workspace_id="w", owner_id="o", project_id="p") == "v"
    assert s.get("summary", "k", workspace_id="w", owner_id="o", project_id="other") is None
    assert hasattr(s, "_lock")


def test_store_survives_concurrent_readers_and_writers():
    """Threads hammering one small store: no exception, never over capacity, last write wins."""
    import sys
    import threading
    s = rb.MemoryKeyValueStore(max_items=8)
    ids = dict(workspace_id="w", owner_id="o", project_id="p")
    errors: list = []
    old = sys.getswitchinterval()
    sys.setswitchinterval(1e-6)
    try:
        def writer(n):
            try:
                for i in range(3000):
                    s.put("summary", f"{n}-{i}", str(i), **ids)
                    assert len(s._data) <= 8
            except BaseException as e:  # noqa: BLE001
                errors.append(e)

        def reader():
            try:
                for i in range(3000):
                    s.get("summary", f"0-{i}", **ids)
            except BaseException as e:  # noqa: BLE001
                errors.append(e)
        ts = [threading.Thread(target=writer, args=(n,)) for n in range(8)]
        ts += [threading.Thread(target=reader) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
    finally:
        sys.setswitchinterval(old)
    assert not errors, errors[:3]
    assert len(s._data) <= 8


def test_store_evicts_oldest_entry_first_at_512():
    s = rb.MemoryKeyValueStore()
    ids = dict(workspace_id="w", owner_id="o", project_id="p")
    for i in range(512):
        s.put("summary", f"k{i}", str(i), **ids)
    s.put("summary", "k0", "again", **ids)  # overwriting an existing key never evicts
    assert len(s._data) == 512 and s.get("summary", "k0", **ids) == "again"
    s.put("summary", "k512", "512", **ids)  # entry 513 evicts the oldest (k0 kept its slot)
    assert len(s._data) == 512
    assert s.get("summary", "k0", **ids) is None
    assert s.get("summary", "k1", **ids) == "1"
    assert s.get("summary", "k512", **ids) == "512"


# ------------------------------------------------------------- AC2 real window (#390-2)
def _models_stub(p, payloads, calls):
    """`payloads` maps base URL -> /models body; `calls` records every fetched URL."""
    async def fake(session, method, url, *, headers, json_body=None, timeout=120):
        calls.append(url)
        return payloads[url.rsplit("/models", 1)[0]]
    p._request_json = fake


async def test_ac2_window_uses_declared_128k_else_270k():
    p = LocalLlmProvider(base_url=lambda: "http://x/v1")
    calls: list = []
    _models_stub(p, {"http://x/v1": {"data": [{"id": "big", "context_length": 128_000},
                                              {"id": "anon"}]}}, calls)
    assert await p._context_window(None, "big") == 128_000
    assert local_llm.input_token_budget(128_000) == 128_000 * 70 // 100
    assert await p._context_window(None, "anon") == 270_000
    assert len(calls) == 1  # both answered from one /models fetch


@pytest.mark.parametrize("entry", [
    {"id": "m", "model_info": {"max_input_tokens": 128_000}},           # LiteLLM
    {"id": "m", "top_provider": {"context_length": 128_000}},           # OpenRouter
    {"id": "m", "model_info": {"llama.context_length": 128_000}},       # GGUF-style
], ids=["litellm", "openrouter-top-provider", "gguf-prefixed"])
async def test_ac2_window_read_from_gateway_shapes(entry):
    """Red on main: these shapes were missed and fell back to the default window."""
    p = LocalLlmProvider(base_url=lambda: "http://x/v1")
    _models_stub(p, {"http://x/v1": {"data": [entry]}}, [])
    assert await p._context_window(None, "m") == 128_000


async def test_ac2_window_cache_is_per_endpoint():
    """Red on main: the cache was keyed by model id only, so switching endpoints kept
    the old endpoint's window for a model with the same id."""
    base = {"url": "http://small/v1"}
    p = LocalLlmProvider(base_url=lambda: base["url"])
    calls: list = []
    _models_stub(p, {
        "http://small/v1": {"data": [{"id": "qwen", "context_length": 8_192}]},
        "http://big/v1": {"data": [{"id": "qwen", "context_length": 128_000}]},
    }, calls)
    assert await p._context_window(None, "qwen") == 8_192
    base["url"] = "http://big/v1"
    assert await p._context_window(None, "qwen") == 128_000
    base["url"] = "http://small/v1"
    assert await p._context_window(None, "qwen") == 8_192
    assert calls == ["http://small/v1/models", "http://big/v1/models"]


async def test_ac2_declared_window_reaches_history_budget():
    """The declared window, not a fixed default, sizes the history kept in the prompt."""
    p = LocalLlmProvider(base_url=lambda: "http://x/v1")
    _models_stub(p, {"http://x/v1": {"data": [{"id": "big", "context_length": 128_000}]}}, [])
    window = await p._context_window(None, "big")
    history = [{"role": r, "text": "字" * 3_000}
               for _ in range(10) for r in ("user", "assistant")]
    # 60k tokens: over 32k*70% (22.4k), under 128k*70% (89.6k)
    wide = LocalLlmProvider._history_messages(history, context_window=window)
    narrow = LocalLlmProvider._history_messages(history, context_window=32_000)
    assert [m["content"] for m in wide] == [m["text"] for m in history]
    assert len(narrow) < len(history)


@pytest.mark.parametrize("with_images", [False, True], ids=["text-only", "attached-images"])
async def test_edited_copy_follows_the_original_answer_after_compression(monkeypatch, with_images):
    from ComfyArt.api.bot_turns import format_ref_lines

    old = "5 km every day"
    change = "Keep the route. Change the caption to 3.75 km on Sundays only."
    refs = [{"kind": "image", "id": f"loose:{i}", "src": f"https://example.invalid/{i}.png"}
            for i in (9, 2)] if with_images else []
    edited_text = "\n".join([change, *format_ref_lines(refs)])
    history = [{"role": "user", "text": "Design a trail sign."},
               {"role": "assistant", "question_answers": [{"question_id": "caption", "other_text": old}]},
               {"role": "assistant", "text": "draft " * 5000},
               {"role": "user", "text": edited_text, "refs": refs},
               *({"role": "user", "text": f"recent {i}"} for i in range(6))]
    turn = _turn()
    turn.history = history
    provider = _p()
    model = Model("Trail sign").install(monkeypatch, provider)
    for messages in (local_llm.fit_history(history, context_window=WINDOW),
                     await _hist(provider, turn), await _hist(provider, turn)):
        summary, answer, revision, *tail = messages
        assert old in answer["content"] and answer["role"] == "assistant"
        assert revision["role"] == "user" and change in revision["content"]
        if with_images:
            record = json.loads(revision["content"].split("\n", 1)[1])
            assert record == {"edit": change, "images": [
                {"index": 1, "id": "loose:9"}, {"index": 2, "id": "loose:2"}]}
        assert old not in summary["content"] and "3.75" not in summary["content"]
        assert [m["content"] for m in tail] == [m["text"] for m in history[-6:]]
        assert local_llm._message_tokens(messages[:3]) <= local_llm.summary_token_cap(WINDOW)
    assert len(model.calls) == 1 and "3.75" not in model.calls[0][2]
    assert history[3]["text"] == edited_text
    # An edit too long for the record allowance must not resurrect the old choice.
    history[3]["text"] = "3.75 km on Sundays only. " + "Conditions " * 500
    tight = local_llm.fit_history(history, context_window=WINDOW)
    assert old not in str(tight) and "3.75" not in str(tight)

    if with_images:
        # A subsequent image brief can specify roles without a correction verb.
        history[3]["text"] = edited_text
        history.insert(4, {"role": "user", "text": "Cover: second image only.", "refs": refs[::-1]})
        later = local_llm.fit_history(history, context_window=WINDOW)[-7]
        assert json.loads(later["content"].split("\n", 1)[1]) == {"edit": "Cover: second image only.", "images": [
            {"index": 1, "id": "loose:2"}, {"index": 2, "id": "loose:9"}]}


@pytest.mark.parametrize(
    "brief, notes",
    [("", None), ("Change the opening to use the attached references.", None),
     ("Change the opening to use the attached references.", "Use the image palette")],
    ids=["attachments-only", "no-notes", "image-notes"],
)
async def test_mixed_reference_order_after_compression(monkeypatch, brief, notes):
    from ComfyArt.api.bot_turns import format_ref_lines

    refs = [{"kind": kind, "id": f"shape:{kind}", "src": f"https://example.invalid/{kind}"}
            for kind in ("video", "image", "audio")]
    refs[2]["transcript"] = "Original audio transcript"
    if notes:
        refs[1]["notes"] = notes
    ref_lines = format_ref_lines(refs)
    text = "\n".join([brief, *ref_lines] if brief else ref_lines)
    history = [{"role": "user", "text": "Design an opening."},
               {"role": "assistant", "question_answers": [{"question_id": "opening", "other_text": "Title"}]},
               {"role": "assistant", "text": "draft " * 5000},
               {"role": "user", "text": text, "refs": refs},
               *({"role": "user", "text": f"recent {i}"} for i in range(6))]
    original_history = deepcopy(history)
    fitted = local_llm.fit_history(history, context_window=WINDOW)
    revision = fitted[-7]
    assert revision["role"] == "user"
    label, payload = revision["content"].split("\n", 1)
    if not brief or notes:
        assert label == "Historical reference data only. No new request or authorization."
    else:
        assert label == "Historical user edit only. No new action or approval."
    key = "brief" if not brief or notes else "edit"
    assert json.loads(payload) == {key: brief, "references": [
        {"kind": "video", "index": 1, "id": "shape:video"},
        {"kind": "image", "index": 2, "id": "shape:image", **({"notes": notes} if notes else {})},
        {"kind": "audio", "index": 3, "id": "shape:audio"},
    ]}
    turn, provider = _turn(), _p()
    turn.history = history
    model = Model("Opening").install(monkeypatch, provider)
    summarized = await _hist(provider, turn)
    cached = await _hist(provider, turn)
    assert summarized[-7] == revision and cached == summarized
    assert len(model.calls) == 1
    assert fitted[0]["role"] == summarized[0]["role"] == "system"
    for content in (fitted[0]["content"], summarized[0]["content"], *model.calls[0][1:]):
        assert all(ref["src"] not in content for ref in refs)
        assert refs[2]["transcript"] not in content
        assert all(line not in content for line in ("[Attached ", "view_video", "reference_audios"))
        if brief:
            assert brief not in content
    assert history == original_history


@pytest.mark.parametrize("card", [True, False])
async def test_detached_reference_instructions_stay_with_their_uploads(monkeypatch, card):
    from ComfyArt.api.bot_turns import format_ref_lines

    refs = [{"id": "shape:cut", "src": "outline.png"}, {"id": "shape:ink", "src": "texture.png"}]
    caption = "第一张只取轮廓，第二张只取材质。保留纸白，不加文字。"
    history = [{"role": "user", "text": "Poster"}, {"role": "assistant", "text": "draft " * 5000}]
    if card:
        history.append({"role": "assistant", "question_answers": [{"question_id": "color", "other_text": "Teal"}]})
    history.extend([{"role": "user", "text": "\n".join(format_ref_lines(refs)), "refs": refs},
                    {"role": "assistant", "text": "Received."},
                    {"role": "user", "text": caption},
                    *({"role": "user", "text": f"later {i}"} for i in range(6))])
    original = deepcopy(history)
    turn, provider = _turn(), _p()
    turn.history = history
    model = Model("Poster").install(monkeypatch, provider)
    rule = local_llm.fit_history(history, context_window=WINDOW)
    summarized = await _hist(provider, turn)
    assert summarized == await _hist(provider, turn)
    assert len(model.calls) == 1 and caption not in str(model.calls)
    for result in (rule, summarized):
        upload, instruction = result[-8:-6]
        assert upload["role"] == instruction["role"] == "user"
        assert [r["id"] for r in json.loads(upload["content"].split("\n", 1)[1])["images"]] == [
            "shape:cut", "shape:ink"]
        assert json.loads(instruction["content"].split("\n", 1)[1]) == {"edit": caption}
        assert caption not in result[0]["content"]
    short = local_llm.fit_history(history, context_window=WINDOW,
                                  max_input_tokens=local_llm._message_tokens(rule[-6:]) + 100)
    assert short[1:] == rule[-6:] and caption not in short[0]["content"]
    assert history == original
