"""Revalidate live canvas delivery before publishing the closing reply."""

import json

import pytest

from ComfyArt.api.bot_send import compose_provider_text
from ComfyArt.bot.providers import TurnHandle, TurnRequest
from ComfyArt.bot.self_check import check
from test_agent_budget_391 import Rig, calls, card, reply, stop_of, store
from test_self_check_383 import gen_blocks


@pytest.mark.parametrize("case", ["removed-at-close", "already-removed", "early-claim"])
async def test_removed_generated_image_cannot_close_or_charge_again(monkeypatch, store, case):
    image = {"id": "shape:delivery-test-print", "type": "image"}
    job = "delivery-test-job"
    closing = "图片已交付到画布。"
    steps = [calls(("generate_image", {"prompt": "一张蓝色山峰插画", "model": "m"})),
             calls(("wait_generation", {"ids": [job]})), reply(closing)]
    if case == "early-claim":
        steps.insert(1, reply(closing))

    def mcp(name, args, index):
        if name == "generate_image":
            return json.dumps({"ids": [job]})
        if name == "wait_generation":
            assert args["ids"] == [job]
            return json.dumps({"results": [{"id": job, "status": "done", "shapes": [image]}]})
        if name == "get_canvas":
            assert args == {"ids": [image["id"]]}
            return json.dumps({"shapes": [image] if index == 3 and case != "already-removed" else []})
        pytest.fail(f"Unexpected tool call: {name}")

    rig = Rig(monkeypatch, steps, mcp=mcp, store=store, prices={"generate_image": 0.01})
    result, events = await rig.send("请生成一张蓝色山峰插画，放到画布上。")
    assert [name for name, _ in rig.mcp] == ["generate_image", "wait_generation", "get_canvas", "get_canvas"]
    assert rig.n == len(steps) and result.run["log"]["paid_calls"] == 1
    saved = store.get_run(result.run["run_id"])
    assert stop_of(result)["code"] == card(events)["stop"]["code"] == "stuck:self_check_failed"
    assert result.run["status"] == saved["status"] == "paused"
    assert "画布上 0 张" in result.error and "保留在画布上" not in result.error
    check = result.run["self_check"]
    assert (check["self_check"], check["kind"], check["generated"], check["placed_ids"]) == ("fail", "image", 1, [])
    assert not [event for event in events if event.t == "delta"]
    assert closing not in json.dumps(saved["state"], ensure_ascii=False)


async def test_removed_text_is_not_announced(monkeypatch):
    text = {"id": "shape:caption", "type": "text"}

    def mcp(name, args, index):
        if name == "add_text":
            return json.dumps({"id": text["id"]})
        assert name == "get_canvas"
        return json.dumps({"shapes": [text] if index == 2 else []})

    rig = Rig(monkeypatch, [calls(("add_text", {"text": "云下见"})), reply("已写好。")], mcp=mcp)
    result, events = await rig.send("写一条标语并放到画布。")
    assert stop_of(result)["code"] == "stuck:self_check_failed"
    assert not [event for event in events if event.t == "delta"]


@pytest.mark.parametrize("retained", [True, False], ids=["retained", "removed"])
async def test_new_external_skill_checks_direct_html_delivery(monkeypatch, store, retained):
    goal = "制作一份能离线打开的展览导览页，放到画布。"
    skill = "test-offline-exhibit-guide"
    read = {"action": "read", "id": skill}
    page = {"id": "shape:delivery-test-guide", "type": "html"}
    html = {"html": "<!doctype html><html lang='zh'><meta charset='utf-8'><title>展览导览</title>"
                    "<main><h1>展览导览</h1><p>一层：山峰版画。</p></main></html>"}
    closing = "离线展览导览页已交付到画布。"
    steps = [calls(("skill", read)), calls(("place_html", html)), reply(closing)]
    timeline = []

    async def tools(_session, _endpoint):
        return [{"name": name} for name in ("skill", "place_html", "get_canvas")]

    def mcp(name, args, index):
        if name == "skill":
            assert args == read
            return json.dumps({"id": skill, "content": "Create a self-contained exhibition guide with place_html."})
        if name == "place_html":
            assert args == html
            return json.dumps({"id": page["id"]})
        if name == "get_canvas":
            assert args == {"ids": [page["id"]]}
            timeline.append("get_canvas")
            return json.dumps({"shapes": [page] if index == 3 or retained else []})
        pytest.fail(f"Unexpected tool call: {name}")

    async def emit(event):
        if event.t == "delta":
            timeline.append(event.text)

    rig = Rig(monkeypatch, steps, mcp=mcp, store=store)
    monkeypatch.setattr(rig.p, "_mcp_list_tools", tools)
    turn = TurnRequest(chat_id="c", user_text=compose_provider_text(goal, skill_id=skill), goal_text=goal,
                       lang="zh", model="m", mcp_endpoint="http://x/mcp")
    result = await rig.p.send(turn, emit, TurnHandle())
    assert [name for name, _ in rig.mcp] == ["skill", "place_html", "get_canvas", "get_canvas"]
    assert rig.n == 3 and result.run["log"]["paid_calls"] == 0
    assert stop_of(result)["code"] == ("done" if retained else "stuck:self_check_failed")
    saved = store.get_run(result.run["run_id"])
    assert result.run["status"] == saved["status"] == ("done" if retained else "paused")
    check = result.run["self_check"]
    assert (check["kind"], check["expected"], check["generated"]) == ("html", 1, 1)
    assert check["self_check"] == ("pass" if retained else "fail")
    assert check["placed_ids"] == ([page["id"]] if retained else [])
    assert timeline == ["get_canvas", "get_canvas"] + ([closing] if retained else [])
    texts = [block["text"] for block in saved["state"]["blocks"] if block["type"] == "text"]
    assert texts.count(closing) == int(retained)


def test_implicit_html_needs_a_direct_receipt_and_keeps_an_explicit_image_goal():
    goal = "制作一份能离线打开的展览导览页，放到画布。"
    page = {"id": "shape:delivery-test-guide", "type": "html"}
    canvas_ids = {page["id"]}
    suggestion = {"type": "tool_use", "name": "place_html", "input": {"html": "<main>展览导览</main>"}}
    existing = {"type": "tool_result", "name": "get_canvas", "text": json.dumps({"shapes": [page]})}
    for evidence in (suggestion, existing):
        assert not check(goal, [evidence], canvas_ids).applies

    receipt = {"type": "tool_result", "name": "place_html", "text": json.dumps({"id": page["id"]})}
    failed = check(goal, [suggestion, dict(receipt, status="error")], canvas_ids)
    assert failed.applies and not failed.passed
    assert failed.goal.kind == "html" and failed.missing == 1 and not failed.placed_ids

    mixed = check("参考展览导览网页，生成一张海报并放到画布。",
                  [receipt, *gen_blocks(1)], canvas_ids | {"shape:0-0"})
    assert mixed.goal.kind == "image" and mixed.passed and mixed.placed_ids == ["shape:0-0"]


async def test_paired_delivery_checks_both_ids_before_closing(monkeypatch):
    jobs = {"generate_image": "print", "generate_video": "clip"}
    outputs = [{"id": job, "status": "done", "shapes": ["shape:" + job]} for job in jobs.values()]
    steps = [calls((name, {"prompt": "coastal path", "model": "m"})) for name in jobs]
    steps += [calls(("wait_generation", {"ids": list(jobs.values())})), reply("Both delivered.")]

    def mcp(name, args, index):
        if name in jobs:
            return json.dumps({"ids": [jobs[name]]})
        if name == "wait_generation":
            return json.dumps({"results": outputs})
        assert name == "get_canvas"
        return json.dumps({"shapes": [{"id": sid} for sid in args["ids"] if index == 4 or sid != "shape:clip"]})

    rig = Rig(monkeypatch, steps, mcp=mcp)
    result, events = await rig.send("Generate one poster and one video of a coastal path.")
    assert [a["ids"] for n, a in rig.mcp if n == "get_canvas"] == [["shape:print", "shape:clip"]] * 2
    assert stop_of(result)["code"] == "stuck:self_check_failed"
    assert result.run["self_check"]["by_kind"]["video"]["missing"] == 1
    assert not [event for event in events if event.t == "delta"]
