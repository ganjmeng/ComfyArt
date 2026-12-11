"""The actual Agent loop must pause after a paid generation loses only its local delivery."""

import json

import pytest

from ComfyArt.bot.local_llm import model_call_failed
from test_agent_budget_391 import Rig, calls, card, reply, stop_of, store  # noqa: F401


HOLDER = "shape:kairo-paid"
TASK = "original-paid-result-526d"


@pytest.mark.parametrize(("partial", "same_step"), [(False, False), (True, False), (True, True)],
                         ids=["missing", "mixed-delivery", "paid-call-in-same-step"])
async def test_agent_wait_stops_without_requoting_a_completed_provider_task(monkeypatch, store, partial, same_step):
    rows = [{
        "id": HOLDER, "status": "delivery_unavailable", "provider_task_id": TASK,
        "generation_succeeded": True, "submitted": True, "placed": False, "delivered": 0,
        "fallback_blocked": True, "error": "The saved media is missing or has changed.",
    }]
    if partial:
        rows.append({"id": "shape:kept", "status": "done", "placed": True, "generation_succeeded": True,
                     "delivered": 1, "shapes": ["shape:placed"]})
    wait = json.dumps({"status": "done", "results": rows})
    assert model_call_failed("wait_generation", {}, wait) is None

    def mcp(name, _args, _index):
        if name == "generate_image":
            return json.dumps({"ids": [HOLDER], "model": "image-fixture"})
        if name == "wait_generation":
            return wait
        return json.dumps({"shapes": [{"id": "shape:placed", "type": "image"}] if partial else []})

    query = ("wait_generation", {"ids": [HOLDER]})
    retry = ("generate_image", {"prompt": "Try a new paid variant", "model": "another-model", "count": 1})
    scripted = [
        calls(("generate_image", {"prompt": "KAIRO bedside", "model": "image-fixture", "count": 1})),
        calls(retry, query) if same_step else calls(query),
        calls(retry),
    ]
    rig = Rig(monkeypatch, lambda _history, step: scripted[step] if step < len(scripted) else reply("Done"),
              store=store, prices={"generate_image": 0.1035}, mcp=mcp)
    result, events = await rig.send("生成两张床头商品主图" if partial else "生成一张床头商品主图")
    assert stop_of(result)["code"] == "stuck:local_delivery_unavailable"
    assert TASK in json.dumps(card(events), ensure_ascii=False)
    assert len(rig.paid_mcp()) == 1
    assert len(rig.requests) == 2
    saved = store.get_run(result.run["run_id"])["state"]
    tool_results = [json.loads(value["content"]) for value in saved["messages_compact"]
                    if value.get("role") == "tool" and str(value.get("content")).startswith("{")]
    assert any(row in result.get("results", []) for result in tool_results for row in rows[:1])
    if same_step:
        assert any(result.get("reason") == "local_delivery_unavailable"
                   and result.get("submitted") is False for result in tool_results)
