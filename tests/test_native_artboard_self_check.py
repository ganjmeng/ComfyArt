"""Accept only persisted PNG export receipts backed by an editable live artboard."""

import json

import pytest

from ComfyArt.bot import local_llm
from ComfyArt.bot.self_check import check
from test_agent_budget_391 import Rig, calls, card, reply, stop_of
from test_self_check_383 import gen_blocks

GOAL = "请只做一张静态左右等分翻新对照终稿。"
FRAME = "shape:comparison"
TOOL = "export_artboard"
REQUEST = {"id": FRAME, "width": 2048, "height": 1152}
RECEIPT = {
    **REQUEST,
    "status": "done",
    "format": "png",
    "sha256": "a" * 64,
    "url": "/api/view?filename=final.png&subfolder=comfyart&type=input",
}


def export_blocks(receipt=RECEIPT, *, request=REQUEST, call="export-one", result_status="success"):
    return [
        {"type": "tool_use", "name": TOOL, "id": call, "input": request},
        {"type": "tool_result", "name": TOOL, "id": call, "status": result_status, "text": json.dumps(receipt)},
    ]


@pytest.mark.parametrize("canvas", ["frame", "missing", "image", "resized", "unavailable"])
async def test_native_export_verifies_the_live_frame_without_requesting_a_paid_retry(monkeypatch, canvas):
    def mcp(name, args, _index):
        if name == TOOL:
            assert args == REQUEST
            return json.dumps(RECEIPT)
        if name == "get_canvas":
            if canvas == "unavailable":
                return json.dumps({"error": "canvas read unavailable"})
            shape = {**REQUEST, "type": "image" if canvas == "image" else "frame"}
            if canvas == "resized":
                shape["width"] = 2038
            return json.dumps({"shapes": [] if canvas == "missing" else [shape]})
        pytest.fail(f"Unexpected tool call: {name}")

    def script(_messages, index):
        steps = (calls((TOOL, REQUEST)), reply("终稿已导出。"))
        assert index < len(steps), "native export check must not request another LLM step"
        return steps[index]

    rig = Rig(monkeypatch, script, mcp=mcp)
    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL})
    result, events = await rig.send(GOAL)
    assert rig.n == 2 and not rig.paid_mcp()
    assert len([action for action, _ in rig.mcp if action == TOOL]) == 1
    assert len([action for action, _ in rig.mcp if action == "get_canvas"]) == 2
    summary = result.run["self_check"]
    live = canvas == "frame"
    assert summary["expected"] == summary["exported_artboards"] == 1
    assert summary["generated"] == 0
    assert summary["self_check"] == ("pass" if live else "fail")
    assert summary["placed"] == int(live)
    assert summary["placed_ids"] == ([FRAME] if live else [])
    assert stop_of(result)["code"] == ("done" if live else "stuck:self_check_failed")
    if live:
        assert card(events)["copy"]["zh"]["body"] == "已导出 1 张画板。"
        assert card(events)["copy"]["en"]["body"] == "Exported 1 artboard."


@pytest.mark.parametrize("edit", [
    {"id": "shape:another"}, {"width": 1920}, {"width": 2048.0}, {"height": False},
    {"status": "processing"}, {"format": "jpeg"}, {"sha256": ""}, {"sha256": "A" * 64},
    {"url": "https://attacker.example/api/view?filename=final.png&subfolder=comfyart&type=input"},
    {"url": "/api/other?filename=final.png&subfolder=comfyart&type=input"},
    {"url": "/api/view?filename=..%2Ffinal.png&subfolder=comfyart&type=input"},
    {"url": "/api/view?filename=final.jpg&subfolder=comfyart&type=input"},
    {"url": "/api/view?filename=final.png&subfolder=comfyart&type=output"},
    {"url": "/api/view?filename=final.png&subfolder=elsewhere&type=input"},
    {"url": "/api/view?filename=final.png&subfolder=comfyart&type=input&type=output"},
])
def test_rejects_unmatched_or_noncanonical_png_receipts(edit):
    sc = check(GOAL, export_blocks({**RECEIPT, **edit}), canvas_artboards={FRAME: (2048, 1152)})
    assert sc.from_native_export and sc.exported_artboards == sc.generated == sc.placed == 0
    assert sc.missing == 1 and not sc.passed


def test_requires_a_matching_use_and_deduplicates_each_frame():
    no_use = export_blocks()[1:]
    sc = check(GOAL, no_use, canvas_artboards={FRAME: (2048, 1152)})
    assert sc.exported_artboards == sc.generated == sc.placed == 0
    again = export_blocks(call="new-export")
    sc = check("请做两张图。", export_blocks() + again, canvas_artboards={FRAME: (2048, 1152)})
    assert sc.exported_artboards == sc.placed == sc.missing == 1
    assert sc.generated == 0
    assert sc.placed_ids == [FRAME]


def test_late_receipt_cannot_replace_a_later_failed_export():
    old = export_blocks()
    latest = export_blocks(call="new-export", result_status="error")
    sc = check(GOAL, [old[0], *latest, old[1]], canvas_artboards={FRAME: (2048, 1152)})
    assert sc.exported_artboards == sc.generated == sc.placed == 0
    sc = check(GOAL, [*old, *latest], canvas_artboards={FRAME: (2048, 1152)})
    assert sc.exported_artboards == sc.generated == sc.placed == 0


@pytest.mark.parametrize("frame_map", [None, {}, {FRAME: (2048, 1153)}])
def test_file_receipt_needs_a_live_frame_with_same_size(frame_map):
    sc = check(GOAL, export_blocks(), canvas_ids={FRAME}, canvas_artboards=frame_map)
    assert sc.exported_artboards == 1 and sc.generated == sc.placed == 0 and sc.missing == 1
    assert sc.canvas_checked is (frame_map is not None) and not sc.passed


def test_frames_and_cropped_clones_are_not_native_exports():
    blocks = [
        {"type": "tool_result", "name": "create_frame", "status": "success", "text": json.dumps({"id": FRAME})},
        {"type": "tool_result", "name": "place_image", "status": "success",
         "text": json.dumps({**RECEIPT, "id": "shape:intermediate-crop"})},
    ]
    sc = check(GOAL, blocks, canvas_ids={FRAME, "shape:intermediate-crop"}, canvas_artboards={FRAME: (2048, 1152)})
    assert not sc.from_native_export and sc.generated == sc.placed == 0 and not sc.passed


def test_png_export_cannot_satisfy_a_separate_paid_stage():
    paid_quote = [{"type": "tool_use", "name": "quote_plan", "input": {"steps": [
        {"tool": "generate_image", "arguments": {"count": 1}},
    ]}}]
    sc = check(GOAL, paid_quote + export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert not sc.from_native_export and sc.generated == sc.placed == 0 and not sc.passed
    sc = check(GOAL, gen_blocks(1) + export_blocks(), canvas_ids={FRAME}, canvas_artboards={FRAME: (2048, 1152)})
    assert not sc.from_native_export and sc.generated == 1 and sc.placed == 0 and not sc.passed
    sc = check(GOAL, gen_blocks(1) + export_blocks(), canvas_ids={"shape:0-0"})
    assert not sc.from_native_export and sc.generated == sc.placed == 1 and sc.passed
