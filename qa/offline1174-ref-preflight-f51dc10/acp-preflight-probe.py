"""Exercise ACP preflight with the real router and a complete frozen catalog."""
from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path("tests").resolve()))
import conftest  # Initialize the repo's non-network host fixtures.
from ComfyArt.api import mcp, paid_guard, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID
from ComfyArt.api.run_store_sqlite import SqliteRunStore
from ComfyArt.bot.mcp_image_run import McpImageRun
from ComfyArt.bot.providers import TurnHandle, TurnRequest


BRIEF = (
    "为原创香氛品牌「桐灯 TONG」做一张竖版动态海报：主视觉是一支玻璃香氛瓶，"
    "背后是缓慢飘动的暖色光雾，标题「桐灯」，副题「一室暖光」，用于小红书封面循环。"
    "请先和我确认构图层级、动效范围和画幅比例，先不要出图"
)
STILL = {"prompt": "Centered fragrance bottle and warm mist; render 桐灯 and 一室暖光.",
         "ratio": "3:4", "count": 1}
ANIMATION = {"prompt": "Warm mist drifts and returns", "duration": 4, "ratio": "3:4",
             "generate_audio": False, "loop": True}
STILL_ID = "shape:still-job"
PLACED = {"shape_id": "shape:placed-still", "asset_id": "asset:placed-still",
          "kind": "image", "src": "fixture:still"}
EXPECTED = {
    "zh": "当前没有可用的动画模型能同时保留指定帧、额外参考素材和所选设置。本次未提交，也未扣费。",
    "en": "No available animation model can preserve the requested frames, the extra references "
          "and the selected settings. Nothing was submitted or charged.",
}


async def run_case(case, lang, catalog):
    text = "Animate a still" if case == "standalone" else BRIEF
    turn = TurnRequest(chat_id=f"preflight-{case}-{lang}", user_text=text, lang=lang,
                       project_id="offline-package-fixture")
    store = SqliteRunStore()
    adapter = McpImageRun.open(turn, TurnHandle(), store, "synthetic-message")
    adapter.run.current_skill = "" if case == "standalone" else "animated-poster"
    guard = paid_guard.begin_turn(turn.chat_id, text=text, provider_text=text, lang=lang)
    run_context = mcp._MCP_IMAGE_RUN.set(adapter)
    chat_context = BOT_CHAT_ID.set(turn.chat_id)
    cards = []
    relays = []
    asks = AsyncMock(return_value=None)

    async def price(_model, inputs):
        return (0.08 if inputs.get("feature") == "image_to_video" else 0.04, "quote", "")

    async def confirm(spec, *_args, **_kwargs):
        cards.append(spec["lines"])
        spec["confirmation_id"] = "synthetic-start"
        return "start"

    async def browser(action, args, *_other, **_kwargs):
        relays.append((action, dict(args)))
        if action == "wait_generation":
            return {"results": [{"id": STILL_ID, "status": "done", "placed": True,
                                 "delivered": 1, "generation_succeeded": True, "placed_output": PLACED}]}
        return {"ids": [STILL_ID if action == "generate_image" else "shape:motion-job"],
                "submitted": True}

    async def call(name, arguments):
        response = await mcp._tools_call({"name": name, "arguments": arguments}, external=True)
        assert not response["isError"], response
        return json.loads(response["content"][0]["text"])

    try:
        with (
            patch.dict(wavespeed._catalog, {"models": catalog}),
            patch.object(wavespeed, "catalog", AsyncMock(return_value=catalog)),
            patch.object(wavespeed, "quote_detail", AsyncMock(side_effect=price)) as prices,
            patch.object(adapter.provider, "_confirm_plan", confirm),
            patch.object(canvas, "maybe_ask_run_approval", asks),
            patch.object(canvas, "submit_command", browser),
        ):
            if case == "standalone":
                result = await call("animate_image", {"id": PLACED["shape_id"], "prompt": "Warm mist"})
            else:
                motion = dict(ANIMATION)
                if case == "unsupported":
                    motion["refs"] = ["shape:extra-design-reference"]
                result = await call("quote_plan", {"steps": [
                    {"tool": "generate_image", "text": "Still", "arguments": STILL},
                    {"tool": "animate_image", "text": "Loop", "source_step": 1, "arguments": motion},
                ]})
                if case == "normal_package":
                    assert result["start"], result
                    assert (await call("generate_image", STILL))["ids"] == [STILL_ID]
                    await call("wait_generation", {"ids": [STILL_ID]})
                    result = await call("animate_image", {**motion, "id": PLACED["shape_id"]})
            priced = prices.await_count
        events = store.list_usage_events(run_id=adapter.run.run_id)
        usage = sorted([[event["tool"], event["status"], event["amount_usd"]] for event in events])
        relay_order = [action for action, _args in relays]
        report = {"case": case, "lang": lang, "primary_cap": guard.user_count,
                  "guard_used": dict(guard.used), "pricing_calls": priced,
                  "confirmation_count": len(cards), "standalone_approval_count": asks.await_count,
                  "relays": relay_order, "usage": usage, "result": result}
        if case == "unsupported":
            assert guard.user_count == 1 and result["status"] == "refused" and result["submitted"] is False
            assert not cards and not relays and not usage and not asks.await_count
        elif case == "normal_package":
            assert guard.user_count == 1 and guard.used == {"": 1}
            assert [len(card) for card in cards] == [2] and not asks.await_count
            assert result["submitted"] is True and relay_order == ["generate_image", "wait_generation", "animate_image"]
            assert usage == [["animate_image", "done", 0.08], ["generate_image", "done", 0.04]]
            assert {key: relays[-1][1][key] for key in ANIMATION} == ANIMATION
            assert relays[-1][1]["_approved_source"] == PLACED
        else:
            assert result["submitted"] is True and relay_order == ["animate_image"]
            assert not cards and not usage and not priced and asks.await_count == 1
            assert "_approved_source" not in relays[0][1]
            assert "_animation_constraints" not in relays[0][1]
        return report
    finally:
        adapter.close("done")
        paid_guard.end_turn(turn.chat_id)
        mcp._MCP_IMAGE_RUN.reset(run_context)
        BOT_CHAT_ID.reset(chat_context)


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expect", choices=("baseline", "fixed"), required=True)
    expectation = parser.parse_args().expect
    catalog = json.loads(Path("tests/fixtures/wavespeed_catalog_subset.json").read_text())
    registered = {row["id"] for row in wavespeed.load_config()["features"]["image_to_video"]["models"]}
    assert registered <= set(catalog)
    assert canvas.quote_route("generate_image", STILL, catalog=catalog)[0]
    assert canvas.quote_route("animate_image", ANIMATION, catalog=catalog)[0]
    assert not canvas.quote_route("animate_image", {**ANIMATION, "refs": ["shape:extra-design-reference"]},
                                  catalog=catalog)[0]
    _legacy_model, legacy_inputs = canvas.quote_route("animate_image", {"id": PLACED["shape_id"], "prompt": "Move"},
                                                      catalog=catalog)
    assert legacy_inputs["duration"] == 3 and legacy_inputs["image"] == legacy_inputs["last_image"]
    rev = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    print(json.dumps({"rev": rev, "snapshot_models": len(catalog), "registered_animation_models": len(registered),
                      "snapshot_registered_coverage": len(registered & set(catalog)), "standalone_default_duration": 3}))
    for case, lang in (("unsupported", "zh"), ("unsupported", "en"),
                       ("normal_package", "en"), ("standalone", "en")):
        report = await run_case(case, lang, catalog)
        print(json.dumps(report, ensure_ascii=False))
        if case == "unsupported":
            if expectation == "fixed":
                assert report["pricing_calls"] == 0 and report["result"]["error"] == EXPECTED[lang], report
            else:
                assert report["pricing_calls"] == 1 and report["result"]["error"] == (
                    "A quote with source_step requires a price for every row."), report


if __name__ == "__main__":
    asyncio.run(main())
