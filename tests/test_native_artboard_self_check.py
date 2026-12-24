"""Accept only persisted PNG export receipts backed by an editable live artboard."""

import json
from hashlib import sha256

import folder_paths
import pytest
from PIL import Image

from ComfyArt.bot import agent_loop, local_llm
from ComfyArt.bot.self_check import ArtboardState, TextReplacement, check, missing_note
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


@pytest.mark.parametrize("frame_map", [None, {}, {FRAME: ArtboardState((2048, 1153), CURRENT_REVISION)}])
def test_file_receipt_needs_a_live_frame_with_same_size(frame_map):
    sc = check(GOAL, export_blocks(), canvas_ids={FRAME}, canvas_export_revisions=frame_map)
    assert sc.exported_artboards == 1 and sc.generated == sc.placed == 0 and sc.missing == 1
    assert sc.canvas_checked is (frame_map is not None) and not sc.passed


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


def test_split_pages_need_one_current_png_per_page():
    blocks, live = [], {}
    for index in range(3):
        frame = f"shape:page{index}"
        request = {**REQUEST, "id": frame}
        receipt = {**CURRENT_RECEIPT, **request, "url": RECEIPT["url"].replace("final", f"page{index}")}
        blocks += export_blocks(receipt, request=request, call=f"export{index}")
        live[frame] = LIVE[FRAME]

    def verify(goal, history):
        return agent_loop._check_delivery(goal, history, canvas_export_revisions=live)

    repeat = export_blocks(receipt, request=request, call="again")
    for goal in ("请把这三页分别导出为 PNG。", "Export the three slides as separate PNGs.",
                 "Export three separate 2048x1152 PNGs.",
                 "请将三个语言版本分别导出为 PNG。", "请导出三种语言各一张 PNG。",
                 "Export the three localized versions as separate 2048x1152 PNGs.",
                 "Export 3 versions as separate PNGs at 2048x1152.",
                 "Export one PNG for each of the three languages.",
                 "Export three languages, one PNG per language."):
        assert verify(goal, blocks[:2]).missing == 2
        assert verify(goal, blocks[2:] + repeat).missing == 1
        assert verify(goal, blocks).passed
    for single in ("请将第3页导出为 PNG。", "Export three pages as one PNG.",
                   "Export three pages as separate PNGs or as one composite PNG.",
                   "请导出一张三语海报 PNG。", "Export three versions as one PNG.",
                   "Export three languages as separate PNGs or one combined PNG."):
        assert verify(single, blocks[:2]).passed


def test_separate_side_exports_need_two_current_frames():
    back = {**REQUEST, "id": "shape:reverse"}
    live = {**LIVE, back["id"]: LIVE[FRAME]}
    front = export_blocks()
    receipt = {**CURRENT_RECEIPT, **back, "url": CURRENT_RECEIPT["url"].replace("final.png", "back.png")}
    both = front + export_blocks(receipt, request=back, call="back")

    def verify(prompt, blocks):
        return agent_loop._check_delivery(prompt, blocks, canvas_export_revisions=live)

    split = "Export the front and back as separate PNGs"
    assert verify(split + " or as one composite PNG.", front).passed
    assert verify("请将正面和背面一起导出为一张 PNG。", front).passed
    for prompt in (split, "请将正面和背面分别导出为 PNG。", "请导出正反面各一张 PNG。"):
        assert verify(prompt, front).missing == 1
        assert verify(prompt, front + export_blocks(call="again")).missing == 1
        assert verify(prompt, both).passed
    live[back["id"]] = ArtboardState((2048, 1152), "c" * 64)
    assert verify(split, both).stale_export_ids == [back["id"]]
    assert not verify(split, both).passed


def test_unnamed_exports_fill_each_size_once_per_request():
    goal = "Export two PNGs at 1080x1080 and 2048x1152."
    square = {"id": "shape:square", "width": 1080, "height": 1080}
    blocks = export_blocks() + export_blocks({**CURRENT_RECEIPT, **square}, request=square, call="square")
    live = {**LIVE, square["id"]: ArtboardState((1080, 1080), CURRENT_REVISION)}
    result = agent_loop._check_delivery(goal, blocks, canvas_export_revisions=live)
    assert result.passed and result.placed_ids == [square["id"], FRAME]
    single = "请导出 2048×1152 的 PNG，并使用 1080×1080 的参考图。"
    assert agent_loop._check_delivery(single, blocks, canvas_export_revisions=live).placed_ids == [FRAME]
    assert not agent_loop._check_delivery(single, blocks[2:], canvas_export_revisions=live).passed
    listed = "Export PNGs at 2048x1152 and 1080x1080 using the 720x900 reference image."
    pending = agent_loop._check_delivery(listed, blocks[:2], canvas_export_revisions=live)
    assert agent_loop._missing_export_sizes(listed, pending) == "2. 1080×1080"
    assert agent_loop._check_delivery(listed, blocks, canvas_export_revisions=live).passed
    for suffix in (" as JPG.", " and a 720x900 PNG."):
        extra = listed[:-1] + suffix
        assert agent_loop._export_targets(extra) == extra
    for listed in ("Export PNGs at 1080x1080 and 2048x1152.", "请导出 PNG，尺寸为 1080×1080 和 2048×1152。"):
        partial = agent_loop._check_delivery(listed, blocks[:2], canvas_export_revisions=live)
        assert partial.missing == 1 and agent_loop._missing_export_sizes(listed, partial) == "1. 1080×1080"
        done = agent_loop._check_delivery(listed, blocks, canvas_export_revisions=live)
        assert done.passed and done.placed_ids == [square["id"], FRAME]
    for ambiguous in ("Export one PNG at 1080x1080 and 2048x1152.", "Export PNGs at 1080x1080 or 2048x1152."):
        assert not agent_loop._check_delivery(ambiguous, blocks, canvas_export_revisions=live).passed
    split = goal.replace("two PNGs", "two pages as separate PNGs")
    assert agent_loop._check_delivery(split, blocks, canvas_export_revisions=live).passed
    for separator in (" or ", " instead of "):
        assert not agent_loop._check_delivery(goal.replace(" and ", separator), blocks, canvas_export_revisions=live).passed

    pair = "Export a 1080x1080 PNG and a 1080x1080 PNG."
    pending = agent_loop._check_delivery(pair, blocks, canvas_export_revisions=live)
    assert not pending.passed and agent_loop._missing_export_sizes(pair, pending) == "2. 1080×1080"
    batch = "请导出两张 1080×1080 PNG 和一张 2048×1152 PNG。"
    pending = agent_loop._check_delivery(batch, blocks, canvas_export_revisions=live)
    assert pending.missing == 1 and agent_loop._missing_export_sizes(batch, pending) == "2. 1080×1080"

    triple = "请导出三张 PNG，尺寸为 1080×1080、2048×1152 和 1080×1080。"
    pending = agent_loop._check_delivery(triple, blocks, canvas_export_revisions=live)
    assert pending.placed_ids == [square["id"], FRAME]
    assert pending.missing == 1 and "1080×1080" in agent_loop._native_export_pause_note(pending, "zh", triple)
    extra = {**square, "id": "shape:extra"}
    blocks += export_blocks({**CURRENT_RECEIPT, **extra}, request=extra, call="extra")
    live[extra["id"]] = live[square["id"]]
    assert agent_loop._check_delivery(pair, blocks, canvas_export_revisions=live).passed
    assert agent_loop._check_delivery(batch, blocks, canvas_export_revisions=live).placed_ids == [
        square["id"], extra["id"], FRAME]
    result = agent_loop._check_delivery(triple, blocks, canvas_export_revisions=live)
    assert result.passed and result.placed_ids == [square["id"], FRAME, extra["id"]]
    live[square["id"]] = ArtboardState((1080, 1080), "c" * 64)
    assert agent_loop._check_delivery(goal, blocks, canvas_export_revisions=live).passed
    assert not agent_loop._check_delivery(triple, blocks, canvas_export_revisions=live).passed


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


@pytest.mark.parametrize("mode", ["alias", "separate", "named-only", "revised"])
async def test_export_set_counts_distinct_current_files(monkeypatch, saved_export_png, mode):
    _, first = saved_export_png()
    second = {**REQUEST, "id": "shape:second"}
    if mode == "separate":
        _, other = saved_export_png("copy.png")
        assert other["sha256"] == first["sha256"]
    else:
        other = {**first, "url": "/api/view?type=input&subfolder=comfyart&filename=%66inal.png"}
    prompt = ("Export artboard shape:second as a PNG." if mode == "named-only"
              else "Export two PNGs from artboards shape:comparison and shape:second.")

    def mcp(name, args, _index):
        if name == TOOL:
            return json.dumps(first if args == REQUEST else {**other, **second})
        assert name == "get_canvas"
        live = live_artboard()
        revisions = live["export_revisions"]
        revisions[second["id"]] = dict(revisions[FRAME])
        if mode == "revised":
            revisions[FRAME]["content_revision"] = "c" * 64
        live["shapes"].append({**second, "type": "frame"})
        return json.dumps(live)

    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL})
    rig = Rig(monkeypatch, [calls((TOOL, REQUEST), (TOOL, second)), reply("Export complete.")], mcp=mcp)
    result, events = await rig.send(prompt)
    summary = result.run["self_check"]
    passed = mode in ("separate", "named-only")
    assert stop_of(result)["code"] == ("done" if passed else "stuck:self_check_failed")
    assert not rig.paid_mcp() and rig.n == 2
    assert bool([e for e in events if e.t == "delta"]) == passed
    assert summary["placed"] == (2 if mode == "separate" else 1)
    if mode == "alias":
        assert summary["missing"] == 1 and summary["unavailable_export_ids"] == [second["id"]]
    elif mode != "separate":
        assert summary["placed_ids"] == [second["id"]]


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


@pytest.mark.parametrize("goal", [
    "Generate one image. Deliver the artboard as a PNG.",
    "生成一张图片。交付画板为 1× PNG。",
])
def test_png_delivery_wording_keeps_both_requirements(goal):
    assert not check(goal, gen_blocks(1)).passed
    assert check(goal, gen_blocks(1) + export_blocks(), canvas_export_revisions=LIVE).passed


@pytest.mark.parametrize("state", ["present", "deleted", "other-page", "unavailable"])
async def test_mixed_empty_reply_rechecks_generated_image(monkeypatch, saved_export_png, state):
    _, receipt = saved_export_png()
    reads = 0

    def mcp(name, args, _index):
        nonlocal reads
        if name == TOOL:
            return json.dumps(receipt)
        assert name == "get_canvas"
        if "export_revisions_for" in args:
            return json.dumps(live_artboard())
        if not args:
            return json.dumps({"page": "page:one", "shapes": [{"id": FRAME}], "truncated": True, "next_offset": 1})
        assert args == {"page": "page:one", "offset": 1}
        reads += 1
        if reads > 1 and state == "unavailable":
            return "[tool error] disconnected"
        present = reads == 1 or state != "deleted"
        page = "page:two" if reads > 1 and state == "other-page" else "page:one"
        return json.dumps({"page": page, "shapes": [{"id": "shape:0-0", "type": "image"}] if present else []})

    # Supply the completed generation as history without dispatching a paid tool.
    original = agent_loop.sc_mod.check
    def check_history(goal, blocks, *args, **kwargs):
        return original(goal, gen_blocks(1) + list(blocks or []), *args, **kwargs)

    monkeypatch.setattr(agent_loop.sc_mod, "check", check_history)
    rig = Rig(monkeypatch, [calls((TOOL, REQUEST)), reply("")], mcp=mcp)
    result, _ = await rig.send("Generate one image. Export the artboard as a PNG.")
    assert reads == 2
    assert stop_of(result)["code"] == ("done" if state == "present" else "stuck:self_check_failed")
    assert not rig.paid_mcp()


async def test_live_lookup_includes_both_still_and_video(monkeypatch):
    history = gen_blocks(1) + [
        {"type": "tool_use", "name": "generate_video", "input": {}},
        {"type": "tool_result", "name": "generate_video", "text": '{"ids":["v"]}'},
        {"type": "tool_result", "name": "wait_generation",
         "text": '{"results":[{"id":"v","status":"done","shapes":["shape:v"]}]}'},
    ]
    original = agent_loop.sc_mod.check

    def check_history(goal, blocks, *args, **kwargs):
        return original(goal, history + list(blocks or []), *args, **kwargs)

    def mcp(name, args, _index):
        return json.dumps({"shapes": [{"id": sid} for sid in args.get("ids", [])]})

    monkeypatch.setattr(agent_loop.sc_mod, "check", check_history)
    rig = Rig(monkeypatch, [reply("Delivered.")], mcp=mcp)
    result, _ = await rig.send("Generate an image and a video.")
    assert rig.mcp and all(name == "get_canvas" and set(args["ids"]) == {"shape:0-0", "shape:v"}
                           for name, args in rig.mcp)
    assert stop_of(result)["code"] == "done"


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


def test_export_review_points_to_original_results_and_input_positions():
    from types import SimpleNamespace

    def receipt(failed=False, **fields):
        return SimpleNamespace(failed=failed, result=json.dumps(fields))

    batch = [receipt(True, required_text_hidden=[1]), receipt(),
             receipt(required_text_low_contrast=[False, -1, "unsafe", 4, 3, 3],
                     row_text_wrap_risk=[36, 35], row_text_unsafe=[2])]
    limits = [(0, 0), (0, 0), (4, 36), (12, 6)]
    for lang in ("zh", "en"):
        hint = agent_loop._export_followup(batch, lang, partial=True, limits=limits)
        assert hint.count("#3 required_text[3] low_contrast") == 1
        assert "#3 required_rows.ids[35] wrap_risk" in hint
        assert hint.count("#") == 2 and "unsafe" not in hint
    batch.append(receipt(required_text_covered=list(range(12)), row_text_hidden=[5]))
    hint = agent_loop._export_followup(batch, "en", partial=True, limits=limits)
    assert hint.count("#") == 4 and "hidden" in hint and "view_canvas" in hint


def test_partial_export_reviews_only_distinct_successful_boards():
    good = export_blocks({**CURRENT_RECEIPT, "required_text_low_contrast": [0], "layers_checked": True},
                         request={**REQUEST, "required_text": ["unsafe"]})
    other = {**REQUEST, "id": "shape:other"}
    failed = export_blocks({**CURRENT_RECEIPT, **other, "required_image_covered": True},
                           request=other, call="failed", result_status="error")
    blocks = [good[0], failed[0], failed[1], good[1]]
    obs = [agent_loop.StepObservation(TOOL, "", b["text"], agent_loop._result_failed(b)) for b in blocks[2:]]
    batch, frames, partial, limits = agent_loop._export_review_batch(obs, blocks)
    assert partial and frames == {FRAME} and batch == obs
    hint = agent_loop._export_followup(batch, "en", partial=partial, limits=limits)
    assert "#2 required_text[0] low_contrast" in hint and "unsafe" not in hint
    assert "failed" in hint and "3:1" in hint and "view_canvas" in hint
    assert "covers a required image" not in hint and "If all are satisfied" not in hint
    failed[0]["input"] = REQUEST
    assert agent_loop._export_review_batch(obs, blocks) is None


def test_identical_png_warning_tracks_latest_receipt_per_board(saved_export_png):
    from ComfyArt.api.mcp_tools import canvas

    other = {**REQUEST, "id": "shape:encore"}
    saved = {**CURRENT_RECEIPT, **other, "url": RECEIPT["url"].replace("final", "encore")}
    history = export_blocks() + export_blocks(saved, request=other, call="second")
    prompt = "Export two separate PNGs."
    check = agent_loop._check_delivery(prompt, history)
    assert agent_loop._duplicate_png(check, {other["id"]})
    assert not agent_loop._duplicate_png(check, {"shape:unrelated"})
    history += export_blocks({**saved, "sha256": "c" * 64}, request=other, call="corrected")
    assert not agent_loop._duplicate_png(agent_loop._check_delivery(prompt, history), {other["id"]})

    path, original = saved_export_png()
    _, second = saved_export_png("encore.png")
    size = LIVE[FRAME].size
    canvas.verified_artboard_png(second["url"], size)
    Image.new("RGBA", size, "#A49E99").save(path, compress_level=1)
    _, digest = canvas.verified_artboard_png(original["url"], size)
    assert digest != second["sha256"]
    history = export_blocks({**original, "sha256": digest}) + export_blocks(
        {**second, **other}, request=other, call="second")
    assert agent_loop._duplicate_png(agent_loop._check_delivery(prompt, history), {FRAME})


def test_duplicate_hint_considers_spare_boards_per_requested_size():
    def saved(name, side, letter):
        request = {"id": f"shape:{name}", "width": side, "height": side}
        receipt = {**CURRENT_RECEIPT, **request, "sha256": letter * 64,
                   "url": RECEIPT["url"].replace("final", name)}
        return export_blocks(receipt, request=request, call=name)

    prompt = "Export three PNGs at 800x800, 800x800 and 500x500."
    pair = saved("one", 800, "a") + saved("two", 800, "a")
    spare = saved("extra", 500, "b") + saved("small", 500, "c")

    def warns(history, recent):
        check = agent_loop._check_delivery(prompt, history)
        return agent_loop._duplicate_png(check, {f"shape:{recent}"}, text=prompt)

    assert warns(pair + spare, "two")
    assert not warns(pair + spare, "extra")
    assert not warns(pair + spare + saved("third", 800, "d"), "two")
    assert not warns(saved("alt", 500, "b") + saved("small", 500, "b"), "small")


def test_flat_export_hint_requires_decoded_pixels(saved_export_png):
    from types import SimpleNamespace
    from ComfyArt.api.mcp_tools import canvas

    def followup(digest):
        obs = SimpleNamespace(result=json.dumps({**receipt, "sha256": digest, "uniform": True}))
        return agent_loop._export_followup([obs], "en")

    path, receipt = saved_export_png(color="#EFE4D2")
    size = LIVE[FRAME].size
    _, solid = canvas.verified_artboard_png(receipt["url"], size)
    assert "single color" in followup(solid)
    assert "single color" not in followup("e" * 64)
    with Image.open(path) as source:
        art = source.convert("RGBA")
    # Even a single alpha change in the last strip breaks uniformity.
    art.putpixel((art.width - 1, art.height - 1), (*art.getpixel((0, 0))[:3], 0))
    art.save(path)
    _, edited = canvas.verified_artboard_png(receipt["url"], size)
    assert "single color" not in followup(edited)


def test_export_review_checks_transparent_padding_across_strips(saved_export_png):
    from types import SimpleNamespace
    from ComfyArt.api.mcp_tools import canvas

    path, receipt = saved_export_png()
    width, height = 1024, 512

    def check_bounds(w, h):
        # Cross the 256-row strip boundary. Hidden RGB must not count.
        art = Image.new("RGBA", (width, height), (240, 230, 210, 0))
        art.paste((12, 42, 87, 255), (24, 192, 24 + w, 192 + h))
        art.save(path)
        _, digest = canvas.verified_artboard_png(receipt["url"], art.size)
        return digest

    def followup(digest):
        obs = SimpleNamespace(result=json.dumps({"sha256": digest, "small_extent": [1, 1]}))
        return agent_loop._export_followup([obs], "en")

    small = check_bounds(256, 128)
    hint = followup(small)
    assert "256×128 px" in hint and "view_canvas" in hint and "Do not crop automatically" in hint
    assert "If all are satisfied" not in hint
    for digest in (check_bounds(257, 128), check_bounds(256, 129), "not-verified"):
        assert "nontransparent bounds" not in followup(digest)
    assert "256×128 px" in followup(small)


def test_export_review_keeps_coverage_without_pixel_equivalence(saved_export_png):
    from types import SimpleNamespace
    from ComfyArt.api.mcp_tools import canvas

    path, receipt = saved_export_png()

    batch = []

    def extent(image, **options):
        image.save(path, **options)
        _, digest = canvas.verified_artboard_png(receipt["url"], image.size)
        batch.append(SimpleNamespace(result=json.dumps({"sha256": digest})))
        assert canvas.artboard_pixel_keys()[digest] is None
        assert not canvas.uniform_artboard_png(digest)
        return canvas.artboard_small_extent(digest)

    label = Image.new("RGBA", (320, 400), (140, 90, 60, 0))
    label.paste((0, 0, 0, 1), (5, 20, 85, 120))
    assert extent(label, icc_profile=b"profile") == (80, 100)
    label.putpixel((85, 20), (0, 0, 0, 1))
    assert extent(label, icc_profile=b"profile") is None

    indexed = Image.new("P", (320, 400))
    indexed.putpalette([0, 0, 0, 20, 60, 90, 255, 255, 255])
    indexed.putpixel((0, 0), 1)
    indexed.paste(2, (100, 160, 130, 250))
    assert extent(indexed, icc_profile=b"profile", transparency=bytes([0, 0, 1])) == (30, 90)
    hint = agent_loop._export_followup(batch, "en")
    assert "#1 (80×100 px)" in hint and "#3 (30×90 px)" in hint and "#2" not in hint
    batch[0].failed = True
    hint = agent_loop._export_followup(batch, "zh", partial=True)
    assert "#3 (30×90 px)" in hint and "#1" not in hint


def test_series_grid_hint_requires_verified_crossing_rules(saved_export_png):
    from types import SimpleNamespace
    from ComfyArt.api.mcp_tools import canvas

    path, receipt = saved_export_png()
    size = LIVE[FRAME].size

    def hint(digest, series=True):
        obs = SimpleNamespace(result=json.dumps({"sha256": digest, "grid": [9, 9]}))
        return agent_loop._export_followup([obs], "en", series=series)

    image = Image.new("RGB", size, "white")
    for x in (683, 1365):
        image.paste("black", (x - 6, 0, x + 6, size[1]))
    image.save(path)
    _, stripes = canvas.verified_artboard_png(receipt["url"], size)
    assert "grid" not in hint(stripes)
    image.paste("black", (0, 570, size[0], 582))
    # Artwork touches one side of the rule for part of its length.
    image.paste("black", (0, 300, 500, 570))
    image.save(path, icc_profile=b'test profile')
    _, grid = canvas.verified_artboard_png(receipt["url"], size)
    assert canvas.artboard_pixel_keys()[grid] is None
    assert "3×2 grid" in hint(grid) and "If all are satisfied" not in hint(grid)
    assert "grid" not in hint(grid, series=False)
    assert "grid" not in hint("f" * 64)


def test_export_review_flags_wrap_and_label_collision_without_echoing_tool_data():
    from types import SimpleNamespace

    def result(**fields):
        return SimpleNamespace(result=json.dumps(fields))

    for prefix in ("required_text", "row_text"):
        wrap = result(**{f"{prefix}_wrap_risk": [0]})
        overlap = result(**{f"{prefix}_label_overlaps": [1]})
        assert "last word" in agent_loop._export_followup([wrap], "en")
        assert "intersect" in agent_loop._export_followup([overlap], "en")
        hint = agent_loop._export_followup([wrap, overlap, wrap], "zh")
        assert hint.count("末尾") == hint.count("文字框相交") == 1
        assert "view_canvas" in hint and "无需再调用" not in hint

    invalid = result(required_text_wrap_risk=[False, -1, "untrusted"], row_text_label_overlaps="untrusted")
    assert "view_canvas" not in agent_loop._export_followup([invalid], "en")
    mixed = result(required_text_wrap_risk=["untrusted", 0], row_text_label_overlaps=[2])
    hint = agent_loop._export_followup([mixed], "en", partial=True)
    assert "failed" in hint and "last word" in hint and "intersect" in hint and "untrusted" not in hint


def test_required_copy_overflow_requests_visual_check():
    from types import SimpleNamespace

    receipt = {"layers_checked": True, "required_text_overflows": [{"index": 0, "right": 18}]}
    observation = SimpleNamespace(result=json.dumps(receipt))
    assert "view_canvas" in agent_loop._export_followup([observation], "en")
    receipt["required_text_overflows"] = []
    observation.result = json.dumps(receipt)
    assert "view_canvas" not in agent_loop._export_followup([observation], "en")


@pytest.mark.parametrize("batch", [False, True])
async def test_export_hint_lists_only_missing_size_slots(monkeypatch, saved_export_png, batch):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore

    _, receipt = saved_export_png()
    requests = [REQUEST]
    goal = "Export three PNGs at 1080x1080, 2048x1152 and 1080x1080."
    if batch:
        requests.append({**REQUEST, "id": "shape:second"})
        goal = "Export four PNGs at 1080x1080, 2048x1152, 1080x1080 and 2048x1152."

    def mcp(name, args, _):
        if name == TOOL:
            assert args in requests
            warning = {"text_box_overflow_count": 1} if args["id"] == "shape:second" else {}
            return json.dumps({**receipt, **args, **warning})
        assert name == "get_canvas"
        return json.dumps(live_artboard())

    steps = [calls(*[(TOOL, req) for req in requests]), calls(("get_canvas", {})), reply("")]
    rig = Rig(monkeypatch, steps, mcp=mcp, store=SqliteRunStore())
    monkeypatch.setattr(local_llm, "_KNOWN_TOOLS", local_llm._KNOWN_TOOLS | {TOOL})
    result, events = await rig.send(goal)
    before, current, after = [request[0]["content"] for request in rig.requests]
    assert current.startswith(before + "\n\n")
    hint = current[len(before):]
    assert "2048×1152" not in hint
    assert ("view_canvas" in hint) == batch
    assert ("无需再调用 get_canvas" in hint) != batch
    if batch:
        assert "文字框越界" not in after
        assert any('"text_box_overflow_count"' in m.get("content", "") for m in rig.requests[1] if m["role"] == "tool")
    state = json.dumps(rig.store.get_run(result.run["run_id"])["state"], ensure_ascii=False)
    for slot in ("1. 1080×1080", "3. 1080×1080"):
        assert slot in hint
        assert slot not in after and slot not in state
        assert not any(slot in event.text for event in events)


def test_required_visibility_survives_other_board_warnings():
    from types import SimpleNamespace

    def result(**data):
        return SimpleNamespace(result=json.dumps(data))

    layout = result(text_box_overlap_count=1)
    hidden = result(required_text_hidden=[0])
    hint = agent_loop._export_followup([layout, hidden], "zh")
    assert "重叠" in hint and "隐藏" in hint and "view_canvas" in hint
    assert "hidden" in agent_loop._export_followup([result(required_skill_image_hidden=True)], "en")
    clear = result(required_text_hidden=[], required_skill_image_hidden=False)
    assert "view_canvas" not in agent_loop._export_followup([clear], "en")


def test_image_above_copy_requests_review_without_claiming_occlusion():
    from types import SimpleNamespace

    def hint(indices):
        result = json.dumps({"required_text_image_overlaps": indices})
        return agent_loop._export_followup([SimpleNamespace(result=result)], "en")

    assert "view_canvas" not in hint([])
    assert "view_canvas" not in hint("untrusted")
    assert "transparent" in hint([0]) and "view_canvas" in hint([0])
    assert "opaque shape" not in hint([0]) and "untrusted" not in hint(["untrusted"])


def test_covered_copy_prompts_visual_check_without_echoing_tool_data():
    from types import SimpleNamespace

    def hint(indices):
        result = json.dumps({"layers_checked": True, "required_text_covered": indices})
        return agent_loop._export_followup([SimpleNamespace(result=result)], "en")

    assert "view_canvas" not in hint([])
    assert "view_canvas" not in hint("untrusted")
    assert "opaque shape" in hint([0]) and "view_canvas" in hint([0])
    assert "untrusted" not in hint(["untrusted"])


def test_text_review_prompts_for_valid_text_and_row_indices_only():
    from types import SimpleNamespace

    def hint(key, indices, lang="en"):
        receipt = json.dumps({key: indices})
        return agent_loop._export_followup([SimpleNamespace(result=receipt)], lang)

    for key in ("required_text_low_contrast", "row_text_low_contrast",
                "required_text_panel_overlaps", "row_text_panel_overlaps"):
        expected = "3:1" if key.endswith("low_contrast") else "可能只碰到留白"
        assert "view_canvas" in hint(key, [0]) and expected in hint(key, [0], "zh")
        assert "view_canvas" not in hint(key, [False, -1, "untrusted"])
        assert "untrusted" not in hint(key, [1, "untrusted"])
        assert "view_canvas" not in hint(key, [])


def test_required_reference_warnings_reach_the_next_turn():
    from types import SimpleNamespace

    def hint(key, value, lang):
        obs = SimpleNamespace(result=json.dumps({key: value}))
        return agent_loop._export_followup([obs], lang)

    for key, en, zh in (("required_upload_hidden", "hidden", "隐藏"),
                        ("required_image_outside", "outside", "画板外"),
                        ("required_image_covered", "covers a required image", "图片被"),
                        ("required_detail_overlap", "detail_crop", "指定保留区")):
        assert en in hint(key, True, "en") and zh in hint(key, True, "zh")
        assert "view_canvas" in hint(key, True, "en")
        for value in (False, 1, "untrusted"):
            assert "view_canvas" not in hint(key, value, "en")
