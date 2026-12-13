"""Accept only persisted PNG export receipts backed by an editable live artboard."""

import json
from hashlib import sha256

import folder_paths
import pytest
from PIL import Image

from ComfyArt.bot import agent_loop, local_llm
from ComfyArt.bot.self_check import ArtboardState, TextReplacement, check, missing_note
from test_agent_budget_391 import Rig, calls, card, reply, stop_of
from test_self_check_383 import EXTERNAL_PLANNING, gen_blocks

GOAL = "请做一张静态左右等分翻新对照终稿，并导出 1× PNG。"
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


CURRENT_REVISION = "b" * 64
CURRENT_RECEIPT = {**RECEIPT, "content_revision": CURRENT_REVISION}
REVIEW_BINDING = {"ask_id": "confirmed-review", "question_id": "direction"}


@pytest.fixture
def saved_export_png(tmp_path, monkeypatch):
    directory = tmp_path / "comfyart"
    directory.mkdir()
    monkeypatch.setattr(folder_paths, "get_directory_by_type", lambda kind: str(tmp_path) if kind == "input" else None)

    async def read_inline(fn, *args):
        return fn(*args)

    monkeypatch.setattr(agent_loop, "to_thread", read_inline, raising=False)

    def save(name="final.png", color="#A49E99"):
        path = directory / name
        Image.new("RGB", (REQUEST["width"], REQUEST["height"]), color).save(path)
        return path, {**CURRENT_RECEIPT, "sha256": sha256(path.read_bytes()).hexdigest(),
                      "url": f"/api/view?filename={name}&subfolder=comfyart&type=input"}

    return save


def live_artboard(shape=None):
    shape = shape or {**REQUEST, "type": "frame"}
    revisions = {shape["id"]: {
        "width": shape["width"], "height": shape["height"], "content_revision": CURRENT_REVISION,
    }} if shape["type"] == "frame" else {}
    return {"shapes": [shape], "export_revisions": revisions}

def export_blocks(receipt=RECEIPT, *, request=REQUEST, call="export-one", result_status="success"):
    return [
        {"type": "tool_use", "name": TOOL, "id": call, "input": request},
        {"type": "tool_result", "name": TOOL, "id": call, "status": result_status, "text": json.dumps(receipt)},
    ]


@pytest.mark.parametrize("canvas", ["frame", "missing", "image", "resized", "unavailable", "dimensions-only"])
async def test_native_export_verifies_the_live_frame_without_requesting_a_paid_retry(monkeypatch, canvas):
    def mcp(name, args, _index):
        if name == TOOL:
            assert args == REQUEST
            return json.dumps(CURRENT_RECEIPT)
        if name == "get_canvas":
            if canvas == "unavailable":
                return json.dumps({"error": "canvas read unavailable"})
            shape = {**REQUEST, "type": "image" if canvas == "image" else "frame"}
            if canvas == "resized":
                shape["width"] = 2038
            if canvas == "missing":
                return json.dumps({"shapes": [], "export_revisions": {}})
            if canvas == "dimensions-only":
                return json.dumps({"shapes": [shape]})
            return json.dumps(live_artboard(shape))
        pytest.fail(f"Unexpected tool call: {name}")

    def script(_messages, index):
        export_step = calls((TOOL, REQUEST))
        export_step["choices"][0]["message"]["content"] = "正在导出终稿。"
        steps = (export_step, reply("终稿已导出。"))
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
    expected_copy = ["正在导出终稿。", "终稿已导出。"] if live else ["正在导出终稿。"]
    assert [event.text for event in events if event.t == "delta"] == expected_copy
    export, = (event for event in events if event.t == "tool_result" and event.name == TOOL)
    assert json.loads(export.text) == CURRENT_RECEIPT
    if canvas in ("unavailable", "dimensions-only"):
        assert "当前画板修订" in card(events)["copy"]["zh"]["body"]
    if live:
        assert card(events)["copy"]["zh"]["body"] == "已导出 1 张画板。"
        assert card(events)["copy"]["en"]["body"] == "Exported 1 artboard."


@pytest.mark.parametrize("edit", [
    {"id": "shape:another"}, {"width": 1920}, {"width": 2048.0}, {"height": False},
    {"status": "processing"}, {"format": "jpeg"}, {"sha256": ""}, {"sha256": "A" * 64},
    {"content_revision": "malformed"},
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
    sc = check("请导出两张画板。", export_blocks() + again, canvas_artboards={FRAME: (2048, 1152)})
    assert sc.exported_artboards == sc.placed == sc.missing == 1
    assert sc.generated == 0
    assert sc.placed_ids == [FRAME]


@pytest.mark.parametrize("prompt", [
    "Export only the approved artboard as PNG.",
    "Deliver only the approved artboard as PNG.",
    "Deliver only the approved artboard.",
    "Only export the approved artboard as PNG.",
    "请只导出审核通过的画板。",
    "只交付获选画板。",
    "請只導出審核通過的畫板。",
    "只交付獲選畫板。",
])
def test_approved_artboard_requires_a_successful_bound_export(prompt):
    live = {FRAME: ArtboardState((2048, 1152), CURRENT_REVISION)}
    request = {**REQUEST, "reviewed_artboard": REVIEW_BINDING}
    ordinary = export_blocks(CURRENT_RECEIPT, call="ordinary")
    denied = export_blocks(CURRENT_RECEIPT, request=request, call="denied", result_status="error")
    forged = export_blocks({**CURRENT_RECEIPT, "reviewed_artboard": REVIEW_BINDING}, call="forged")
    sc = check(prompt, [*ordinary, *denied, *forged], canvas_export_revisions=live)
    assert sc.from_native_export and sc.exported_artboards == sc.placed == 0
    assert not sc.passed

    bound = export_blocks(CURRENT_RECEIPT, request=request, call="approved")
    # Preparing an ordinary preview after delivery cannot overwrite the approved receipt.
    sc = check(prompt, [*ordinary, *denied, *bound, *forged], canvas_export_revisions=live)
    assert sc.passed and sc.placed_ids == [FRAME]


@pytest.mark.parametrize(("field", "value"), [
    ("ask_id", ""), ("question_id", None), ("extra", "x"),
])
def test_approved_artboard_checks_binding_shape_and_current_receipt(field, value):
    live = {FRAME: ArtboardState((2048, 1152), CURRENT_REVISION)}
    prompt = "Export the approved artboard as PNG."
    invalid = {**REQUEST, "reviewed_artboard": {**REVIEW_BINDING, field: value}}
    assert not check(prompt, export_blocks(CURRENT_RECEIPT, request=invalid), canvas_export_revisions=live).passed
    request = {**REQUEST, "reviewed_artboard": REVIEW_BINDING}
    assert not check(prompt, export_blocks(RECEIPT, request=request), canvas_artboards={FRAME: (2048, 1152)}).passed


def test_approved_delivery_counts_its_targets_without_counting_an_ordinary_preview():
    live = {FRAME: ArtboardState((2048, 1152), CURRENT_REVISION)}
    request = {**REQUEST, "reviewed_artboard": REVIEW_BINDING}
    blocks = export_blocks(CURRENT_RECEIPT, request=request)
    result = check("Deliver all three approved carrier artboards.", blocks, canvas_export_revisions=live)
    assert result.goal.count == 3 and result.placed == 1 and result.missing == 2


@pytest.mark.parametrize("prompt", [
    "Use the approved artboard as reference, then export the comparison artboard as PNG.",
    "Export the comparison artboard as PNG. Do not deliver the approved artboard as PNG.",
])
def test_reference_or_negative_review_wording_keeps_ordinary_exports(prompt):
    live = {FRAME: ArtboardState((2048, 1152), CURRENT_REVISION)}
    assert check(prompt, export_blocks(CURRENT_RECEIPT), canvas_export_revisions=live).passed


@pytest.mark.parametrize("prompt", [
    "Generate one new image. Export the approved artboard as a 2048×1152 1× PNG.",
    "Export the approved artboard as a 2048×1152 1× PNG. Generate one new image.",
    "Generate one new image and export the approved artboard as a 2048×1152 1× PNG.",
    "请生成一张新图，并导出获选画板的 2048×1152 1× PNG。",
])
@pytest.mark.parametrize("approved", [False, True])
def test_generation_and_approved_delivery_require_distinct_evidence(prompt, approved):
    live = {FRAME: ArtboardState((2048, 1152), CURRENT_REVISION)}
    request = {**REQUEST, **({"reviewed_artboard": REVIEW_BINDING} if approved else {})}
    blocks = gen_blocks(1) + export_blocks(CURRENT_RECEIPT, request=request)
    result = check(prompt, blocks, canvas_export_revisions=live)
    assert not result.from_native_export and result.goal.count == result.generated == result.placed == 1
    assert result.passed is approved
    assert result.to_dict()["approved_export"]["placed_ids"] == ([FRAME] if approved else [])


@pytest.mark.parametrize("prompt", [
    "Deliver two approved artboards as 2048×1152 1× PNGs. Generate one separate hero image.",
    "交付两张获批画板 2048×1152 1× PNG。另生成一张独立封面图。",
    "交付兩張獲批畫板 2048×1152 1× PNG。另生成一張獨立封面圖。",
])
@pytest.mark.parametrize("generated", [0, 1])
def test_mixed_delivery_keeps_export_and_generation_quantities_separate(prompt, generated):
    second = {**REQUEST, "id": "shape:second"}
    live = {frame: ArtboardState((2048, 1152), CURRENT_REVISION) for frame in (FRAME, second["id"])}
    approved = export_blocks(CURRENT_RECEIPT, request={**REQUEST, "reviewed_artboard": REVIEW_BINDING})
    second_binding = {**REVIEW_BINDING, "question_id": "second"}
    both = [*approved, *export_blocks({**CURRENT_RECEIPT, **second},
                                      request={**second, "reviewed_artboard": second_binding}, call="second")]
    generation = gen_blocks(generated) if generated else []
    partial = check(prompt, generation + approved, canvas_export_revisions=live)
    result = check(prompt, generation + both, canvas_export_revisions=live)
    assert not partial.passed and partial.to_dict()["approved_export"]["missing"] == 1
    assert result.goal.count == 1 and result.placed == generated
    assert result.to_dict()["approved_export"]["expected"] == result.to_dict()["approved_export"]["placed"] == 2
    assert result.passed is bool(generated)


@pytest.mark.parametrize("prompt", [
    "Generate one new image using the approved artboard as reference.",
    "Generate one new image. Use the text “Export the approved artboard” as the title.",
])
def test_approved_reference_or_quoted_instruction_does_not_add_a_delivery(prompt):
    result = check(prompt, gen_blocks(1))
    assert result.passed and "approved_export" not in result.to_dict()


@pytest.mark.parametrize("approved", [False, True])
async def test_mixed_delivery_checks_generated_canvas_and_approved_revision_separately(monkeypatch, approved):
    generated = "shape:generated"
    request = {**REQUEST, **({"reviewed_artboard": REVIEW_BINDING} if approved else {})}

    def mcp(name, args, _index):
        if name == "generate_image":
            return json.dumps({"status": "submitted", "ids": ["job"]})
        if name == "wait_generation":
            return json.dumps({"results": [{"id": "job", "status": "done", "shapes": [{"id": generated}]}]})
        if name == TOOL:
            assert args == request
            return json.dumps(CURRENT_RECEIPT)
        assert name == "get_canvas"
        if args:
            assert args == {"export_revisions_for": [FRAME]}
            return json.dumps(live_artboard())
        return json.dumps({"shapes": [{"id": generated, "type": "image"}]})

    closing = "Both deliveries are ready."
    rig = Rig(monkeypatch, [
        calls(("generate_image", {"prompt": "product portrait", "model": "m"})),
        calls(("wait_generation", {"ids": ["job"]})),
        calls((TOOL, request)), reply(closing),
    ], mcp=mcp, prices={"generate_image": 0.01})
    result, events = await rig.send("Generate one new image. Export the approved artboard as a PNG.")
    assert stop_of(result)["code"] == ("done" if approved else "stuck:self_check_failed")
    assert result.run["self_check"]["placed_ids"] == [generated]
    assert result.run["self_check"]["approved_export"]["placed_ids"] == ([FRAME] if approved else [])
    assert any(event.t == "delta" and event.text == closing for event in events) is approved
    assert [name for name, _ in rig.mcp].count("generate_image") == 1
    assert [name for name, _ in rig.mcp].count(TOOL) == 1


@pytest.mark.parametrize("protected", [False, True])
async def test_approved_delivery_withholds_closing_copy_for_an_ordinary_export(monkeypatch, protected):
    request = {**REQUEST, **({"reviewed_artboard": REVIEW_BINDING} if protected else {})}

    def mcp(name, args, _index):
        if name == TOOL:
            assert args == request
            return json.dumps(CURRENT_RECEIPT)
        assert name == "get_canvas"
        return json.dumps(live_artboard())

    finished = "Your approved artboard is ready."
    rig = Rig(monkeypatch, [calls((TOOL, request)), reply(finished)], mcp=mcp)
    result, events = await rig.send("Deliver only the approved artboard as PNG.")
    assert stop_of(result)["code"] == ("done" if protected else "stuck:self_check_failed")
    assert result.run["self_check"]["placed"] == int(protected)
    assert any(event.t == "delta" and event.text == finished for event in events) == protected
    assert len([name for name, _ in rig.mcp if name == TOOL]) == 1
    assert not rig.paid_mcp()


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


@pytest.mark.parametrize("live_revision", ["b" * 64, "c" * 64, None])
def test_same_dimensions_cannot_replace_the_live_content_revision(live_revision):
    saved = {**RECEIPT, "content_revision": "b" * 64}
    state = {FRAME: ArtboardState((2048, 1152), live_revision)} if live_revision else None
    result = check(GOAL, export_blocks(saved), canvas_artboards={FRAME: (2048, 1152)},
                   canvas_export_revisions=state)
    assert result.exported_artboards == 1
    assert result.passed is (live_revision == saved["content_revision"])
    assert result.stale_export_ids == ([FRAME] if live_revision == "c" * 64 else [])


def test_a_version_capable_canvas_requires_a_fresh_export_for_a_legacy_receipt():
    canvas = {FRAME: (2048, 1152)}
    assert check(GOAL, export_blocks(), canvas_artboards=canvas).passed
    current = check(GOAL, export_blocks(), canvas_artboards=canvas, canvas_export_revisions={})
    assert current.exported_artboards == 1 and current.placed == 0 and current.missing == 1


async def test_resumed_legacy_png_requires_current_artboard_revision(monkeypatch, saved_export_png):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    store = SqliteRunStore()
    shape = {**REQUEST, "type": "frame"}
    revision = "b" * 64
    current = {"shapes": [shape], "export_revisions": {FRAME: {
        "width": REQUEST["width"], "height": REQUEST["height"], "content_revision": revision,
    }}}

    paused = Rig(monkeypatch, [calls((TOOL, REQUEST)), reply("终稿已导出。")], store=store,
                 mcp=lambda name, _args, _i: json.dumps(
                     RECEIPT if name == TOOL else {"error": "canvas unavailable"}))
    original, _ = await paused.send(GOAL)
    run_id = original.run["run_id"]
    assert stop_of(original)["code"] == "stuck:self_check_failed"
    blocks = store.get_run(run_id)["state"]["blocks"]
    assert any(b["type"] == "tool_result" and b["name"] == TOOL and json.loads(b["text"]) == RECEIPT
               for b in blocks)

    dimension_only = Rig(monkeypatch, [reply("旧 PNG 可以交付。")], store=store,
                         mcp=lambda _name, _args, _i: json.dumps({"shapes": [shape]}))
    unverified, events = await dimension_only.send("继续核对原画板。", resume=run_id)
    assert unverified.run["run_id"] == run_id
    assert stop_of(unverified)["code"] == "stuck:self_check_failed"
    assert unverified.run["self_check"]["exported_artboards"] == 1
    assert unverified.run["self_check"]["placed"] == 0
    assert "当前画板修订" in card(events)["copy"]["zh"]["body"]
    assert not [event for event in events if event.t == "delta"]
    assert all(name == "get_canvas" for name, _args in dimension_only.mcp)

    healthy = Rig(monkeypatch, [reply("旧 PNG 可以交付。")], store=store,
                  mcp=lambda _name, _args, _i: json.dumps(current))
    requires_export, events = await healthy.send("继续核对原画板。", resume=run_id)
    assert stop_of(requires_export)["code"] == "stuck:self_check_failed"
    assert requires_export.run["self_check"]["placed"] == 0
    assert "从当前画板重新导出" in card(events)["copy"]["zh"]["body"]
    assert not [event for event in events if event.t == "delta"]

    _, fresh = saved_export_png()
    reexport = Rig(monkeypatch, [calls((TOOL, REQUEST)), reply("已导出当前画板。")], store=store,
                   mcp=lambda name, _args, _i: json.dumps(fresh if name == TOOL else current))
    completed, events = await reexport.send("从当前画板重新导出。", resume=run_id)
    assert completed.run["run_id"] == run_id and stop_of(completed)["code"] == "done"
    assert completed.run["self_check"]["placed_ids"] == [FRAME]
    assert not reexport.paid_mcp()
    assert reexport.mcp.count((TOOL, REQUEST)) == 1
    assert [event.text for event in events if event.t == "delta"] == ["已导出当前画板。"]


@pytest.mark.parametrize("saved", ["retained", "removed", "replaced"])
async def test_resumed_current_png_revalidates_saved_export(monkeypatch, saved_export_png, saved):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    store = SqliteRunStore()
    path, original_receipt = saved_export_png()
    paused = Rig(monkeypatch, [calls((TOOL, REQUEST)), reply("终稿已导出。")], store=store,
                 mcp=lambda name, _args, _i: json.dumps(
                     original_receipt if name == TOOL else {"error": "canvas unavailable"}))
    original, events = await paused.send(GOAL)
    run_id = original.run["run_id"]
    assert stop_of(original)["code"] == "stuck:self_check_failed"
    assert "当前画板修订" in card(events)["copy"]["zh"]["body"]
    assert not [event for event in events if event.t == "delta"]

    if saved == "removed":
        path.unlink()
    elif saved == "replaced":
        _, replacement = saved_export_png(color="#222344")
        assert replacement["sha256"] != original_receipt["sha256"]
    resumed = Rig(monkeypatch, [reply("已核实当前画板的 PNG。")], store=store,
                  mcp=lambda _name, _args, _i: json.dumps(live_artboard()))
    result, events = await resumed.send("继续核对。", resume=run_id)
    assert result.run["run_id"] == run_id
    assert resumed.mcp == [("get_canvas", {"export_revisions_for": [FRAME]})] * 2
    assert not resumed.paid_mcp()
    if saved == "retained":
        assert stop_of(result)["code"] == "done"
        assert result.run["self_check"]["placed_ids"] == [FRAME]
        assert [event.text for event in events if event.t == "delta"] == ["已核实当前画板的 PNG。"]
        return

    assert stop_of(result)["code"] == "stuck:self_check_failed"
    assert result.run["self_check"]["placed_ids"] == []
    assert result.run["self_check"]["unavailable_export_ids"] == [FRAME]
    assert "已保存的 PNG 缺失或内容已变" in card(events)["copy"]["zh"]["body"]
    assert not [event for event in events if event.t == "delta"]
    assert any(b["type"] == "tool_result" and b["name"] == TOOL and json.loads(b["text"]) == original_receipt
               for b in store.get_run(run_id)["state"]["blocks"])

    _, fresh = saved_export_png(name="new.png")
    reexport = Rig(monkeypatch, [calls((TOOL, REQUEST)), reply("已重新导出当前画板。")], store=store,
                   mcp=lambda name, _args, _i: json.dumps(fresh if name == TOOL else live_artboard()))
    completed, _ = await reexport.send("从当前画板重新导出。", resume=run_id)
    assert completed.run["run_id"] == run_id and stop_of(completed)["code"] == "done"
    assert completed.run["self_check"]["placed_ids"] == [FRAME]
    assert reexport.mcp.count((TOOL, REQUEST)) == 1 and not reexport.paid_mcp()


async def test_content_changed_between_checks_requires_a_new_export(monkeypatch):
    reads = 0
    original_revision = "b" * 64

    def mcp(name, args, _index):
        nonlocal reads
        if name == TOOL:
            return json.dumps({**RECEIPT, "content_revision": original_revision})
        if name == "get_canvas":
            assert args == {"export_revisions_for": [FRAME]}
            reads += 1
            state = {"width": 2048, "height": 1152,
                     "content_revision": original_revision if reads == 1 else "c" * 64}
            return json.dumps({"shapes": [], "export_revisions": {FRAME: state}})
        pytest.fail(f"Unexpected tool call: {name}")

    rig = Rig(monkeypatch, [calls((TOOL, REQUEST)), reply("终稿已导出。")], mcp=mcp)
    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL})
    result, events = await rig.send(GOAL)
    assert reads == 2 and not rig.paid_mcp()
    assert stop_of(result)["code"] == "stuck:self_check_failed"
    assert result.run["self_check"]["stale_export_ids"] == [FRAME]
    assert "请重新导出已修改的画板" in card(events)["copy"]["zh"]["body"]
    assert not [event for event in events if event.t == "delta"]


TEXT_ID = "shape:caption"
NEW_TEXT = "铝镁合金声学外壳"
EDIT_PROMPT = f"请把 SONA 画板 {FRAME} 内的可编辑文字 {TEXT_ID} 从「旧文字」改成「{NEW_TEXT}」。"


@pytest.mark.parametrize(("edit", "literal", "frame_id"), [
    (EDIT_PROMPT, NEW_TEXT, FRAME),
    (f"请将文字图层 {TEXT_ID} 从「生成图片」改为「2× JPG，390×844」。", "2× JPG，390×844", None),
    (f"Change editable text shape {TEXT_ID} from 'Old.' to 'Generate a 2× JPG, 390×844.'", "Generate a 2× JPG, 390×844.", None),
    (f"Keep the product's outline. Replace text shape {TEXT_ID} 'Old' with 'New.'", "New.", None),
])
def test_explicit_text_replacement_is_separate_from_native_png_acceptance(edit, literal, frame_id):
    prompt = edit + "\nExport artboard shape:comparison as a 1× PNG."
    canvas = {FRAME: (2048, 1152)}
    pending = check(prompt, export_blocks(), canvas_artboards=canvas)
    assert pending.text_replacements == {TEXT_ID: TextReplacement(literal, frame_id)}
    assert not pending.passed and pending.missing == 0 and pending.exported_artboards == pending.placed == 1
    assert pending.to_dict()["unverified_text_ids"] == [TEXT_ID]
    assert "未核实指定的文字修改" in missing_note(pending, "zh")
    assert "could not be verified" in missing_note(pending, "en")
    verified = check(prompt, export_blocks(), canvas_artboards=canvas, verified_text_ids={TEXT_ID})
    assert verified.passed and verified.unverified_text_ids == []


@pytest.mark.parametrize("prefix", [
    f"不要把可编辑文字 {TEXT_ID} 从「旧」改成「新」。",
    f"Do not change editable text shape {TEXT_ID} from ‘Old’ to ‘New’.",
    f"保留参考说明『背景保持。把可编辑文字 {TEXT_ID} 从「旧」改成「新」』。",
    f"Keep the printed example “Before. Change text shape {TEXT_ID} from 'Old' to 'New.'”",
    f"请把可编辑文字 {TEXT_ID} 留在原处。另打印「改成新字」。",
])
def test_reference_or_negative_text_instructions_do_not_add_a_replacement_requirement(prefix):
    actual = check(prefix + "\nExport artboard shape:comparison as a 1× PNG.",
                   export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert actual.passed and not actual.text_replacements


def test_missing_png_and_unverified_text_are_both_reported():
    result = check(EDIT_PROMPT + "请导出画板。", [])
    assert result.missing == 1 and result.unverified_text_ids == [TEXT_ID]
    assert "仍缺 1 张" in missing_note(result, "zh") and "未核实指定的文字修改" in missing_note(result, "zh")


@pytest.mark.parametrize("case", ["rejected", "export-only", "retry", "already-current", "wrong-frame"])
async def test_joint_native_edit_and_export_uses_one_current_canvas_read(monkeypatch, case):
    second = {**REQUEST, "id": "shape:second"}
    edit = {"id": TEXT_ID, "text": NEW_TEXT}
    verification = {"id": TEXT_ID, "text": NEW_TEXT, "frame_id": FRAME}
    mixed = {"updates": [edit, {"id": "shape:photo", "text": "unsupported"}]}
    valid = {"updates": [edit]}
    prompt = (EDIT_PROMPT if case != "export-only" else "") + (
        f"请导出画板 {FRAME} 和画板 {second['id']} 为 1× PNG。禁止生成媒体。"
    )
    closing = "文字已改，已导出两张画板。"
    steps = [calls((TOOL, REQUEST)), calls((TOOL, second))]
    if case not in {"already-current", "wrong-frame"}:
        steps.append(calls(("update_shapes", mixed)))
    if case == "retry":
        steps.extend([calls(("update_shapes", valid)), calls((TOOL, REQUEST))])
    steps.append(reply(closing))
    current_text = NEW_TEXT if case in {"already-current", "wrong-frame"} else "旧文字"
    current_frame = second["id"] if case == "wrong-frame" else FRAME
    revisions = {FRAME: "b" * 64, second["id"]: "c" * 64}
    checks = []

    def mcp(name, args, _index):
        nonlocal current_text
        if name == TOOL:
            return json.dumps({**RECEIPT, **args, "content_revision": revisions[args["id"]]})
        if name == "update_shapes":
            if args == mixed:
                return "[tool error] ValueError: editable text shape required"
            assert args == valid
            current_text = NEW_TEXT
            revisions[FRAME] = "d" * 64
            return json.dumps({"updated": [TEXT_ID]})
        if name == "get_canvas":
            checks.append(args)
            states = {request["id"]: {"width": request["width"], "height": request["height"],
                                      "content_revision": revisions[request["id"]]}
                      for request in (REQUEST, second)}
            result = {"shapes": [], "export_revisions": states}
            if args.get("_verify_texts") == [verification]:
                result["verified_text_ids"] = [TEXT_ID] if current_text == NEW_TEXT and current_frame == FRAME else []
            return json.dumps(result)
        pytest.fail(f"Unexpected tool call: {name}")

    rig = Rig(monkeypatch, steps, mcp=mcp)
    result, events = await rig.send(prompt)
    success = case not in {"rejected", "wrong-frame"}
    assert stop_of(result)["code"] == ("done" if success else "stuck:self_check_failed")
    assert not rig.paid_mcp() and rig.n == len(steps)
    assert result.run["self_check"]["placed"] == result.run["self_check"]["exported_artboards"] == 2
    assert result.run["self_check"].get("unverified_text_ids") == (None if success else [TEXT_ID])
    assert [event.text for event in events if event.t == "delta"] == ([closing] if success else [])
    assert len(checks) == 2
    assert all(set(check["export_revisions_for"]) == {FRAME, second["id"]} for check in checks)
    assert all(check.get("_verify_texts") == (None if case == "export-only" else [verification]) for check in checks)


def test_frames_and_cropped_clones_are_not_native_exports():
    blocks = [
        {"type": "tool_result", "name": "create_frame", "status": "success", "text": json.dumps({"id": FRAME})},
        {"type": "tool_result", "name": "place_image", "status": "success",
         "text": json.dumps({**RECEIPT, "id": "shape:intermediate-crop"})},
    ]
    sc = check("请只做一张静态左右等分翻新对照终稿。", blocks,
               canvas_ids={FRAME, "shape:intermediate-crop"}, canvas_artboards={FRAME: (2048, 1152)})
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


@pytest.mark.parametrize("prompt", [
    "导出这张画板",
    "请导出完成的画板为 PNG。",
    "请把这张画板导出PNG",
    "请导出这张画板，不要重新生成。",
    "修改现有文字。完成后导出此画板 1× PNG。不调用图片生成。",
    "把现有文字下移 2 个画板像素。完成后导出当前画板 2048×1152 的 1× PNG。",
    "保持 3 个画板坐标不变。完成后导出此画板 1× PNG。",
    "Export this artboard as a 1× PNG.",
    "Export this 2048 x 1152 artboard as a 1.0× PNG.",
    "Please export this artboard without regenerating it.",
    "Use export_artboard to export this artboard as a 1× PNG. Never generate media.",
    "使用 export_artboard 导出此画板 shape:comparison 的 2048×1152 1× PNG。禁止生成媒体。",
    "Move the existing label down two artboard pixels, then export this artboard as a 1× PNG.",
    '用 {"id":"shape:tUnghV5EJrjIHEI7xn-Nu"} 引用原图。完成后导出画板的 1× PNG。',
    "Keep asset:product2xPNG unchanged, then export this 2048×1152 artboard as a 1× PNG.",
])
def test_explicit_export_uses_its_own_requirement_in_both_languages(prompt):
    sc = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert sc.applies and sc.passed and sc.exported_artboards == 1 and sc.generated == 0
    missing = check(prompt, [])
    assert missing.applies and not missing.passed and missing.from_native_export and missing.missing == 1


@pytest.mark.parametrize("prompt", [
    "把现有文字下移 2 个画板像素。完成后导出三张画板的 1× PNG。",
    "Move the label down two artboard pixels, then export three artboards as 1× PNGs.",
])
def test_measured_offset_does_not_hide_an_explicit_multi_board_export(prompt):
    sc = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert sc.from_native_export and not sc.passed
    assert sc.goal.count == 3 and sc.placed == 1 and sc.missing == 2


@pytest.mark.parametrize("prompt", [
    "Generate one image.",
    "请生成一张新图片，再导出PNG。",
    "Generate one image and export the artboard as a PNG.",
    "禁止生成参考图。使用 export_artboard 导出此画板 shape:comparison 的 1× PNG。然后生成一张新图片。",
    "禁止生成媒体。导出成功后用一句话汇报。",
    "请做一张静态左右等分翻新对照终稿。",
    "Export this artboard as a 2× PNG.",
    "Export this artboard as a 1.5× PNG.",
    "Export this artboard as a PDF.",
    "把画板导出为PDF。",
])
def test_a_prior_artboard_cannot_replace_generation_authoring_or_another_format(prompt):
    sc = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert not sc.from_native_export
    assert not sc.applies or not sc.passed


def test_ordinary_design_can_include_an_export_of_an_artboard_authored_this_run():
    prompt = "请做一张静态左右等分翻新对照终稿。"
    frame = {"type": "tool_result", "name": "create_frame", "status": "success", "text": json.dumps({"id": FRAME})}
    sc = check(prompt, [frame, *export_blocks()], canvas_artboards={FRAME: (2048, 1152)})
    assert sc.applies and sc.passed and sc.from_native_export and sc.generated == 0

    asked_for_generation = check("Generate one image.", [frame, *export_blocks()], canvas_artboards={FRAME: (2048, 1152)})
    assert asked_for_generation.applies and not asked_for_generation.passed and not asked_for_generation.from_native_export


@pytest.mark.parametrize("direction", ["不调用图片生成。", "不得生成图片。", "不重做原图，不生成图片。"])
async def test_selected_native_hero_does_not_restart_after_a_valid_png(monkeypatch, direction):
    def mcp(name, args, _index):
        if name == TOOL:
            return json.dumps(CURRENT_RECEIPT)
        if name == "get_canvas":
            return json.dumps(live_artboard())
        pytest.fail(f"Unexpected tool call: {name}")

    def script(_messages, index):
        assert index < 2, "native delivery must finish without a generation retry"
        return (calls((TOOL, REQUEST)), reply("可编辑首屏已交付。"))[index]

    rig = Rig(monkeypatch, script, mcp=mcp)
    result, events = await rig.send(f"按选定方向交付一张 2048×1152 可编辑画板和 1× PNG。{direction}")
    assert rig.n == 2 and not rig.paid_mcp()
    assert stop_of(result)["code"] == "done"
    assert card(events)["self_check"]["exported_artboards"] == 1


@pytest.mark.parametrize("prompt", [
    "交付一张 1280×720 可编辑画板和 1× PNG。不调用图片生成。",
    "Export the editable artboard at 1280x720 as a 1× PNG.",
    "Use shape:reference7x93b in the design. Export the editable artboard at 1280x720 as a 1× PNG.",
])
def test_wrong_requested_size_is_not_satisfied_by_a_same_size_live_frame_and_receipt(prompt):
    result = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert result.from_native_export and not result.passed
    assert result.exported_artboards == 0 and result.missing == 1


ARCHIVED_EDIT_AND_EXPORT_PROMPT = (
    "用所选外部技能在新画板为野白电台局部复排标题。先用 skill 的 read 读取技能定义，再用同一技能的 read 读取布局附件 layout.json。"
    "调用 get_canvas 读取两个已放在画布上的图片对象及尺寸，识别 1536×2048 原图和 1012×94 夜空补片。"
    "严格依照附件的坐标和参数，依次创建画板，先把整张原图用 place_image 放到画板左上角，再把补片用 place_image 放到指定位置。"
    "两张图片都使用完整归一化裁切 left=0、top=0、right=1、bottom=1。保留两张原图和其余画面。"
    "用 add_text 分别添加附件两条原生文字，参数原样传入。只导出一张 1536×2048 的 1× PNG。"
    "用 export_artboard 导出你创建的画板，再用 get_canvas 的 export_revisions_for 核对该画板。不使用 view_canvas、截图、媒体报价或生成媒体。"
    "验证无误后用一句中文报告交付结果并结束。"
)


@pytest.mark.parametrize("size,verified", [(None, 0), ((1012, 94), 0), ((1536, 2048), 1)])
def test_export_only_case_uses_the_requested_png_instead_of_input_image_count_and_size(size, verified):
    frame = {"type": "tool_result", "name": "create_frame", "status": "success", "text": json.dumps({"id": FRAME})}
    request = {**REQUEST, "width": (size or (1536, 2048))[0], "height": (size or (1536, 2048))[1]}
    revision = "b" * 64
    files = export_blocks({**RECEIPT, **request, "content_revision": revision}, request=request) if size else []
    current = {FRAME: ArtboardState((request["width"], request["height"]), revision)}
    result = check(ARCHIVED_EDIT_AND_EXPORT_PROMPT, [frame, *files], canvas_export_revisions=current)
    assert result.from_native_export
    assert result.goal.count == 1 and result.generated == 0
    assert result.exported_artboards == result.placed == verified
    assert result.missing == 1 - verified and result.passed is bool(verified)


@pytest.mark.parametrize("size", [None, (1664, 2224), (1536, 2048)])
def test_traditional_layout_export_verifies_the_explicit_png_size(size):
    prompt = ("請用已附付費營造畫報原圖，按技能的比例計畫導出一張 1536×2048 的 1× PNG。"
              "保留街屋觀察原圖和獨立的 CC0 參考圖。禁止生成媒體或報價。")
    selected = size or (1536, 2048)
    request = {"id": FRAME, "width": selected[0], "height": selected[1]}
    blocks = export_blocks({**CURRENT_RECEIPT, **request}, request=request) if size else []
    result = check(prompt, blocks, canvas_export_revisions={FRAME: ArtboardState(selected, CURRENT_REVISION)})
    exact = size == (1536, 2048)
    assert result.from_native_export and result.goal.count == 1
    assert result.generated == 0 and result.exported_artboards == result.placed == int(exact)
    assert result.passed is exact


def test_traditional_wait_keeps_an_unanswered_export_pending():
    prompt = "等待我確認後再導出。請導出畫板 shape:comparison 的 1× PNG。"
    waiting = check(prompt, [])
    assert waiting.awaiting_input and not waiting.from_native_export
    answer = {"type": "tool_result", "name": "ask_user", "status": "success",
              "text": json.dumps({"status": "answered", "answers": {"direction": {"selected": ["b"]}}})}
    delivered = check(prompt, [answer, *export_blocks()], canvas_artboards={FRAME: (2048, 1152)})
    assert delivered.from_native_export and delivered.passed


def test_traditional_edit_preserves_quoted_copy_and_opaque_shape_id():
    text_id = "shape:title_2X"
    copy = "臺北 · 大稻埕，請導出兩張畫板"
    prompt = (f"請將畫板 {FRAME} 內的文字圖層 {text_id} 改為「{copy}」。"
              f"請導出畫板 {FRAME} 的一張 1× PNG。")
    canvas = {FRAME: (2048, 1152)}
    pending = check(prompt, export_blocks(), canvas_artboards=canvas)
    verified = check(prompt, export_blocks(), canvas_artboards=canvas, verified_text_ids={text_id})
    assert pending.text_replacements == {text_id: TextReplacement(copy, FRAME)}
    assert pending.goal.count == pending.exported_artboards == 1
    assert not pending.passed and verified.passed


@pytest.mark.parametrize("prompt", [
    "請導出整張畫布為 1× PNG。",
    "請導出全部畫板為 1× PNG。",
    "請依技能的尺寸規格導出畫板為 2× JPG。",
    "按技能的比例計畫，請不要導出畫板。",
    "導出完成後，保留這張畫板。",
    "備註用詞為「本輪，請導出兩張畫板」。",
])
def test_traditional_unsupported_or_negated_exports_do_not_accept_an_ordinary_png(prompt):
    result = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert not result.from_native_export


@pytest.mark.parametrize("continuation", [
    "另生成一张独立封面。",
    "但请生成一张独立封面。",
    "Generate a separate image.",
])
def test_an_affirmative_generation_request_still_vetoes_a_native_export(continuation):
    request = {**REQUEST, "width": 1536, "height": 2048}
    result = check(f"{ARCHIVED_EDIT_AND_EXPORT_PROMPT}{continuation}",
                   export_blocks({**RECEIPT, **request}, request=request),
                   canvas_artboards={FRAME: (1536, 2048)})
    assert not result.from_native_export and result.generated == 0 and not result.passed


def test_export_png_count_beats_reference_counts_but_keeps_an_explicit_batch():
    prompt = "Use five source images at 1012×94. Create an editable composition. Export two 2048×1152 artboards as 1× PNGs."
    result = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert result.from_native_export and result.goal.count == 2 and result.missing == 1


@pytest.mark.parametrize("prompt", [
    "选择两张输入图片，再只导出一张 2048×1152 的 1× PNG。",
    "选中两张画板，只导出一张 2048×1152 的 1× PNG。",
    "Select two input pictures, then export one 2048x1152 1x PNG using the source 1012x94.",
    "Export this artboard as one 2048x1152 1x PNG using the source 1012x94.",
    "Make two image placements from the originals, then export one 2048x1152 1x PNG.",
    "制作两张图片图层，只导出一张 2048×1152 的 1× PNG。",
])
def test_export_sentence_limits_the_delivery_to_a_png_at_the_output_size(prompt):
    canvas = {FRAME: (2048, 1152)}
    assert check(prompt, export_blocks(), canvas_artboards=canvas).passed
    request = {**REQUEST, "width": 1012, "height": 94}
    wrong = check(prompt, export_blocks({**RECEIPT, **request}, request=request),
                  canvas_artboards={FRAME: (1012, 94)})
    assert wrong.from_native_export and wrong.goal.count == wrong.missing == 1


@pytest.mark.parametrize("prompt", [
    "Create two new artboards, then export as 1× PNGs.",
    "选中两张画板，再导出 PNG。",
    "Make two posters, then export as PNGs.",
    "選中兩張畫板，再導出 PNG。",
])
def test_export_without_a_count_still_requires_an_explicit_batch_in_the_layout_request(prompt):
    result = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert result.from_native_export and result.goal.count == 2 and result.missing == 1


@pytest.mark.parametrize("prohibition,more", [
    ("不使用 view_canvas、截图、媒体报价或生成媒体", "，但请生成一张独立封面"),
    ("不使用 view_canvas、截图、媒体报价或生成媒体", "。然后生成一张独立封面"),
    ("不調用 view_canvas、截圖、媒體報價或生成媒體", "，但請生成兩張圖片"),
    ("Do not use screenshots, media quotes, or generate media", ", but generate an image separately"),
])
def test_a_coordinated_negative_does_not_claim_a_later_action_in_the_same_sentence(prohibition, more):
    export = "Export this artboard as a 1× PNG. "
    canvas = {FRAME: (2048, 1152)}
    assert check(export + prohibition, export_blocks(), canvas_artboards=canvas).passed
    assert not check(export + prohibition + more, export_blocks(), canvas_artboards=canvas).from_native_export


def test_a_comma_without_a_list_connector_does_not_negate_a_new_generation_instruction():
    prompt = "Export this artboard. Do not use screenshots, generate a separate image."
    assert not check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)}).from_native_export


def test_separate_named_exports_can_request_two_different_dimensions():
    second = {**REQUEST, "id": "shape:portrait", "width": 1536, "height": 2048}
    prompt = ("Export artboard shape:comparison as a 2048x1152 1x PNG. "
              "Then export artboard shape:portrait as a 1536x2048 1x PNG.")
    blocks = export_blocks() + export_blocks({**RECEIPT, **second}, request=second, call="portrait")
    canvas = {FRAME: (2048, 1152), second["id"]: (1536, 2048)}
    assert check(prompt, blocks, canvas_artboards=canvas).passed
    partial = check(prompt, export_blocks(), canvas_artboards=canvas)
    assert partial.from_native_export and partial.goal.count == 2 and partial.missing == 1


@pytest.mark.parametrize("prompt", [
    "Use the attached JPG photo. Export artboard shape:comparison as a 2048×1152 1× PNG.",
    "Use the 2× input image. Export artboard shape:comparison as a 2048×1152 1× PNG.",
    "Use the source photo at 2×. Export artboard shape:comparison as a 2048×1152 1× PNG.",
    "Export artboard shape:comparison as a 2048×1152 1× PNG using the 2× JPG source at 1012×94.",
    "原图为 2× JPG。请导出画板 shape:comparison 的 2048×1152 1× PNG。",
    "使用 2× JPG 原图作为底层，只导出画板 shape:comparison 的 2048×1152 1× PNG。",
])
def test_explicit_input_format_and_scale_do_not_block_the_png_delivery(prompt):
    result = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert result.from_native_export and result.passed and result.placed_ids == [FRAME]
    wrong = {**REQUEST, "width": 1012, "height": 94}
    mismatch = check(prompt, export_blocks({**RECEIPT, **wrong}, request=wrong),
                     canvas_artboards={FRAME: (1012, 94)})
    assert mismatch.from_native_export and not mismatch.passed and mismatch.missing == 1


@pytest.mark.parametrize("source", [
    "参考图 shape:source 是一张 2× JPG 输入。",
    "參考圖 shape:source 是一張 2× JPG 輸入。",
    "参考文件为一份 2× JPG 输入。",
    "输入文件是一个 2× JPG 素材。",
    "The source photo is a 2× JPG input.",
    "The attached file is an SVG reference.",
])
def test_articles_and_classifiers_describe_the_input_without_masking_the_export(source):
    canvas = {FRAME: (2048, 1152)}
    native_png = check(f"{source} Export artboard {FRAME} as a 2048×1152 1× PNG.",
                       export_blocks(), canvas_artboards=canvas)
    requested_jpg = check(f"{source} Export artboard {FRAME} as a 2× JPG.",
                          export_blocks(), canvas_artboards=canvas)
    additional_jpg = check(f"{source} Export artboard {FRAME} as a 1× PNG. Also export the source as a 2× JPG.",
                           export_blocks(), canvas_artboards=canvas)
    assert native_png.from_native_export and native_png.passed
    assert not requested_jpg.from_native_export and not additional_jpg.from_native_export


@pytest.mark.parametrize("prompt", [
    "Use the attached JPG photo. Export artboard shape:comparison as JPG.",
    "Use the 2× input image. Export artboard shape:comparison as a 2× PNG.",
    "Use the attached JPG photo. Export artboard shape:comparison as PNG and JPG.",
    "Use the attached JPG photo. Export artboard shape:comparison as PNG. Also deliver a JPG.",
    "Export this artboard as PNG and export the original as JPG.",
    "Export this artboard as a PNG using an attached JPEG. Then also export the original at 2×.",
    "保留 2× JPG 原图。导出画板的 1× PNG，另外交付 JPG。",
    "Use the 2× input image. Export this artboard as PNG. Then generate one image.",
    "Export this artboard as PNG. JPEG is also required.",
])
def test_real_additional_format_scale_or_generation_is_not_a_native_only_delivery(prompt):
    result = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert not result.from_native_export


@pytest.mark.parametrize("sizes,verified", [
    ([(2048, 1152), (1536, 2048)], [FRAME, "shape:portrait"]),
    ([(1536, 2048), (2048, 1152)], []),
    ([(2048, 1152), (1012, 94)], [FRAME]),
])
def test_each_explicitly_named_export_verifies_its_own_dimensions(sizes, verified):
    prompt = ("Export artboard shape:comparison as a 2048×1152 1× PNG. "
              "Then export artboard shape:portrait as a 1536×2048 1× PNG.")
    blocks, current = [], {}
    for frame, (width, height) in zip((FRAME, "shape:portrait"), sizes, strict=True):
        request = {"id": frame, "width": width, "height": height}
        revision = "b" * 64
        blocks.extend(export_blocks({**RECEIPT, **request, "content_revision": revision}, request=request, call=frame))
        current[frame] = ArtboardState((width, height), revision)
    result = check(prompt, blocks, canvas_export_revisions=current)
    assert result.from_native_export and result.placed_ids == verified
    assert result.goal.count == 2 and result.missing == 2 - len(verified)
    assert result.passed is (len(verified) == 2)


def test_named_export_sizes_are_not_inferred_positionally_from_a_single_ambiguous_clause():
    prompt = "Export artboards shape:comparison and shape:portrait as 2048×1152 and 1536×2048 1× PNGs."
    portrait = {**REQUEST, "id": "shape:portrait"}
    wide = {**REQUEST, "width": 1536, "height": 2048}
    files = export_blocks({**RECEIPT, **wide}, request=wide) + export_blocks(
        {**RECEIPT, **portrait}, request=portrait, call="portrait")
    result = check(prompt, files, canvas_artboards={FRAME: (1536, 2048), "shape:portrait": (2048, 1152)})
    assert result.from_native_export and result.passed and result.placed_ids == [FRAME, "shape:portrait"]


def test_conflicting_explicit_sizes_for_one_named_artboard_cannot_be_satisfied_by_either_receipt():
    prompt = ("Export artboard shape:comparison as 2048×1152 1× PNG. "
              "Then export artboard shape:comparison as 1536×2048 1× PNG.")
    result = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert result.from_native_export and not result.passed and result.placed_ids == []


def test_canvas_reference_does_not_hide_a_real_non_native_scale():
    prompt = "Use page:design7xmobile. Export this artboard as a 2× PNG."
    result = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152)})
    assert not result.from_native_export


def test_another_same_size_frame_does_not_satisfy_a_named_native_export():
    prompt = ("保留参考 shape:comparison。使用 export_artboard 导出此画板 shape:hero-final 的 "
              "2048×1152 1× PNG。禁止生成媒体。")
    actual = check(prompt, export_blocks(), canvas_artboards={FRAME: (2048, 1152), "shape:hero-final": (2048, 1152)})
    assert actual.from_native_export and not actual.passed and actual.missing == 1


@pytest.mark.parametrize("prompt", [
    "请导出画板 shape:comparison、shape:mobile 的 1× PNG。",
    "请把画板 shape:comparison 和画板 shape:mobile 导出为 1× PNG。",
    "请把画板 shape:comparison 导出并把画板 shape:mobile 导出为 PNG。",
    "Export artboards `shape:comparison` and `shape:mobile` as 1× PNGs.",
    "Export two artboards (shape:comparison and shape:mobile) as 1× PNGs.",
    "Export artboard shape:comparison, then export artboard shape:mobile as a 1× PNG.",
    "保留参考图 shape:other。请导出两张画板 shape:comparison 和 shape:mobile 的 1× PNG。",
    "请把参考画板 shape:other 保留并将画板 shape:comparison 和画板 shape:mobile 导出为 1× PNG。",
])
def test_named_export_list_requires_each_live_frame_even_without_a_count(prompt):
    mobile, other = "shape:mobile", "shape:other"
    canvas = {frame: (2048, 1152) for frame in (FRAME, mobile, other)}

    def receipt_for(frame):
        request = {**REQUEST, "id": frame}
        return export_blocks({**RECEIPT, **request}, request=request, call=frame)

    wrong = check(prompt, export_blocks() + receipt_for(other), canvas_artboards=canvas)
    assert wrong.goal.count == 2 and wrong.exported_artboards == 1
    assert wrong.placed_ids == [FRAME] and wrong.missing == 1 and not wrong.passed

    delivered = export_blocks() + receipt_for(mobile)
    correct = check(prompt, delivered, canvas_artboards=canvas)
    assert correct.passed and correct.exported_artboards == 2
    assert correct.placed_ids == [FRAME, mobile] and correct.generated == 0

    deleted = check(prompt, delivered, canvas_artboards={FRAME: canvas[FRAME], other: canvas[other]})
    assert not deleted.passed and deleted.exported_artboards == 2 and deleted.placed_ids == [FRAME]


@pytest.mark.parametrize("prompt", [
    "Export two artboards starting with artboard shape:required as 1× PNGs.",
    "Export two artboards with artboard shape:required first as 1× PNGs.",
    "Export two artboards, including artboard shape:required, as 1× PNGs.",
    "导出两张画板，其中画板 shape:required，规格 1× PNG。",
])
def test_partially_named_export_requires_the_named_frame_and_the_remaining_count(prompt):
    required = {**REQUEST, "id": "shape:required"}
    other = {**REQUEST, "id": "shape:other"}
    canvas = {frame["id"]: (2048, 1152) for frame in (REQUEST, required, other)}
    unnamed = export_blocks() + export_blocks({**RECEIPT, **other}, request=other, call="other")
    missing = check(prompt, unnamed, canvas_artboards=canvas)
    assert not missing.passed and missing.missing == 1 and missing.placed_ids == [FRAME]

    named = export_blocks({**RECEIPT, **required}, request=required, call="required")
    done = check(prompt, [*unnamed, *named], canvas_artboards=canvas)
    assert done.passed and done.placed_ids == [required["id"], FRAME]


@pytest.mark.parametrize("prompt", [
    "Export two artboards as 1× PNGs using reference artboard shape:reference for visual guidance.",
    "Export two artboards using reference artboard shape:reference as a guide.",
    "Export two artboards based on reference artboard shape:reference as 1× PNGs.",
    "导出两张画板为 1× PNG 并保留参考画板 shape:reference。",
    "导出两张画板并参考画板 shape:reference 的配色，格式为 PNG。",
])
def test_format_and_reference_modifiers_do_not_create_an_export_target(prompt):
    other = {**REQUEST, "id": "shape:other"}
    canvas = {frame["id"]: (2048, 1152) for frame in (REQUEST, other)}
    canvas["shape:reference"] = (2048, 1152)
    sc = check(prompt, export_blocks() + export_blocks({**RECEIPT, **other}, request=other, call="other"),
               canvas_artboards=canvas)
    assert sc.passed and sc.placed_ids == [FRAME, other["id"]]


def test_comma_separated_frames_are_unique_and_do_not_include_reference_clauses():
    prompt = ("Export artboards shape:comparison, shape:mobile, and shape:comparison as 1× PNGs. "
              "Keep reference artboard shape:other untouched.")
    sc = check(prompt, [])
    assert sc.from_native_export and sc.goal.count == 2 and sc.missing == 2


def test_chinese_export_subject_can_include_multiple_full_canvas_ids():
    prompt = ("请将画板 shape:0feaca32-32f3-4331-90a1-e5273abb58ab 和画板 "
              "shape:1b703c63-de4d-4f87-a086-4d926d1f4e08 导出为 1× PNG。")
    sc = check(prompt, [])
    assert sc.from_native_export and sc.goal.count == 2 and sc.missing == 2


def test_frame_id_words_are_not_export_target_modifiers():
    prompt = "Export artboards shape:blue-as-ink and shape:source as 1× PNGs."
    sc = check(prompt, [])
    assert sc.from_native_export and sc.goal.count == 2 and sc.missing == 2


@pytest.mark.parametrize("prompt", [
    "请导出参考画板 shape:reference 为 PNG。",
    "Export reference artboard shape:reference as a PNG.",
])
def test_reference_artboard_still_binds_when_it_is_directly_requested(prompt):
    request = {**REQUEST, "id": "shape:reference"}
    canvas = {frame["id"]: (2048, 1152) for frame in (REQUEST, request)}
    wrong = check(prompt, export_blocks(), canvas_artboards=canvas)
    assert not wrong.passed and wrong.missing == 1
    correct = check(prompt, export_blocks({**RECEIPT, **request}, request=request), canvas_artboards=canvas)
    assert correct.passed and correct.placed_ids == [request["id"]]


async def test_edit_only_external_export_with_explicit_prohibition_finishes_without_nudge(monkeypatch):
    prompt = (
        "精修已有 SONA 中性灰画板 shape:comparison。只减淡照片右侧投影尾部，主体和原图保留。"
        "先读取已选外部技能，然后用共享工具添加局部径向渐变。\n"
        "使用 export_artboard 导出此画板 shape:comparison 的 2048×1152 1× PNG。"
        "禁止执行截图或 view_canvas，禁止生成媒体。导出成功后用一句话汇报并结束。"
    )

    def mcp(name, args, _index):
        if name == "add_gradient_shape":
            return json.dumps({"id": "shape:shade"})
        if name == TOOL:
            assert args == REQUEST
            return json.dumps(CURRENT_RECEIPT)
        if name == "get_canvas":
            return json.dumps(live_artboard())
        pytest.fail(f"Unexpected tool call: {name}")

    def script(_messages, index):
        steps = (calls(("add_gradient_shape", {})), calls((TOOL, REQUEST)), reply("画板已导出。"))
        assert index < len(steps), "a validated native export must not trigger a generation nudge"
        return steps[index]

    rig = Rig(monkeypatch, script, mcp=mcp)
    result, _events = await rig.send(prompt)
    assert rig.n == 3 and not rig.paid_mcp()
    assert stop_of(result)["code"] == "done"
    summary = result.run["self_check"]
    assert summary["exported_artboards"] == 1 and summary["generated"] == 0
    assert summary["placed_ids"] == [FRAME]


@pytest.mark.parametrize("prompt", ["导出这张画板", "Export this artboard as a 1× PNG."])
async def test_missing_explicit_export_cannot_nudge_the_model_to_generate(monkeypatch, prompt):
    def script(_messages, index):
        assert index == 0, "a missing native export must not trigger another model step"
        return reply("已按要求导出。" if prompt.startswith("导出") else "Exported as requested.")

    rig = Rig(monkeypatch, script)
    result, events = await rig.send(prompt)
    assert rig.n == 1 and not rig.paid_mcp()
    assert stop_of(result)["code"] == "stuck:self_check_failed"
    assert result.run["self_check"]["exported_artboards"] == 0
    assert not [event for event in events if event.t == "delta"]
    assert card(events)["copy"]["en"]["body"] == "Artboard export check incomplete. Verified 0, still missing 1."


async def test_removed_frame_between_checks_cannot_emit_a_done_receipt(monkeypatch):
    reads = 0

    def mcp(name, args, _index):
        nonlocal reads
        if name == TOOL:
            assert args == REQUEST
            return json.dumps(CURRENT_RECEIPT)
        if name == "get_canvas":
            reads += 1
            return json.dumps(live_artboard() if reads == 1 else {"shapes": [], "export_revisions": {}})
        pytest.fail(f"Unexpected tool call: {name}")

    def script(_messages, index):
        return (calls((TOOL, REQUEST)), reply("Done."))[index]

    rig = Rig(monkeypatch, script, mcp=mcp)
    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL})
    result, events = await rig.send(GOAL)
    assert reads == 2 and not rig.paid_mcp()
    assert stop_of(result)["code"] == "stuck:self_check_failed"
    assert card(events)["self_check"]["placed"] == 0
    assert not [event for event in events if event.t == "delta"]


@pytest.mark.parametrize("stage", ["planning", "native-delivered", "native-missing-after-answer"])
async def test_ask_answer_preserves_the_requested_stage(monkeypatch, stage):
    ask = {"prompt": "请选择一个设计方向", "options": [{"id": "A", "label": "方向甲"},
                                                     {"id": "B", "label": "方向乙"}]}
    chosen = {"status": "answered", "selected": ["B"]}
    deliver = stage == "native-delivered"
    steps = [calls(("ask_user", ask))]
    if deliver:
        steps.append(calls((TOOL, REQUEST)))
    steps.append(reply("已导出终稿。" if deliver else "已记录方向 B，等待开始制作。"))

    def mcp(name, args, _index):
        if name == "ask_user":
            return json.dumps(chosen)
        if name == TOOL and deliver:
            assert args == REQUEST
            return json.dumps(CURRENT_RECEIPT)
        if name == "get_canvas" and deliver:
            return json.dumps(live_artboard())
        pytest.fail(f"Unexpected tool call: {name}")

    def script(messages, index):
        assert index < len(steps), "a planning turn must not nudge the model to generate"
        if index == 1:
            answer = next(m for m in reversed(messages) if m.get("role") == "tool")
            assert json.loads(answer["content"]) == chosen
        return steps[index]

    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL, "ask_user"})
    rig = Rig(monkeypatch, script, mcp=mcp)
    prompt = {
        "planning": EXTERNAL_PLANNING,
        "native-delivered": "此轮仅讨论方向。选定后请做一张终稿，并导出 1× PNG。",
        "native-missing-after-answer": "请做一张终稿，并导出 1× PNG。等我选择后再制作。",
    }[stage]
    result, events = await rig.send(prompt)
    assert rig.n == len(steps) and not rig.paid_mcp()
    summary = card(events)["self_check"]
    if stage == "native-missing-after-answer":
        assert stop_of(result)["code"] == "stuck:self_check_failed"
        assert summary["self_check"] == "fail" and summary["exported_artboards"] == 0
        assert [action for action, _ in rig.mcp] == ["ask_user"]
    elif deliver:
        assert stop_of(result)["code"] == "done"
        assert summary["self_check"] == "pass"
        assert summary["exported_artboards"] == 1
        assert summary["placed_ids"] == [FRAME]
    else:
        assert stop_of(result)["code"] == "done"
        assert summary == {"self_check": "skip", "reason": "planning_only"}
        assert [action for action, _ in rig.mcp] == ["ask_user"]


@pytest.mark.parametrize("prompt", [
    "Export approved artboard shape:comparison as a 2048×1152 PNG. Export artboard shape:contact as a 1280×720 PNG.",
    "导出获选画板 shape:comparison 为 2048×1152 PNG。导出画板 shape:contact 为 1280×720 PNG。",
    "請導出已通過審核的畫板 shape:comparison 為 2048×1152 PNG。請導出畫板 shape:contact 為 1280×720 PNG。",
])
@pytest.mark.parametrize("mode", ["both", "unapproved", "outdated", "missing", "wrong-size"])
def test_mixed_named_exports_keep_review_bound_to_its_own_frame(prompt, mode):
    ordinary = {"id": "shape:contact", "width": 1280 if mode != "wrong-size" else 1366, "height": 720}
    live = {
        FRAME: ArtboardState((2048, 1152), CURRENT_REVISION),
        ordinary["id"]: ArtboardState((ordinary["width"], ordinary["height"]), CURRENT_REVISION),
    }
    request = REQUEST if mode == "unapproved" else {**REQUEST, "reviewed_artboard": REVIEW_BINDING}
    blocks = export_blocks(CURRENT_RECEIPT, request=request)
    if mode != "missing":
        blocks += export_blocks({**CURRENT_RECEIPT, **ordinary}, request=ordinary, call="ordinary")

    def review():
        return {("new-review" if mode == "outdated" else "confirmed-review", "direction"): FRAME}

    result = check(prompt, blocks, canvas_export_revisions=live, review_frames=review)
    assert result.from_native_export and result.goal.count == 2
    assert result.passed is (mode == "both")
    assert (FRAME in result.placed_ids) is (mode not in {"unapproved", "outdated"})
    assert (ordinary["id"] in result.placed_ids) is (mode not in {"missing", "wrong-size"})


def test_explicit_review_stays_required_when_ordinary_export_mentions_same_artboard():
    prompt = ("Export approved artboard shape:comparison as a PNG. "
              "Export artboard shape:comparison as a PNG.")
    live = {FRAME: ArtboardState((2048, 1152), CURRENT_REVISION)}
    result = check(prompt, export_blocks(CURRENT_RECEIPT), canvas_export_revisions=live)
    assert not result.passed and not result.placed_ids


@pytest.mark.parametrize("prompt", [
    "Deliver approved artboard shape:comparison as PNG. Export artboard shape:contact as PNG.",
    "交付获选画板 shape:comparison PNG。导出画板 shape:contact 为 PNG。",
    "Export approved artboard shape:comparison as PNG. Deliver artboard shape:contact as PNG.",
    "导出获选画板 shape:comparison PNG。交付画板 shape:contact 的 PNG。",
])
def test_named_delivery_verb_keeps_approved_frame_required(prompt):
    ordinary = {**REQUEST, "id": "shape:contact"}
    live = {frame: ArtboardState((2048, 1152), CURRENT_REVISION) for frame in (FRAME, ordinary["id"])}
    plain = export_blocks({**CURRENT_RECEIPT, **ordinary}, request=ordinary, call="ordinary")
    approved = export_blocks(CURRENT_RECEIPT, request={**REQUEST, "reviewed_artboard": REVIEW_BINDING})
    partial = check(prompt, plain, canvas_export_revisions=live)
    approved_only = check(prompt, approved, canvas_export_revisions=live)
    complete = check(prompt, plain + approved, canvas_export_revisions=live)
    assert not partial.passed and partial.goal.count == 2
    assert partial.placed_ids == ["shape:contact"]
    assert not approved_only.passed and approved_only.placed_ids == [FRAME]
    assert complete.passed and set(complete.placed_ids) == {FRAME, "shape:contact"}


def test_coordinated_targets_cannot_put_ordinary_export_in_place_of_required_approval():
    ordinary = {**REQUEST, "id": "shape:contact"}
    live = {frame: ArtboardState((2048, 1152), CURRENT_REVISION) for frame in (FRAME, ordinary["id"])}
    prompt = ("Export artboard shape:contact and approved artboard shape:comparison as PNGs. "
              "Export artboard shape:comparison as a 2048×1152 PNG.")
    blocks = [
        *export_blocks({**CURRENT_RECEIPT, **ordinary},
                       request={**ordinary, "reviewed_artboard": REVIEW_BINDING}, call="contact"),
        *export_blocks(CURRENT_RECEIPT),
    ]
    result = check(prompt, blocks, canvas_export_revisions=live)
    assert not result.passed and FRAME not in result.placed_ids


@pytest.mark.parametrize("case", [
    "verified", "native", "implicit", "mixed", "pdf", "stale", "changed", "write", "batch", "stop",
])
async def test_only_repeated_canvas_reads_after_one_verified_export_can_finish(monkeypatch, saved_export_png, case):
    path, receipt = saved_export_png()
    if case == "changed":
        path.write_bytes(b"replaced")
    handle = local_llm.TurnHandle()
    native = "請做一張原生可編輯海報，交付單張 1× PNG。"
    goal = {"native": native, "pdf": native + "另外交付 PDF。",
            "implicit": "画一张图，交付单张 PNG。", "mixed": GOAL + "另生成一张图。"}.get(case, GOAL)
    steps = [calls(("create_frame", REQUEST)), calls((TOOL, REQUEST))]
    if case == "write":
        steps.append(calls(("add_text", {"text": "later"})))
    steps.extend(calls(("get_canvas", {})) for _ in range(3))
    steps.append(calls(("get_canvas", {}), ("add_text", {})) if case == "batch" else calls(("get_canvas", {})))

    def mcp(name, args, _):
        if name == TOOL:
            return json.dumps(receipt)
        if name == "get_canvas":
            live = live_artboard()
            if "export_revisions_for" in args:
                handle.stop_requested = case == "stop"
                if case == "stale":
                    live["export_revisions"][FRAME]["content_revision"] = "c" * 64
            return json.dumps(live)
        return json.dumps({"id": FRAME})

    rig = Rig(monkeypatch, steps, mcp=mcp)
    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL, "create_frame"})
    result, events = await rig.send(goal, handle=handle)
    expected = {"verified": "done", "native": "done", "stop": "user_stop"}.get(case, "stuck:repeat")
    assert stop_of(result)["code"] == expected
    if expected == "done":
        assert card(events)["copy"]["en"]["body"] == "Exported 1 artboard."
    assert len([1 for name, args in rig.mcp if name == "get_canvas" and not args]) == 3
    assert not rig.paid_mcp()
