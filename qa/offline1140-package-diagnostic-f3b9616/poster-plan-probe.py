"""Exercise the actual dispatcher with a frozen synthetic still-to-loop job."""

import asyncio
import json
import re
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path.cwd() / "tests"))
import conftest
import folder_paths
from ComfyArt.bot import local_llm, skill_output
from ComfyArt.bot.providers import TurnHandle, TurnRequest


SKILL = "animated-poster"
STILL_JOB = "shape:synthetic-still-job"
STILL_SHAPE = "shape:synthetic-placed-still"
PLANNED_STILL = "shape:planned-still"
STILL = {"prompt": "Centered glowing glass perfume bottle on a warm background", "ratio": "3:4",
         "skill": SKILL, "count": 1}
ANIMATION = {"id": PLANNED_STILL, "prompt": "Animate the warm mist and repeat the first frame",
             "duration": 5, "loop": True, "skill": SKILL}
STEPS = [{"tool": "generate_image", "text": "Poster still", "arguments": STILL},
         {"tool": "animate_image", "text": "Silent short loop", "arguments": ANIMATION}]


def tool_call(identifier, tool, args):
    return {"id": identifier, "function": {"name": tool, "arguments": json.dumps(args)}}


def static_contract():
    source = Path("src/skills.ts").read_text(encoding="utf-8")
    line = next(line for line in source.splitlines() if "{ id: 'animated-poster', name:" in line)
    instruction = re.search(r"instructions: '((?:\\'|[^'])*)'", line).group(1)
    row = skill_output.OUTPUTS[SKILL]
    return {
        "agent_plan": bool(row.get("agent_plan")),
        "always_confirm": bool(row.get("always_confirm")),
        "still_only_instruction": "Still quote only" in instruction,
        "separate_loop_quote_instruction": "separate quote_plan for the loop alone" in instruction,
        "do_not_ask_duration_in_initial_card": "Do not ask loop duration on this card" in instruction,
        "instruction": instruction.replace("\\n", "\n").replace("\\'", "'"),
    }


async def run_probe():
    provider = local_llm.LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(chat_id="poster-package", user_text="A 3:4 poster and a 5-second silent loop",
                       lang="zh", mcp_endpoint="http://127.0.0.1/mcp", model="mock")
    run = provider._paid_run_context(turn, window=32_000, lang="zh", policy=provider._run_policy())
    run.current_skill = SKILL
    gate = local_llm._PlanGate(turn.chat_id)
    loop = {"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run}
    submits, events, cards, done, transcript = [], [], [], [], []

    actual_animation = {**ANIMATION, "id": STILL_SHAPE}

    async def quote_price(model, _inputs):
        return 0.08 if model == "mock/video" else 0.02

    async def charge_price(name, _args):
        return 0.08 if name == "animate_image" else 0.02

    run.pricer = charge_price

    def route(name, args, position=0):
        return ("mock/video" if name == "animate_image" else "mock/image", args)

    async def confirm(spec, *args, **kwargs):
        cards.append({"id": "mock-start", "lines": spec["lines"], "total": spec["total"],
                      "submits_before_start": len(submits)})
        spec["confirmation_id"] = cards[-1]["id"]
        return "start"

    async def mcp(session, endpoint, name, args):
        submits.append({"tool": name, "arguments": dict(args)})
        ids = [STILL_JOB] if name == "generate_image" else ["shape:mock-video-job"]
        return json.dumps({"ids": ids, "submitted": True, "status": "submitted"}), []

    async def wait_stage(*args, **kwargs):
        return json.dumps({"status": "done", "results": [{"id": STILL_JOB, "status": "done",
                                                            "placed": True, "shapes": [STILL_SHAPE]}]})

    async def emit(event):
        if event.t == "tool_result":
            events.append({"tool": event.name, "id": event.id, "text": event.text, "is_error": event.is_error})

    async def dispatch(calls):
        await provider._dispatch_tools(calls, session=None, turn=turn, emit=emit, handle=TurnHandle(),
                                       messages=transcript, done=done, lang="zh", skill_cache={}, loop=loop,
                                       gate=gate, usage=None, llm_model="mock")

    def no_network(*args, **kwargs):
        raise AssertionError("Unexpected network access in the synthetic probe")

    with (
        patch.object(socket.socket, "connect", no_network),
        patch.object(socket.socket, "connect_ex", no_network),
        patch.object(provider, "_price_one", quote_price),
        patch.object(provider, "_price_call", charge_price),
        patch.object(provider, "_quote_route", route),
        patch.object(provider, "_threshold", lambda: 0),
        patch.object(provider, "_confirm_plan", confirm),
        patch.object(provider, "_mcp_call_tool", mcp),
        patch.object(provider, "_wait_stage_done", wait_stage),
    ):
        await dispatch([tool_call("quote", "quote_plan", {"steps": STEPS})])
        await dispatch([tool_call("still", "generate_image", STILL)])
        await dispatch([tool_call("wait", "wait_generation", {"ids": [STILL_JOB]})])
        now_blocked = gate.blocks("animate_image", actual_animation, actual_animation)
        await dispatch([tool_call("loop", "animate_image", actual_animation)])

    last = events[-1]
    assert len(cards) == 1 and len(cards[0]["lines"]) == 2 and cards[0]["submits_before_start"] == 0, cards
    assert [call["tool"] for call in submits] == ["generate_image"], submits
    assert now_blocked and last["id"] == "loop" and last["is_error"], (now_blocked, events)
    assert last["text"] == local_llm._PLAN_REFUSE["zh"], last
    return {"probe": "approved-still-and-loop-with-a-later-produced-shape", "cards": cards,
            "submitted_tools": [call["tool"] for call in submits], "confirmed_units_sent": getattr(run, "count_table_sent", None),
            "planned_reference": PLANNED_STILL, "placed_reference": STILL_SHAPE,
            "placed_receipt": next(event for event in events if event["id"] == "wait"),
            "animate_gate_refused": now_blocked, "animate_result": last, "done": done}


async def run_acp_probe():
    from ComfyArt.api.run_store_sqlite import SqliteRunStore
    from ComfyArt.bot.mcp_image_run import McpImageRun

    store = SqliteRunStore()
    turn = TurnRequest(chat_id="package-acp-chat", user_text="Draw a 3:4 still and silent loop", lang="en",
                       project_id="package-acp-project")
    adapter = McpImageRun.open(turn, TurnHandle(), store, "package-acp-message")
    priced = 0

    async def fail_on_price(_steps):
        nonlocal priced
        priced += 1
        raise AssertionError("Current ACP rejects mixed package before invoking pricing")

    def no_network(*args, **kwargs):
        raise AssertionError("Unexpected network access in the synthetic ACP probe")

    try:
        with (
            patch.object(socket.socket, "connect", no_network),
            patch.object(socket.socket, "connect_ex", no_network),
            patch.object(adapter, "_price", fail_on_price),
        ):
            result = await adapter.quote({"steps": STEPS})
        assert priced == 0 and "Include at least one generate_image step" in str(result), result
        assert not store.list_usage_events(run_id=adapter.run.run_id), result
        return {"probe": "acp-mixed-plan-refused-before-pricing", "result": result,
                "pricing_calls": priced, "usage_events": 0}
    finally:
        adapter.close("done")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="offline-poster-package") as temporary:
        folder_paths.STATE["base"] = Path(temporary)
        rev = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        probes = [("static", static_contract()), ("runtime", asyncio.run(run_probe()))]
        if Path("bot/mcp_image_run.py").is_file():
            probes.append(("acp", asyncio.run(run_acp_probe())))
        for name, value in probes:
            print(json.dumps({"rev": rev, "kind": name, **value}, ensure_ascii=False))
