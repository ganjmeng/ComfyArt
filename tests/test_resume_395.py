"""Regression for restoring a mixed canvas/paid tool step after a crash."""
import json

import pytest

from test_agent_budget_391 import Crash, Rig, calls, expire_leases, reply, stop_of, store  # noqa: F401


@pytest.mark.parametrize("text_first", [True, False], ids=["text-first", "paid-first"])
async def test_resume_mixed_tool_step(monkeypatch, store, text_first):
    add = ("add_text", {"text": "caption"})
    generate = ("generate_image", {"prompt": "cat", "model": "m"})
    order = (add, generate) if text_first else (generate, add)
    text_id, paid_id = ("t0", "t1") if text_first else ("t1", "t0")
    prices = {"generate_image": 0.5}

    def crash_during_generation(name, args, index):
        if name == "generate_image":
            return Crash()
        return json.dumps({"id": "shape:original"})

    first = Rig(monkeypatch, [calls(*order)], store=store, prices=prices, mcp=crash_during_generation)
    with pytest.raises(Crash):
        await first.send("加字并生成图片", goal="")
    assert [name for name, _ in first.mcp] == ["add_text", "generate_image"]
    (run,) = store.list_runs(chat_id="c")
    run_id = run["id"]
    paid = [event for event in store.list_usage_events(run_id=run_id) if event["kind"] == "paid_call"]
    assert [event["status"] for event in paid] == ["pending"]
    expire_leases(store)
    assert store.mark_interrupted() == 1

    next_step = calls(add)
    next_step["choices"][0]["message"]["tool_calls"][0]["id"] = text_id
    observed = []

    def script(messages, index):
        observed.append([dict(message) for message in messages if message["role"] == "tool"])
        return [next_step, reply("好了")][index]

    def write_text(name, args, index):
        return json.dumps({"id": f"shape:resumed-{index}"})

    resumed = Rig(monkeypatch, script, store=store, prices=prices, mcp=write_text)
    result, _ = await resumed.send("", resume=run_id)
    assert result.run, result.error
    assert stop_of(result)["reason"] == "done"
    assert [(name, args.get("text")) for name, args in resumed.mcp] == [("add_text", "caption")]
    assert [message["tool_call_id"] for message in observed[0]] == ["t0", "t1"]
    results = {message["tool_call_id"]: message["content"] for message in observed[0]}
    assert "shape:original" in results[text_id]
    assert "wait_generation / get_canvas" in results[paid_id]
    assert observed[1][-1]["tool_call_id"] == text_id
    assert "shape:resumed-1" in observed[1][-1]["content"]


async def test_resume_free_tools_refreshes_reads(monkeypatch, store):
    step = calls(("add_text", {"text": "caption"}), ("get_canvas", {}), ("add_shape", {"kind": "rect"}))

    def interrupt(name, args, index):
        return Crash() if name == "add_shape" else json.dumps({"id": "shape:before"})

    first = Rig(monkeypatch, [step], store=store, mcp=interrupt)
    with pytest.raises(Crash):
        await first.send("加标题和矩形", goal="")
    (run,) = store.list_runs(chat_id="c")
    expire_leases(store)
    assert store.mark_interrupted() == 1

    resumed = Rig(monkeypatch, [reply("好了")], store=store)
    result, _ = await resumed.send("", resume=run["id"])
    assert stop_of(result)["reason"] == "done"
    assert [name for name, _ in resumed.mcp] == ["get_canvas", "add_shape"]
    replies = [m["content"] for m in resumed.requests[0] if m["role"] == "tool"]
    assert [json.loads(r)["id"] for r in replies] == ["shape:before", "shape:1", "shape:2"]
