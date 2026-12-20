"""Accept only persisted PNG export receipts backed by an editable live artboard."""

import base64
import io
import json
from hashlib import sha256

import folder_paths
import pytest
from PIL import Image, ImageDraw, ImageFont

from ComfyArt.api import reviewed_artboard
from ComfyArt.api.bot_send import compose_provider_text
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot import agent_loop, local_llm
from ComfyArt.bot.self_check import ArtboardState, TextReplacement, check, deferred_preview_export, missing_note
from test_agent_budget_391 import Rig, calls, card, reply, stop_of
from test_self_check_383 import gen_blocks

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


LIVE = {FRAME: ArtboardState((2048, 1152), CURRENT_REVISION)}


def export_blocks(receipt=CURRENT_RECEIPT, *, request=REQUEST, call="export-one", result_status="success"):
    return [
        {"type": "tool_use", "name": TOOL, "id": call, "input": request},
        {"type": "tool_result", "name": TOOL, "id": call, "status": result_status, "text": json.dumps(receipt)},
    ]


@pytest.mark.parametrize("canvas", ["frame", "missing", "image", "resized", "unavailable", "dimensions-only",
                                    "copy-old", "copy-current"])
async def test_native_export_verifies_the_live_frame_without_requesting_a_paid_retry(monkeypatch, canvas, saved_export_png):
    _, receipt = saved_export_png()

    def mcp(name, args, _index):
        if name == TOOL:
            assert args == REQUEST
            return json.dumps(receipt)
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
            data = live_artboard(shape)
            if canvas.startswith("copy-"):
                assert args["_verify_texts"] == [{"id": TEXT_ID, "text": NEW_TEXT, "frame_id": FRAME}]
                data["verified_text_ids"] = [TEXT_ID] if canvas == "copy-current" else []
            return json.dumps(data)
        pytest.fail(f"Unexpected tool call: {name}")

    def script(_messages, index):
        export_step = calls((TOOL, REQUEST))
        export_step["choices"][0]["message"]["content"] = "正在导出终稿。"
        steps = (export_step, reply("终稿已导出。"))
        assert index < len(steps), "native export check must not request another LLM step"
        return steps[index]

    rig = Rig(monkeypatch, script, mcp=mcp)
    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL})
    result, events = await rig.send(EDIT_PROMPT + GOAL if canvas.startswith("copy-") else GOAL)
    assert rig.n == 2 and not rig.paid_mcp()
    assert "应用会核对画板修订" in rig.requests[1][0]["content"]
    assert len([action for action, _ in rig.mcp if action == TOOL]) == 1
    assert len([action for action, _ in rig.mcp if action == "get_canvas"]) == 2
    summary = result.run["self_check"]
    live = canvas in {"frame", "copy-current"}
    placed = live or canvas == "copy-old"
    if canvas == "copy-old":
        assert summary["unverified_text_ids"] == [TEXT_ID]
        assert "未核实指定的文字修改" in card(events)["copy"]["zh"]["body"]
    assert summary["expected"] == summary["exported_artboards"] == 1
    assert summary["generated"] == 0
    assert summary["self_check"] == ("pass" if live else "fail")
    assert summary["placed"] == int(placed)
    assert summary["placed_ids"] == ([FRAME] if placed else [])
    assert stop_of(result)["code"] == ("done" if live else "stuck:self_check_failed")
    expected_copy = ["正在导出终稿。", "终稿已导出。"] if live else ["正在导出终稿。"]
    assert [event.text for event in events if event.t == "delta"] == expected_copy
    export, = (event for event in events if event.t == "tool_result" and event.name == TOOL)
    assert json.loads(export.text) == receipt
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
    sc = check(GOAL, export_blocks({**CURRENT_RECEIPT, **edit}), canvas_export_revisions=LIVE)
    assert sc.from_native_export and sc.exported_artboards == sc.generated == sc.placed == 0
    assert sc.missing == 1 and not sc.passed


def test_requires_a_matching_use_and_deduplicates_each_frame():
    no_use = export_blocks()[1:]
    sc = check(GOAL, no_use, canvas_export_revisions=LIVE)
    assert sc.exported_artboards == sc.generated == sc.placed == 0
    again = export_blocks(call="new-export")
    sc = check("请导出两张画板。", export_blocks() + again, canvas_export_revisions=LIVE)
    assert sc.exported_artboards == sc.placed == sc.missing == 1
    assert sc.generated == 0
    assert sc.placed_ids == [FRAME]


@pytest.mark.parametrize("prompt", [
    "Deliver only the approved artboard as PNG.",
    "请只导出审核通过的画板。",
])
def test_approved_delivery_requires_the_current_tool_use_binding(prompt):
    binding = {"ask_id": "current-review", "question_id": "direction"}
    current = {("current-review", "direction"): FRAME, ("current-review", "detail"): "shape:detail"}
    ordinary = export_blocks(call="preview")
    forged = export_blocks({**CURRENT_RECEIPT, "reviewed_artboard": binding}, call="forged")
    for wrong in ({"ask_id": "old-review"}, {"question_id": "detail"}):
        wrong_request = {**REQUEST, "reviewed_artboard": {**binding, **wrong}}
        denied = export_blocks(request=wrong_request, call="stale")
        result = check(prompt, ordinary + forged + denied, canvas_export_revisions=LIVE,
                       review_frames=lambda: current)
        assert result.from_native_export and not result.passed and not result.placed_ids

    approved = export_blocks(request={**REQUEST, "reviewed_artboard": binding}, call="approved")
    result = check(prompt, ordinary + approved + forged, canvas_export_revisions=LIVE,
                   review_frames=lambda: current)
    assert result.passed and result.placed_ids == [FRAME]
    assert not check(prompt, approved, canvas_export_revisions=LIVE, review_frames=lambda: {}).passed


@pytest.mark.parametrize("prompt", [
    "Export approved artboard shape:comparison as 2048×1152 PNG. Export artboard shape:contact as 1280×720 PNG.",
    "导出获选画板 shape:comparison 为 2048×1152 PNG。导出画板 shape:contact 为 1280×720 PNG。",
])
@pytest.mark.parametrize(("mode", "comparison", "contact"), [
    ("both", True, True),
    ("plain", False, True),
    ("old-selection", False, True),
    ("wrong-size", True, False),
])
def test_mixed_native_delivery_checks_approval_and_size_per_frame(prompt, mode, comparison, contact):
    binding = {"ask_id": "confirmed-review", "question_id": "direction"}
    request = REQUEST if mode == "plain" else {**REQUEST, "reviewed_artboard": binding}
    ordinary = {"id": "shape:contact", "width": 1366 if mode == "wrong-size" else 1280, "height": 720}
    blocks = export_blocks(request=request)
    blocks += export_blocks({**CURRENT_RECEIPT, **ordinary}, request=ordinary, call="contact")
    live = {**LIVE, ordinary["id"]: ArtboardState((ordinary["width"], ordinary["height"]), CURRENT_REVISION)}
    mapping = {("confirmed-review", "direction"): "shape:former-choice" if mode == "old-selection" else FRAME}
    result = check(prompt, blocks, canvas_export_revisions=live, review_frames=lambda: mapping)
    assert result.from_native_export and result.goal.count == 2
    assert result.passed is (comparison and contact)
    assert (FRAME in result.placed_ids) is comparison
    assert (ordinary["id"] in result.placed_ids) is contact


def test_late_receipt_cannot_replace_a_later_failed_export():
    old = export_blocks()
    latest = export_blocks(call="new-export", result_status="error")
    sc = check(GOAL, [old[0], *latest, old[1]], canvas_export_revisions=LIVE)
    assert sc.exported_artboards == sc.generated == sc.placed == 0
    sc = check(GOAL, [*old, *latest], canvas_export_revisions=LIVE)
    assert sc.exported_artboards == sc.generated == sc.placed == 0


@pytest.mark.parametrize(("failed_frame", "retry", "passed"), [
    (FRAME, None, False),
    (FRAME, (FRAME, "loose:1", 0, 499), False),
    (FRAME, (FRAME, "loose:1"), True),
    (FRAME, ("shape:other", "loose:1"), False),
    (FRAME, (FRAME, "loose:0"), False),
    ("shape:other", None, True),
])
def test_native_export_requires_recovery_of_failed_placement_on_the_exported_frame(failed_frame, retry, passed):
    def place(call, frame, source, y=481, height=1199, *, failed=False):
        payload = {"error": "Unable to place image"} if failed else {"id": f"shape:{call}"}
        return [
            {"type": "tool_use", "name": "place_image", "id": call,
             "input": {"frame": frame, "id": source, "x": 0, "y": y, "width": 1170, "height": height}},
            {"type": "tool_result", "name": "place_image", "id": call,
             "status": "error" if failed else "success", "text": json.dumps(payload)},
        ]

    blocks = place("first", FRAME, "loose:1", 0, 499)
    blocks += place("failed", failed_frame, "loose:1", height=1209, failed=True)
    if retry:
        blocks += place("retry", *retry)
    result = check(GOAL, blocks + export_blocks(), canvas_export_revisions=LIVE)
    assert result.from_native_export and result.exported_artboards == 1
    assert result.passed is passed
    assert result.failed_placement_ids == ([] if passed else [FRAME])


def test_native_export_requires_recovery_of_failed_skill_image_crop():
    def place(call, left, right, *, failed=False):
        payload = {"error": "Unable to place image"} if failed else {"id": f"shape:{call}"}
        return [
            {"type": "tool_use", "name": "place_image", "id": call, "input": {
                "frame": FRAME, "skill_image": {"id": "fixture", "path": "asset-sheet.png"},
                "x": 512, "y": 256, "width": 512, "height": 512,
                "crop": {"left": left, "top": 0, "right": right, "bottom": 1},
            }},
            {"type": "tool_result", "name": "place_image", "id": call,
             "status": "error" if failed else "success", "text": json.dumps(payload)},
        ]

    blocks = place("product-failed", 0, 0.5, failed=True)
    blocks += place("decoration-failed", 0.5, 1, failed=True)
    blocks += place("decoration-retry", 0.5, 1)
    blocks += export_blocks()
    result = check(GOAL, blocks, canvas_export_revisions=LIVE)
    assert result.from_native_export and result.exported_artboards == 1
    assert result.failed_placement_ids == [FRAME]
    assert not result.passed

    blocks += place("product-retry", 0.01, 0.49)
    blocks += export_blocks(call="export-recovered")
    result = check(GOAL, blocks, canvas_export_revisions=LIVE)
    assert result.passed and not result.failed_placement_ids


@pytest.mark.parametrize("frame_map", [None, {}, {FRAME: ArtboardState((2048, 1153), CURRENT_REVISION)}])
def test_file_receipt_needs_a_live_frame_with_same_size(frame_map):
    sc = check(GOAL, export_blocks(), canvas_ids={FRAME}, canvas_export_revisions=frame_map)
    assert sc.exported_artboards == 1 and sc.generated == sc.placed == 0 and sc.missing == 1
    assert sc.canvas_checked is (frame_map is not None) and not sc.passed


@pytest.mark.parametrize("case", [
    "unrecovered", "recovered", "wrong-frame", "wrong-text", "empty-id", "export-before-retry",
    "late-old-result", "unverified", "unquoted-copy", "unrelated-board", "tool-error", "raw-error", "attachment",
])
def test_native_export_requires_live_recovery_of_failed_requested_text(case):
    requested = "山海来信"
    goal = GOAL + f"标题写「{requested}」。"
    retry_id = "shape:replacement-title"

    def add_text(call, frame, text, layer_id):
        failed = layer_id is None
        return [
            {"type": "tool_use", "name": "add_text", "id": call, "input": {"frame": frame, "text": text}},
            {"type": "tool_result", "name": "add_text", "id": call, "status": "error" if failed else "success",
             "text": json.dumps({"error": "Unable to add text"} if failed else {"id": layer_id})},
        ]

    failed_frame = "shape:other" if case == "unrelated-board" else FRAME
    failed_text = "自拟小字" if case == "unquoted-copy" else requested
    blocks = add_text("failed", failed_frame, failed_text, None)
    if case == "tool-error":
        blocks[-1].update(status="success", text="[tool error] ValueError: invalid line height")
    elif case == "raw-error":
        blocks[-1].update(status="success", text="ValueError: invalid line height")
    elif case == "attachment":
        goal = GOAL + f'\n[Attached image 1 "{requested}": shape id loose:0]'
    elif case not in ("unrecovered", "unquoted-copy", "unrelated-board"):
        retry = add_text("retry", "shape:other" if case == "wrong-frame" else FRAME,
                         "山海来信！" if case == "wrong-text" else requested,
                         "" if case == "empty-id" else retry_id)
        if case == "late-old-result":
            blocks = [retry[0], *blocks, retry[1]]
        elif case == "export-before-retry":
            blocks += export_blocks() + retry
        else:
            blocks += retry
    if case != "export-before-retry":
        blocks += export_blocks()

    verified = set() if case == "unverified" else {retry_id}
    result = check(goal, blocks, canvas_export_revisions=LIVE, verified_text_ids=verified)
    passed = case in ("recovered", "unquoted-copy", "unrelated-board", "attachment")
    if case in ("recovered", "unverified"):
        assert result.text_replacements == {retry_id: TextReplacement(requested, FRAME)}
    assert result.from_native_export and result.passed is passed
    assert result.to_dict().get("failed_text_frame_ids", []) == ([] if passed else [FRAME])


@pytest.mark.parametrize("case", [
    "verified", "unverified", "rewritten", "deleted", "moved", "rebuilt", "duplicate",
    "implicit-frame-verified", "implicit-frame-unverified",
])
def test_native_export_checks_successfully_added_requested_title(case):
    implicit_frame = case.startswith("implicit-frame-")
    title = "DUO" if implicit_frame else "松塔时刻"
    original, replacement = "shape:mint-title", "shape:mint-title-copy"
    goal = GOAL + (f'Additional Details: Title: "{title}".' if case == "deleted" else f"标题写「{title}」。")
    blocks = []

    def tool(name, args, receipt):
        call = f"title-step-{len(blocks)}"
        blocks.extend([
            {"type": "tool_use", "name": name, "id": call, "input": args},
            {"type": "tool_result", "name": name, "id": call, "status": "success", "text": json.dumps(receipt)},
        ])

    def add(layer):
        args = {"text": title} if implicit_frame else {"frame": FRAME, "text": title}
        tool("add_text", args, {"id": layer})

    if implicit_frame:
        tool("create_frame", {"width": REQUEST["width"], "height": REQUEST["height"]}, {"id": FRAME})
        tool("add_text", {"text": "自拟备注"}, {"id": "shape:unrequested-note"})
    add(original)
    if case in ("deleted", "rebuilt"):
        tool("delete_shapes", {"ids": [original]}, {"deleted": [original]})
    if case in ("rewritten", "moved"):
        change = {"text": "松塔时分"} if case == "rewritten" else {"frame": "shape:other-board"}
        tool("update_shapes", {"updates": [{"id": original, **change}]}, {"updated": [original]})
    if case in ("rebuilt", "duplicate"):
        add(replacement)

    verified = ({original} if case in ("verified", "duplicate", "implicit-frame-verified")
                else {replacement} if case == "rebuilt" else set())
    result = check(goal, blocks + export_blocks(), canvas_export_revisions=LIVE, verified_text_ids=verified)
    assert result.from_native_export and result.passed is bool(verified)
    if case == "unverified":
        example = check(GOAL + f"不要用「{title}」。", blocks + export_blocks(), canvas_export_revisions=LIVE)
        assert example.passed and not example.text_replacements
    if case in ("verified", "rebuilt", "implicit-frame-verified"):
        [layer] = verified
        assert result.text_replacements == {layer: TextReplacement(title, FRAME)}


@pytest.mark.parametrize("visible_ink", [False, True], ids=["edge-only", "interior-ink"])
async def test_native_export_checks_requested_title_ink_inside_saved_png(monkeypatch, saved_export_png, visible_ink):
    title, layer = "DUO", "shape:duo-title"
    path, receipt = saved_export_png(color="white")
    with Image.open(path) as png:
        image = png.copy()
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, image.width - 1, image.height - 1), outline="black", width=1)
    if visible_ink:
        draw.text((250, 220), title, fill="black", font=ImageFont.load_default(size=100))
    image.save(path, "PNG")
    receipt["sha256"] = sha256(path.read_bytes()).hexdigest()

    def mcp(name, _args, _index):
        if name == "get_canvas":
            canvas = live_artboard()
            canvas["shapes"].append({"id": layer, "type": "ca-text", "frame": FRAME, "text": title})
            canvas["verified_text_ids"] = [layer]
            return json.dumps(canvas)
        return json.dumps({"create_frame": {"id": FRAME}, "add_text": {"id": layer}, TOOL: receipt}[name])

    closing = "终稿已导出。"
    steps = [calls(("create_frame", {"width": 2048, "height": 1152})), calls(("add_text", {"text": title})),
             calls((TOOL, REQUEST)), reply(closing)]
    for index, step in enumerate(steps[:-1]):
        step["choices"][0]["message"]["tool_calls"][0]["id"] = f"ink-{index}"
    rig = Rig(monkeypatch, steps, mcp=mcp)
    result, events = await rig.send(f"标题写「{title}」。导出画板为 2048×1152 PNG。")
    assert not rig.paid_mcp() and rig.n == len(steps)
    assert stop_of(result)["code"] == ("done" if visible_ink else "stuck:self_check_failed")
    assert result.run["self_check"].get("failed_text_frame_ids", []) == ([] if visible_ink else [FRAME])
    assert [event.text for event in events if event.t == "delta"] == ([closing] if visible_ink else [])


TEXT_ID = "shape:caption"
NEW_TEXT = "铝镁合金声学外壳"
EDIT_PROMPT = f"请把 SONA 画板 {FRAME} 内的可编辑文字 {TEXT_ID} 从「旧文字」改成「{NEW_TEXT}」。"


@pytest.mark.parametrize(("edit", "literal", "frame_id"), [
    (EDIT_PROMPT, NEW_TEXT, FRAME),
    (f"請將畫板 {FRAME} 內的可編輯文字 {TEXT_ID} 改為「新版」。", "新版", FRAME),
    (f"请将文字图层 {TEXT_ID} 从「生成图片」改为「2× JPG，390×844」。", "2× JPG，390×844", None),
    (f"Change editable text shape {TEXT_ID} from 'Old.' to 'Generate a 2× JPG, 390×844.'", "Generate a 2× JPG, 390×844.", None),
    (f"Keep the product's outline. Replace text shape {TEXT_ID} 'Old' with 'New.'", "New.", None),
])
def test_explicit_text_replacement_is_separate_from_native_png_acceptance(edit, literal, frame_id):
    prompt = edit + "\nExport artboard shape:comparison as a 1× PNG."
    pending = check(prompt, export_blocks(), canvas_export_revisions=LIVE)
    assert pending.text_replacements == {TEXT_ID: TextReplacement(literal, frame_id)}
    assert not pending.passed and pending.missing == 0 and pending.exported_artboards == pending.placed == 1
    assert pending.to_dict()["unverified_text_ids"] == [TEXT_ID]
    assert "未核实指定的文字修改" in missing_note(pending, "zh")
    assert "could not be verified" in missing_note(pending, "en")
    verified = check(prompt, export_blocks(), canvas_export_revisions=LIVE, verified_text_ids={TEXT_ID})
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
                   export_blocks(), canvas_export_revisions=LIVE)
    assert actual.passed and not actual.text_replacements


def test_missing_png_and_unverified_text_are_both_reported():
    result = check(EDIT_PROMPT + "请导出画板。", [])
    assert result.missing == 1 and result.unverified_text_ids == [TEXT_ID]
    assert "仍缺 1 张" in missing_note(result, "zh") and "未核实指定的文字修改" in missing_note(result, "zh")


def test_frames_and_cropped_clones_are_not_native_exports():
    blocks = [
        {"type": "tool_result", "name": "create_frame", "status": "success", "text": json.dumps({"id": FRAME})},
        {"type": "tool_result", "name": "place_image", "status": "success",
         "text": json.dumps({**RECEIPT, "id": "shape:intermediate-crop"})},
    ]
    sc = check("请只做一张静态左右等分翻新对照终稿。", blocks,
               canvas_ids={FRAME, "shape:intermediate-crop"}, canvas_export_revisions=LIVE)
    assert not sc.from_native_export and sc.generated == sc.placed == 0 and not sc.passed


def test_png_export_cannot_satisfy_a_separate_paid_stage():
    paid_quote = [{"type": "tool_use", "name": "quote_plan", "input": {"steps": [
        {"tool": "generate_image", "arguments": {"count": 1}},
    ]}}]
    sc = check(GOAL, paid_quote + export_blocks(), canvas_export_revisions=LIVE)
    assert not sc.from_native_export and sc.generated == sc.placed == 0 and not sc.passed
    sc = check(GOAL, gen_blocks(1) + export_blocks(), canvas_ids={FRAME}, canvas_export_revisions=LIVE)
    assert not sc.from_native_export and sc.generated == 1 and sc.placed == 0 and not sc.passed
    sc = check(GOAL, gen_blocks(1) + export_blocks(), canvas_ids={"shape:0-0"})
    assert sc.from_native_export and sc.generated == 1 and not sc.passed
    goal = "Generate one image and export the artboard as a PNG."
    ids = {"shape:0-0", FRAME}
    assert not check(goal, gen_blocks(1), canvas_ids=ids).passed
    sc = check(goal, gen_blocks(1) + export_blocks(), canvas_ids=ids, canvas_export_revisions=LIVE)
    assert sc.from_native_export and sc.generated == sc.placed == 1 and sc.passed


@pytest.mark.parametrize("prompt", [
    "导出这张画板",
    "请导出已选中的画板。",
    "请核对整页和局部，确保没有文字重叠或缺字。请导出这张画板为 2048×1152 PNG。",
    "Check the whole page. Export this artboard as a 2048 x 1152 PNG.",
    "请把这张画板导出PNG",
    "请导出这张画板，不要重新生成。",
    "请用两张素材做对照图，审图后导出一张 2048×1152 PNG。",
    pytest.param("保留其余设计，复核后导出这张画板的 PNG。", id="proofread-zh"),
    pytest.param("校對後再匯出畫板為 PNG。", id="proofread-traditional"),
    "设计一张夏季新品横幅，仅用附件及原生排版，不另生成。在已有空画板上设计。请导出这张画板为 2048×1152 PNG。",
    "不要另外生成图片，请导出这张画板。",
    "不能另行生成，请导出这张画板。",
    "单独导出这张画板为 PNG。",
    "勿付费或重新生成图片。保留参考照，单独导出 2048×1152 PNG。",
    "两张原照已确认。不要重绘或生成，导出这张画板为 2048×1152 PNG。",
    "Do not redraw or generate images. Export this artboard as PNG.",
    "选用的生成实景照已通过 Reference 放到画布。请导出这张画板为 PNG。",
    "Export this artboard as a 1× PNG.",
    "Export this 2048 x 1152 artboard as a 1.0× PNG.",
    "Please export this artboard without regenerating it.",
])
def test_explicit_export_uses_its_own_requirement_in_both_languages(prompt):
    sc = check(prompt, export_blocks(), canvas_export_revisions=LIVE)
    assert sc.applies and sc.passed and sc.exported_artboards == 1 and sc.generated == 0
    missing = check(prompt, [])
    assert missing.applies and not missing.passed and missing.from_native_export and missing.missing == 1


@pytest.mark.parametrize("prompt", [
    "Generate one image.",
    "请生成一张新图片，再导出PNG。",
    "生成照片已放到画布。再生成一张背景图，并导出这张画板。",
    "请导出这张画板，另生成一张图片。",
    "不要重绘或生成原图。另生成一张背景图，并导出这张画板。",
    "不要重绘，生成一张新图并导出这张画板。",
    "不用付费，重新生成一张新图，再单独导出这张画板。",
    "背景不另生成。请生成一张封面图，并导出这张画板。",
    "Generate one image and export the artboard as a PNG.",
    "请做一张静态左右等分翻新对照终稿。",
    "Export this artboard as a 2× PNG.",
    "Export this artboard as a 1.5× PNG.",
    "Export this artboard as a PDF.",
    "把画板导出为PDF。",
    "请核对整页和局部。请导出整页为 2048×1152 PNG。",
    "Export this artboard as PNG and export the whole page.",
])
def test_a_prior_artboard_cannot_replace_generation_authoring_or_another_format(prompt):
    sc = check(prompt, export_blocks(), canvas_export_revisions=LIVE)
    assert not sc.from_native_export
    assert not sc.applies or not sc.passed


def test_composing_on_a_blank_board_requires_live_layers_and_a_current_export():
    prompt = "請用原圖做一張展覽海報，尺寸 2048 × 1152。"
    start = {"page": "page:one", "shapes": [{"type": "frame", "id": FRAME}]}
    blocks = [{"type": "tool_result", "name": "get_canvas", "status": "success", "text": json.dumps(start)}]
    parents = {}
    for name in ("place_image", "add_text"):
        child = "shape:" + name
        parents[child] = (FRAME, "image" if name == "place_image" else "ca-text")
        blocks.extend([
            {"type": "tool_use", "name": name, "id": name, "input": {"frame": FRAME}},
            {"type": "tool_result", "name": name, "id": name, "status": "success", "text": json.dumps({"id": child})},
        ])

    def evaluate(goal=prompt, live=parents, steps=None):
        return check(goal, steps or blocks + export_blocks(), canvas_export_revisions=LIVE, live_layers=live)

    assert evaluate().passed and evaluate().placed_ids == [FRAME]
    assert evaluate(prompt.replace("原圖", "JPG 原圖")).passed
    assert evaluate(prompt + "请完成并导出海报。").passed
    assert evaluate("Design one cover and export the cover.").passed
    assert not evaluate("请设计一张封面，导出海报。").from_native_export
    assert not evaluate("Design one poster and one cover and export the poster.").from_native_export
    assert not evaluate("Design one poster and an illustration and export the poster.").from_native_export
    assert not evaluate(prompt + "导出海报 shape:other。").from_native_export
    assert not evaluate(prompt + "导出海报素材。").from_native_export
    assert not evaluate(prompt + "导出海报并导出封面。").from_native_export
    assert not evaluate(prompt + "需要 2×。").from_native_export
    assert not evaluate("請做兩張海報。").passed
    for live in (None, {"shape:add_text": (FRAME, "ca-text")}, {**parents, "shape:add_text": ("shape:other", "ca-text")}):
        missing = evaluate(live=live)
        assert missing.from_native_export and not missing.passed and not missing.placed_ids
    assert not evaluate(prompt.replace("2048", "1024")).from_native_export
    assert not evaluate("Generate one image.").from_native_export
    assert not evaluate(steps=export_blocks() + blocks).from_native_export
    blocks[0]["text"] = json.dumps({**start, "truncated": True})
    assert not evaluate().from_native_export
    start["shapes"].append({"id": "shape:old", "frame": FRAME})
    blocks[0]["text"] = json.dumps(start)
    assert not evaluate().from_native_export


def test_ordinary_design_can_include_an_export_of_an_artboard_authored_this_run():
    prompt = "请做一张静态左右等分翻新对照终稿。"
    frame = {"type": "tool_result", "name": "create_frame", "status": "success", "text": json.dumps({"id": FRAME})}
    sc = check(prompt, [frame, *export_blocks()], canvas_export_revisions=LIVE)
    assert sc.applies and sc.passed and sc.from_native_export and sc.generated == 0

    asked_for_generation = check("Generate one image.", [frame, *export_blocks()], canvas_export_revisions=LIVE)
    assert asked_for_generation.applies and not asked_for_generation.passed and not asked_for_generation.from_native_export


@pytest.mark.parametrize("prompt", ["导出这张画板", "Export this artboard as a 1× PNG."])
async def test_missing_explicit_export_cannot_nudge_the_model_to_generate(monkeypatch, prompt):
    def script(_messages, index):
        assert index == 0, "a missing native export must not trigger another model step"
        return reply("Done.")

    rig = Rig(monkeypatch, script)
    result, events = await rig.send(prompt)
    assert rig.n == 1 and not rig.paid_mcp()
    assert stop_of(result)["code"] == "stuck:self_check_failed"
    assert result.run["self_check"]["exported_artboards"] == 0
    assert card(events)["copy"]["en"]["body"] == "Artboard export check incomplete. Verified 0, still missing 1."


@pytest.mark.parametrize("change", ["removed", "edited"])
async def test_changed_frame_between_checks_cannot_emit_a_done_receipt(monkeypatch, change, saved_export_png):
    _, receipt = saved_export_png()
    reads = 0

    def mcp(name, args, _index):
        nonlocal reads
        if name == TOOL:
            assert args == REQUEST
            return json.dumps(receipt)
        if name == "get_canvas":
            reads += 1
            assert args == {"export_revisions_for": [FRAME]}
            live = live_artboard()
            if reads > 1:
                if change == "removed":
                    return json.dumps({"shapes": [], "export_revisions": {}})
                live["export_revisions"][FRAME]["content_revision"] = "c" * 64
            return json.dumps(live)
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
    if change == "edited":
        assert result.run["self_check"]["stale_export_ids"] == [FRAME]


@pytest.mark.parametrize("goal", [
    "Export artboard shape:second as one PNG at 2048x1152.",
    "Export artboard shape:comparison as one PNG at 1080x1080.",
    "Export two PNGs from artboards shape:comparison and shape:second.",
    "Export two PNGs from the selected artboards.",
    "請導出兩張畫板為 PNG。",
    "请用一张素材做封面，審圖後再導出兩張 PNG。",
    "用两张素材做对照图，检查后导出一张 1080×1080 PNG。",
    "不另生成，请导出两张画板为 PNG。",
    "不另生成，请导出画板 shape:other 为 PNG。",
])
def test_current_receipt_must_cover_requested_targets(goal):
    result = check(goal, export_blocks(), canvas_export_revisions=LIVE)
    assert result.from_native_export and not result.passed


def test_each_named_frame_uses_its_own_size_and_revision():
    goal = "Export artboard shape:comparison as 2048x1152 PNG. Export artboard shape:second as 1080x1080 PNG."
    second = {"id": "shape:second", "width": 1080, "height": 1080}
    blocks = export_blocks() + export_blocks({**CURRENT_RECEIPT, **second}, request=second, call="second")
    live = {**LIVE, "shape:second": ArtboardState((1080, 1080), CURRENT_REVISION)}
    result = check(goal, blocks, canvas_export_revisions=live)
    assert result.passed and result.placed == 2
    grouped = "Export artboards shape:comparison and shape:second as 1080x1080 and 2048x1152 PNGs."
    assert check(grouped, blocks, canvas_export_revisions=live).passed
    ordered = "导出画板 shape:comparison 和画板 shape:second，尺寸分别为 2048×1152 和 1080×1080 PNG。"
    assert check(ordered, blocks, canvas_export_revisions=live).passed
    for invalid in (grouped.replace("1080x1080", "720x720"), grouped.replace("PNGs", "PNGs respectively"),
                    grouped.replace("shape:second", "shape:other")):
        assert not check(invalid, blocks, canvas_export_revisions=live).passed
    assert not check(goal.replace("1080x1080", "2048x1152"), blocks, canvas_export_revisions=live).passed
    assert not check(GOAL, export_blocks(RECEIPT), canvas_export_revisions=LIVE).passed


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

@pytest.mark.parametrize("prompt", [
    "等我確認後再導出。請導出畫板 shape:comparison 為 2048×1152 的 1× PNG。",
    "Export artboard shape:comparison as a PNG. Wait for my confirmation before exporting.",
    "Wait for my confirmation before exporting. Deliver the artboard as a PNG.",
])
def test_export_wait_ends_after_answer_or_delivery_attempt(prompt):
    assert check(prompt, []).awaiting_input
    answer = {"type": "tool_result", "name": "ask_user", "status": "success",
              "text": json.dumps({"status": "answered"})}
    assert check(prompt, [answer]).missing == 1
    assert check(prompt, export_blocks(), canvas_export_revisions=LIVE).passed


PREVIEW_ZH = "只用可编辑图层排版。先给我看预览，等我确认后再导出画板为 PNG。"
PREVIEW_EN = "Use native shapes only. Show me a preview. Wait for my approval before exporting the artboard as a PNG."


@pytest.mark.parametrize("goal,delivery", [
    pytest.param(PREVIEW_ZH, "preview", id="zh-preview"),
    pytest.param(PREVIEW_EN, "preview", id="en-preview"),
    pytest.param(PREVIEW_ZH, "premature-export", id="zh-premature-export"),
    pytest.param(PREVIEW_EN, "premature-export", id="en-premature-export"),
    pytest.param(PREVIEW_ZH, "invalid-review", id="zh-invalid-review"),
    pytest.param(PREVIEW_EN, "invalid-review", id="en-invalid-review"),
])
async def test_preview_before_export_waits_after_editing(monkeypatch, goal, delivery):
    preview = io.BytesIO()
    Image.new("RGB", (32, 18), "white").save(preview, "PNG")
    image_url = "data:image/png;base64," + base64.b64encode(preview.getvalue()).decode("ascii")
    writes = [
        ("create_frame", {"width": 2048, "height": 1152}),
        ("place_image", {"id": "loose:0", "frame": FRAME, "width": 500, "height": 300}),
        ("add_shape", {"kind": "rect", "frame": FRAME, "x": 20, "y": 20, "width": 100, "height": 70}),
    ]
    rendered = ("view_canvas", {"ids": [FRAME]})
    question = ("ask_user", {"prompt": "Which color?", "options": [{"id": "blue", "label": "Blue"},
                                                                    {"id": "red", "label": "Red"}]})
    request = ({**REQUEST, "reviewed_artboard": {"ask_id": "color-question", "question_id": "color"}}
               if delivery == "invalid-review" else REQUEST)
    payloads = {"create_frame": {"id": FRAME}, "place_image": {"id": "shape:photo"},
                "add_shape": {"id": "shape:editable"}, "get_canvas": live_artboard(),
                "ask_user": {"status": "answered", "ask_id": "color-question", "selected": ["blue"]}}
    monkeypatch.setattr(reviewed_artboard, "_owned_turn", lambda _: (None, {}))
    monkeypatch.setattr(reviewed_artboard, "_blocks", lambda *_: [{
        "type": "ask", "kind": reviewed_artboard.bot_asks.QUESTION_KIND, **payloads["ask_user"],
    }])

    async def tool(name, args):
        if name == "view_canvas":
            return json.dumps({"id": FRAME, "width": 32, "height": 18}), [image_url]
        if name == TOOL:
            try:
                return json.dumps(await canvas.TOOLS[TOOL]["handler"](args)), []
            except ValueError as error:
                return f"[tool error] {error}", []
        return json.dumps(payloads[name]), []

    closing = "The preview is ready. I'll wait for your approval."
    expected = [*writes, rendered]
    if delivery != "preview":
        expected.append(question)
    steps = [calls(operation) for operation in expected]
    if delivery != "preview":
        steps.append(calls((TOOL, request)))
    for index, step in enumerate(steps):
        step["choices"][0]["message"]["tool_calls"][0]["id"] = f"preview-step-{index}"
    rig = Rig(monkeypatch, [*steps, reply(closing)])

    async def mcp(_session, _endpoint, name, args):
        rig.mcp.append((name, args))
        return await tool(name, args)

    monkeypatch.setattr(rig.p, "_mcp_call_tool", mcp)
    result, events = await rig.send(compose_provider_text(goal, skill_id="banner-design-director"), goal=goal)
    assert rig.n == len(steps) + 1 and not rig.paid_mcp()
    if delivery == "invalid-review":
        receipt, = [event for event in events if event.t == "tool_result" and event.name == TOOL]
        assert (TOOL, request) in rig.mcp
        assert receipt.is_error and "artboard review is pending or missing" in receipt.text
        assert result.run["self_check"].get("reason") != "awaiting_input"
        return
    assert rig.mcp == expected
    assert result.run["self_check"] == {"self_check": "skip", "reason": "awaiting_input"}
    assert [event.text for event in events if event.t == "delta"] == [closing]
    preview_result, = [event for event in events if event.t == "tool_result" and event.name == "view_canvas"]
    assert not preview_result.is_error
    if delivery == "premature-export":
        receipt, = [event for event in events if event.t == "tool_result" and event.name == TOOL]
        assert not receipt.is_error


@pytest.mark.parametrize("extra", [None, "get_canvas", "add_text", "export_artboard", "generate_image"])
async def test_preview_refresh_corrects_a_stale_preview_before_closing(monkeypatch, extra):
    preview = io.BytesIO()
    Image.new("RGB", (32, 18), "white").save(preview, "PNG")
    image_url = "data:image/png;base64," + base64.b64encode(preview.getvalue()).decode("ascii")
    title = "shape:title"
    view = ("view_canvas", {"ids": [FRAME]})
    operations = [
        ("create_frame", {"width": 2048, "height": 1152}),
        ("add_text", {"frame": FRAME, "text": "标题"}),
        view,
        ("style_text", {"id": title, "font_size": 48}),
    ]
    premature, closing = "终稿已经导出交付。", "已更新整板预览，等你确认后再导出。"
    steps = [*[calls(operation) for operation in operations], reply(premature)]
    if extra is None:
        steps.extend([calls(view), reply(premature)])
    else:
        extra_args = {"get_canvas": {}, "add_text": {"frame": FRAME, "text": "额外写入"},
                      "export_artboard": REQUEST, "generate_image": {"prompt": "不应生成"}}
        batch = calls(view, (extra, extra_args[extra]))
        batch["choices"][0]["message"]["content"] = premature
        steps.append(batch)
    for index, step in enumerate(steps):
        for j, call in enumerate(step["choices"][0]["message"]["tool_calls"]):
            call["id"] = f"refresh-{index}-{j}"
    receipts = {"create_frame": {"id": FRAME}, "add_text": {"id": title}, "style_text": {"updated": [title]}}

    def mcp(name, _args, _index):
        if name == "view_canvas":
            return json.dumps({"id": FRAME, "width": 32, "height": 18}), [image_url]
        return json.dumps(receipts[name])

    rig = Rig(monkeypatch, steps, mcp=mcp)
    result, events = await rig.send(compose_provider_text(PREVIEW_ZH, skill_id="banner-design-director"),
                                    goal=PREVIEW_ZH)
    assert rig.n == len(steps)
    correction, = [message["content"] for message in rig.requests[len(operations) + 1]
                   if message["role"] == "user" and isinstance(message["content"], str)
                   and "view_canvas" in message["content"] and FRAME in message["content"]]
    assert "generate_image" not in correction
    assert not rig.paid_mcp()
    if extra is not None:
        assert rig.mcp == operations
        assert stop_of(result)["code"] == "stuck:self_check_failed"
        assert not any(event.t == "delta" for event in events)
        return
    assert rig.mcp == [*operations, view]
    assert result.run["self_check"] == {"self_check": "skip", "reason": "awaiting_input"}
    assert [event.text for event in events if event.t == "delta"] == [closing]


@pytest.mark.parametrize("case", ["ready", "wrong-target", "crop", "unreviewed-edit", "failed-edit", "failed-export", "no-wait"])
def test_preview_before_export_requires_a_current_whole_artboard_preview(case):
    goal = "Show me a preview. Wait for my confirmation before exporting the artboard as a PNG."

    def tool(name, call, args, receipt, status="success"):
        return [
            {"type": "tool_use", "name": name, "id": call, "input": args},
            {"type": "tool_result", "name": name, "id": call, "status": status, "text": json.dumps(receipt)},
        ]

    target = "shape:other" if case == "wrong-target" else FRAME
    args = {"ids": [target]}
    if case == "crop":
        args["crop"] = {"x": 0, "y": 0, "width": 32, "height": 18}
    blocks = tool("create_frame", "frame", {}, {"id": FRAME})
    blocks += tool("view_canvas", "preview", args, {"id": target, "width": 32, "height": 18})
    if case in ("unreviewed-edit", "failed-edit"):
        status = "error" if case == "failed-edit" else "success"
        blocks += tool("add_shape", "edit", {"frame": FRAME}, {"id": "shape:editable"}, status)
    if case == "failed-export":
        blocks += export_blocks(result_status="error")
    if case == "no-wait":
        goal = "Show me a preview and export the artboard as a PNG."
    result = check(goal, blocks)
    assert result.awaiting_input is (case == "ready")
    if case == "no-wait":
        assert result.applies and not result.passed


@pytest.mark.parametrize("change,after_refresh", [
    ("style-text", True), ("delete-batch-child", True), ("two-boards", True),
    ("unknown-style", False), ("unknown-delete", False), ("delete-frame", False),
    ("incomplete-result", False), ("move-out-of-frame", False),
    ("late-preview", True), ("move-between-boards", False), ("resize-frame", True),
    ("group-loose-child", True), ("unplaced-child", False),
])
def test_preview_revision_tracks_edited_artboard_layers(change, after_refresh):
    goal = "Show me a preview. Wait for my approval before exporting the artboard as a PNG."
    blocks = []
    text_id, vector_id, other_frame = "shape:title", "shape:vector", "shape:other-board"

    def tool(name, args, receipt):
        call = f"revision-{len(blocks)}"
        blocks.extend([
            {"type": "tool_use", "name": name, "id": call, "input": args},
            {"type": "tool_result", "name": name, "id": call, "status": "success", "text": json.dumps(receipt)},
        ])

    def preview(frame):
        tool("view_canvas", {"ids": [frame]}, {"id": frame, "width": 320, "height": 180})

    if change in ("group-loose-child", "unplaced-child"):
        tool("add_text", {"text": "Title"}, {"id": text_id})
        children = [text_id] if change == "group-loose-child" else []
        tool("create_frame", {"children": children}, {"id": FRAME})
        preview(FRAME)
        assert check(goal, blocks).awaiting_input is after_refresh
        return

    tool("create_frame", {}, {"id": FRAME})
    tool("add_text", {"frame": FRAME, "text": "Title"}, {"id": text_id})
    tool("add_shape", {"kind": "rect", "frame": FRAME, "items": [
        {"x": 0, "y": 0, "width": 20, "height": 20}, {"x": 20, "y": 0, "width": 20, "height": 20},
    ]}, {"shapes": [vector_id, "shape:second-vector"]})
    if change in ("two-boards", "move-between-boards"):
        tool("create_frame", {}, {"id": other_frame})
        preview(other_frame)
    preview(FRAME)
    assert check(goal, blocks).awaiting_input

    if change == "late-preview":
        preview(FRAME)
        late_result = blocks.pop()
        tool("update_shapes", {"updates": [{"id": text_id, "color": "#112233"}]}, {"updated": [text_id]})
        blocks.append(late_result)
    elif change in ("style-text", "two-boards", "unknown-style", "incomplete-result"):
        target = "shape:unknown" if change == "unknown-style" else text_id
        tool("style_text", {"id": target, "font_size": 48}, {"updated": [] if change == "incomplete-result" else [target]})
    elif change in ("move-out-of-frame", "move-between-boards"):
        destination = other_frame if change == "move-between-boards" else None
        tool("update_shapes", {"updates": [{"id": text_id, "frame": destination}]}, {"updated": [text_id]})
    elif change == "resize-frame":
        tool("update_shapes", {"updates": [{"id": FRAME, "width": 1920, "height": 1080}]}, {"updated": [FRAME]})
    else:
        target = {"delete-batch-child": vector_id, "unknown-delete": "shape:unknown", "delete-frame": FRAME}[change]
        tool("delete_shapes", {"ids": [target]}, {"deleted": [target]})

    assert not check(goal, blocks).awaiting_input
    if change != "delete-frame":
        preview(FRAME)
        assert check(goal, blocks).awaiting_input is after_refresh
    if change == "move-between-boards":
        preview(other_frame)
        assert check(goal, blocks).awaiting_input


@pytest.mark.parametrize("goal", [
    "Generate one image. Deliver the artboard as a PNG.",
    "生成一张图片。交付画板为 1× PNG。",
])
def test_png_delivery_wording_keeps_both_requirements(goal):
    assert not check(goal, gen_blocks(1)).passed
    assert check(goal, gen_blocks(1) + export_blocks(), canvas_export_revisions=LIVE).passed


async def test_mixed_empty_reply_rechecks_generated_image(monkeypatch, saved_export_png):
    _, receipt = saved_export_png()
    full_reads = iter([[{"id": "shape:0-0", "type": "image"}], []])

    def mcp(name, args, _index):
        if name == TOOL:
            return json.dumps(receipt)
        assert name == "get_canvas"
        return json.dumps(live_artboard() if args else {"shapes": next(full_reads)})

    # Supply the completed generation as history without dispatching a paid tool.
    original = agent_loop.sc_mod.check
    def check_history(goal, blocks, *args, **kwargs):
        return original(goal, gen_blocks(1) + list(blocks or []), *args, **kwargs)

    monkeypatch.setattr(agent_loop.sc_mod, "check", check_history)
    rig = Rig(monkeypatch, [calls((TOOL, REQUEST)), reply("")], mcp=mcp)
    result, _ = await rig.send("Generate one image. Export the artboard as a PNG.")
    assert stop_of(result)["code"] == "stuck:self_check_failed"
    assert not rig.paid_mcp()


@pytest.mark.parametrize("goal", [
    "請做一張原生可編輯海報，交付單張 1× PNG，尺寸 1080×1080。",
    "請做一張原生可編輯海報，交付單張 1× PNG，另外交付兩張 PNG。",
    GOAL + "另做一张封面图。", GOAL + "另交付一段 10 秒视频。",
])
async def test_export_hint_is_transient_and_cannot_complete_a_read_loop(monkeypatch, goal, saved_export_png):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    _, receipt = saved_export_png()

    def mcp(name, args, _):
        data = {TOOL: receipt, "create_frame": {"id": FRAME}, "get_canvas": live_artboard()}
        return json.dumps(data[name])

    steps = [calls(("create_frame", REQUEST)), calls((TOOL, REQUEST)), *(calls(("get_canvas", {})) for _ in range(4))]
    rig = Rig(monkeypatch, steps, mcp=mcp, store=SqliteRunStore())
    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL, "create_frame"})
    result, events = await rig.send(goal)
    assert stop_of(result)["code"] == "stuck:repeat"
    hint = "应用会核对画板修订"
    assert "指定的回复格式" in rig.requests[2][0]["content"]
    assert [i for i, request in enumerate(rig.requests) if hint in request[0]["content"]] == [2]
    assert json.loads(rig.requests[2][-1]["content"]) == receipt
    assert hint not in json.dumps(rig.store.get_run(result.run["run_id"])["state"], ensure_ascii=False)
    assert not any(event.t == "delta" or hint in event.text for event in events)


@pytest.mark.parametrize("correct", [False, True], ids=["background-only", "reexport-with-motif"])
async def test_native_geometry_export_requires_a_motif(monkeypatch, saved_export_png, correct):
    goal = "Use only native shapes and editable text. Create a banner with a geometric motif. Export the artboard as a PNG."
    frame_id, request = FRAME, REQUEST
    frame = {**request, "type": "frame", "x": 0, "y": 0}
    background = {"frame": frame_id, "kind": "rect", "x": 0, "y": 0, "width": 2048, "height": 1152}
    title = {"frame": frame_id, "text": "Banner", "x": 64, "y": 64, "width": 320}
    motif = {"frame": frame_id, "kind": "ellipse", "x": 900, "y": 400, "width": 240, "height": 240}
    _, initial = saved_export_png()
    _, updated = saved_export_png("with-motif.png", color="#A38E95")
    receipts = [{**initial, **request}, {**updated, **request, "content_revision": "c" * 64}]
    drawn = False

    def mcp(name, args, _index):
        nonlocal drawn
        receipt = receipts[int(drawn)]
        if name == TOOL:
            assert args == request
            return json.dumps(receipt)
        if name == "get_canvas":
            assert args == {"export_revisions_for": [frame_id], "_verify_motif": frame_id}
            return json.dumps({"shapes": [frame], "export_revisions": {frame_id: {
                **request, "content_revision": receipt["content_revision"], "has_motif_layer": drawn,
            }}})
        if name == "create_frame":
            return json.dumps({"id": frame_id})
        drawn |= name == "add_shape" and args["kind"] == "ellipse"
        return json.dumps({"id": "shape:" + args.get("kind", "title")})

    operations = [("create_frame", {key: frame[key] for key in ("x", "y", "width", "height")}),
                  ("add_shape", background), ("add_text", title), (TOOL, request)]
    if correct:
        operations.extend([("add_shape", motif), (TOOL, request)])
    closing = "The banner was exported as a PNG."
    steps = [calls(operation) for operation in operations]
    if correct:
        steps[3] = calls(operations[3], ("view_canvas", {"ids": [frame_id]}))
    rig = Rig(monkeypatch, [*steps, reply(closing)], mcp=mcp)
    events = []

    async def emit(event):
        events.append(event)

    turn = local_llm.TurnRequest(chat_id="c", user_text=goal, goal_text=goal, lang="en", model="m",
                                 mcp_endpoint="http://x/mcp", run_mode="interactive")
    result = await rig.p.send(turn, emit, local_llm.TurnHandle())
    assert stop_of(result)["code"] == ("done" if correct else "stuck:self_check_failed")
    assert result.run["self_check"]["self_check"] == ("pass" if correct else "fail")
    assert [event.text for event in events if event.t == "delta"] == ([closing] if correct else [])
    hint = rig.requests[4][0]["content"].removeprefix(rig.requests[3][0]["content"])
    assert frame_id in hint and "add_shape" in hint and "export_artboard" in hint
    assert ("get_canvas", {}) not in rig.mcp and not rig.paid_mcp()
    if correct:
        assert frame_id not in rig.requests[-1][0]["content"]
    else:
        assert result.run["self_check"]["missing_motif_frame"] == frame_id


def test_motif_requires_explicit_subject_and_current_layer_evidence():
    blocks = [{"type": "tool_result", "name": "create_frame", "status": "success", "text": json.dumps({"id": FRAME})}]
    blocks += export_blocks()
    goal = "只用原生画板的独立几何图层和可编辑文字。加入层叠的几何主体。导出画板为 PNG。"
    unavailable = check(goal, blocks, canvas_export_revisions=LIVE)
    assert not unavailable.passed and not unavailable.canvas_checked and not unavailable.missing_motif_frame
    missing = {FRAME: ArtboardState(LIVE[FRAME].size, CURRENT_REVISION, has_motif_layer=False)}
    assert check(goal, blocks, canvas_export_revisions=missing).missing_motif_frame == FRAME
    for clause in ("不要加入几何主体", "使用几何字体", "Use a plain background without a geometric motif",
                   "标题示例「加入层叠的几何主体」"):
        assert check(goal.replace("加入层叠的几何主体", clause), blocks, canvas_export_revisions=missing).passed
    assert check(goal, export_blocks(), canvas_export_revisions=missing).passed


FRENCH_TITLE_PROMPT = (
    "仅用原生形状和可编辑文字。制作一张横幅，画面只用法语。标题写«\u202fNuit d’été\u202f»。导出画板为 1× PNG。"
)


@pytest.mark.parametrize(("prompt", "created", "attempt", "passed"), [
    pytest.param('Use only native shapes and editable text. Create one banner. Title: "Juniper Signal". '
                 "Export the artboard as a 1× PNG.", True, None, False, id="missing-english-title"),
    pytest.param("仅用原生形状和可编辑文字。制作一张横幅。标题写「雨杉信标」。"
                 "导出画板为 1× PNG。", True, "雨衫信标", False, id="misspelled-chinese-title"),
    pytest.param(FRENCH_TITLE_PROMPT, True, "夏夜", False, id="french-guillemet-title-translated"),
    pytest.param(FRENCH_TITLE_PROMPT, True, "Nuit d’été", True, id="french-guillemet-title-verified"),
    pytest.param('Use only native shapes and editable text. Create one banner. Title example: "Juniper Signal". '
                 "Export the artboard as a 1× PNG.", True, None, True, id="quoted-example"),
    pytest.param('Use only native shapes and editable text. Title: "A" or "B". Export the artboard as PNG.',
                 True, None, True, id="do-not-choose"),
    pytest.param('Use only native shapes and editable text. Title: "Juniper Signal". '
                 'Export the existing artboard as a 1× PNG.', False, None, True, id="existing-artboard"),
    pytest.param('仅用原生图层。导出画板为 PNG。\n[Attached file] 标题写「外部样例」。',
                 True, None, True, id="attachment"),
])
def test_native_export_requires_an_assigned_editable_title(prompt, created, attempt, passed):
    blocks = []
    title_id = "shape:assigned-title"
    if created:
        blocks.extend([
            {"type": "tool_use", "name": "create_frame", "id": "create",
             "input": {"width": REQUEST["width"], "height": REQUEST["height"]}},
            {"type": "tool_result", "name": "create_frame", "id": "create", "status": "success",
             "text": json.dumps({"id": FRAME})},
        ])
    if attempt is not None:
        blocks.extend([
            {"type": "tool_use", "name": "add_text", "id": "title", "input": {"frame": FRAME, "text": attempt}},
            {"type": "tool_result", "name": "add_text", "id": "title", "status": "success",
             "text": json.dumps({"id": title_id})},
        ])
    verified = {title_id} if passed and attempt is not None else None
    result = check(prompt, blocks + export_blocks(), canvas_export_revisions=LIVE, verified_text_ids=verified)
    assert result.from_native_export and result.exported_artboards == 1 and result.canvas_checked
    assert (result.failed_text_frame_ids, result.passed) == ([] if passed else [FRAME], passed)
    if verified:
        assert result.text_replacements == {title_id: TextReplacement(attempt, FRAME)}


@pytest.mark.parametrize("case", ["ignored", "not-reexported", "unverified", "corrected"])
async def test_assigned_title_correction_uses_existing_layer(monkeypatch, saved_export_png, case):
    goal = "只用原生图层和可编辑文字。标题写「漫游电台」，导出画板为 PNG。"
    repair = case == "corrected"
    layer = "shape:radio"
    path, receipt = saved_export_png()
    # Nonuniform test fixture for the separate blank-PNG guard. Not a visual check.
    with Image.open(path) as png:
        pixels = png.copy()
    pixels.putpixel((60, 80), (0, 0, 0))
    pixels.save(path)
    receipt["sha256"] = sha256(path.read_bytes()).hexdigest()
    corrected = False

    def mcp(name, args, _index):
        nonlocal corrected
        if name == "update_shapes":
            corrected = True
            return json.dumps({"updated": [layer]})
        revision = "d" * 64 if corrected else CURRENT_REVISION
        if name == TOOL:
            return json.dumps({**receipt, "content_revision": revision})
        if name == "get_canvas":
            canvas = live_artboard()
            canvas["export_revisions"][FRAME]["content_revision"] = revision
            if corrected and case != "not-reexported":
                assert args["_verify_texts"] == [{"id": layer, "text": "漫游电台", "frame_id": FRAME}]
                canvas["verified_text_ids"] = [layer] if repair else []
            return json.dumps(canvas)
        return json.dumps({"id": FRAME if name == "create_frame" else layer})

    actions = [("create_frame", {"width": 2048, "height": 1152}),
               ("add_text", {"frame": FRAME, "text": "慢游电台"}), (TOOL, REQUEST)]
    if case != "ignored":
        actions.append(("update_shapes", {"updates": [{"id": layer, "text": "漫游电台"}]}))
        if case != "not-reexported":
            actions.append((TOOL, REQUEST))
    steps = [calls(action) for action in actions]
    for i, step in enumerate(steps):
        step["choices"][0]["message"]["tool_calls"][0]["id"] = f"radio-{i}"
    rig = Rig(monkeypatch, [*steps, reply("已交付。")], mcp=mcp)
    result, events = await rig.send(goal)
    assert stop_of(result)["code"] == ("done" if repair else "stuck:self_check_failed")
    assert [e.text for e in events if e.t == "delta"] == (["已交付。"] if repair else [])
    assert not rig.paid_mcp() and rig.n == len(steps) + 1
    hints = [i for i, req in enumerate(rig.requests) if "update_shapes" in req[0]["content"] and FRAME in req[0]["content"]]
    assert hints == ([3, 5] if case == "unverified" else [3])


@pytest.mark.parametrize("change", ["none", "moved", "another-frame", "outline", "same-id"])
async def test_hidden_rectangles_prompt_one_visual_check(monkeypatch, change):
    colors = ("#345678", "#AAAA33", "#AA5544", "#BBDDEE")
    shapes = [dict(kind="rect", frame=FRAME, x=0, y=20, width=80, height=40, fill=c) for c in colors]
    shapes[1].update({"moved": {"x": 1}, "another-frame": {"frame": "shape:other"},
                      "outline": {"fill": "none"}}.get(change, {}))

    def mcp(name, args, index):
        return json.dumps({"id": "shape:one" if change == "same-id" else f"shape:{index}"})

    rig = Rig(monkeypatch, [*(calls(("add_shape", a)) for a in shapes), reply("完成。")], mcp=mcp)
    result, events = await rig.send("排列画板中的色块")
    assert stop_of(result)["code"] == "done"
    marker = "同一画板连续三个实色矩形"
    hints = [i for i, req in enumerate(rig.requests) if marker in req[-1]["content"]]
    assert hints == ([3] if change == "none" else [])
    assert not any(marker in e.text for e in events)


@pytest.mark.parametrize("case", ["covered", "outside", "cut", "spare-box", "visible"])
async def test_title_pixels_inside_the_export(monkeypatch, saved_export_png, case):
    board = dict(REQUEST, type="frame", x=-321, y=170)
    x = 2200 if case == "outside" else 100
    y = 1060 if case in ("cut", "spare-box") else 240
    ink, sid = "#193451", "shape:headline"
    layer = dict(id=sid, frame=FRAME, type="ca-text", x=x + board["x"], y=y + board["y"],
                 width=140, height=130, text_color=ink)
    path, receipt = saved_export_png()
    with Image.open(path) as source:
        image = source.copy()
    draw = ImageDraw.Draw(image)
    draw.ellipse((900, 100, 1500, 700), fill="#983150")  # Artwork outside the text box.
    if case != "covered":
        draw.rectangle((x, y, x + 80, y + 12), fill=ink)
        draw.rectangle((x + 34, y, x + 46, y + (112 if case == "cut" else 66)), fill=ink)
    image.save(path)
    receipt["sha256"] = sha256(path.read_bytes()).hexdigest()

    def mcp(name, args, _):
        if name == "get_canvas":
            if "ids" in args:
                return json.dumps({"shapes": [board, layer]})
            return json.dumps(dict(live_artboard(), verified_text_ids=[sid]))
        return json.dumps({"create_frame": {"id": FRAME}, "add_text": {"id": sid}, TOOL: receipt}[name])

    rig = Rig(monkeypatch, [calls(("create_frame", {"width": 2048, "height": 1152})),
                            calls(("add_text", dict(frame=FRAME, text="T", x=x, y=y, color=ink))),
                            calls((TOOL, REQUEST)), reply("已导出。")], mcp=mcp)
    result, events = await rig.send("只用原生形状和可编辑文字。标题写「T」。导出画板为 PNG。")
    passed = case in ("visible", "spare-box")
    assert stop_of(result)["code"] == ("done" if passed else "stuck:self_check_failed")
    assert [e.text for e in events if e.t == "delta"] == (["已导出。"] if passed else [])
    assert ("遮挡" in rig.requests[-1][0]["content"]) is not passed
    assert [a for n, a in rig.mcp if n == "get_canvas" and "ids" in a] == [{"ids": [FRAME, sid]}]
    assert rig.n == 4 and not rig.paid_mcp()


@pytest.mark.parametrize("prompt", ["等我复核后导出这张画板的 PNG。", "暂不导出，标题写成「校对后导出 PNG」。"])
def test_proofread_is_not_permission_to_export(prompt):
    assert not check(prompt, []).from_native_export


def test_preview_waits_for_user_proofreading():
    assert deferred_preview_export("先给我看预览，等我复核后再导出这张画板。") == "这张画板"
