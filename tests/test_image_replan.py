"""An unsupported batch must return to planning before confirmation or dispatch."""

import json

import pytest

from test_agent_budget_391 import Rig, calls, reply, stop_of, store  # noqa: F401


@pytest.mark.parametrize("explicit", [True, False])
async def test_replan_single_output_before_approval(monkeypatch, store, explicit):
    model = "google/nano-banana-3/text-to-image"
    shared = dict(model=model, refs=["shape:product"], ratio="3:4")
    invalid = dict(shared, prompt="two coffee posters", count=2)
    shots = [dict(shared, prompt=f"Amber coffee tin, warm ivory paper, {layout}", count=1)
             for layout in ("top down, diagonal cast shadow", "eye level, centered silhouette")]
    cards, submitted = [], []

    def plan(args):
        return ("quote_plan", {"steps": [
            {"text": a["prompt"], "tool": "generate_image", "arguments": a} for a in args]})

    def script(messages, n):
        if n == 0:
            return calls(plan([invalid]) if explicit else ("generate_image", invalid))
        if n == 1:
            assert not cards and not submitted
            assert "count=1" in messages[-1]["content"]
            return calls(plan(shots))
        if n == 2:
            return calls(*[("generate_image", a) for a in shots])
        if n == 3:
            return calls(("wait_generation", {"ids": ["j1", "j2"]}))
        return reply("已交付两张海报")

    def mcp(name, args, n):
        if name == "generate_image":
            assert len(cards) == 1
            submitted.append(args)
            return json.dumps({"ids": [f"j{len(submitted)}"]})
        if name == "wait_generation":
            return json.dumps({"results": [dict(id=j, status="done", delivered=1, shapes=["shape:" + j])
                                            for j in args["ids"]]})
        assert name == "get_canvas"
        return '{"shapes":[{"id":"shape:j1"},{"id":"shape:j2"}]}'

    async def confirm(spec, *args, **kwargs):
        cards.append(len(spec["lines"]))
        return "start"

    rig = Rig(monkeypatch, script, store=store, mcp=mcp)
    monkeypatch.setattr(rig.p, "_threshold", lambda: 0)
    monkeypatch.setattr(rig.p, "_confirm_plan", confirm)
    result, events = await rig.send("请用 Nano Banana 3 生成两张海报")
    assert not any("count=1" in (e.text or "") for e in events if e.t in ("tool_result", "delta"))
    assert cards == [2] and stop_of(result)["reason"] == "done"
    assert [a["prompt"] for a in submitted] == [a["prompt"] for a in shots]
    assert all(a["refs"] == shared["refs"] and a["count"] == 1 for a in submitted)


async def test_bad_batch_cannot_partially_run_or_replan_forever(monkeypatch, store):
    args = {"model": "google/nano-banana-3/text-to-image", "prompt": "tin"}
    batch = calls(("generate_image", dict(args, count=1)), ("generate_image", dict(args, count=2)))
    rig = Rig(monkeypatch, [batch, batch], store=store)
    result, events = await rig.send("请用 Nano Banana 3 生成三张海报")
    assert len(rig.requests) == 2 and not rig.paid_mcp()
    assert stop_of(result)["reason"] == "error"
    assert any("未提交本组图片" in (e.text or "") for e in events if e.t == "delta")
