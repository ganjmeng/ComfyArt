"""#1137 QA HOLD: the Done line must not show a provider path or a planned lock size.

The frozen paid sheet is 2560×1440. The model wrote 2048×1152 and
openai/gpt-image-2.6-flare/text-to-image. $0 — text rewrite only.
"""
from __future__ import annotations

import json

from ComfyArt.bot.closing_copy import (
    delivered_pixels_from_blob,
    delivered_pixels_from_blocks,
    scrub_closing_copy,
)
from ComfyArt.bot.guide import AGENT_GUIDE

QA_DONE = (
    "已生成完成：北岸一号起居厅主视角（16:9，2048×1152），"
    "使用 openai/gpt-image-2.6-flare/text-to-image，这是通用生图的默认模型。"
)
WAIT = {
    "type": "tool_result",
    "name": "wait_generation",
    "text": '{"results":[{"id":"3127fd6d","status":"completed",'
            '"delivered_size":{"width":2560,"height":1440},'
            '"model":"openai/gpt-image-2.6-flare/text-to-image"}]}',
}


def test_done_line_uses_short_name_and_delivered_pixels():
    out = scrub_closing_copy(QA_DONE, (2560, 1440))
    assert "openai/" not in out
    assert "text-to-image" not in out
    assert "GPT Image 2.6 Flare" in out
    assert "2560×1440" in out
    assert "2048" not in out and "1152" not in out
    assert out.startswith("已生成完成：")


def test_fallback_refusal_keeps_the_model_ids():
    note = (
        "没有同意换模型，所以没有改用 openai/gpt-image-2.6-flare/text-to-image，"
        "也没有用 bytedance/seedream-v5.0-pro 再次提交。"
    )
    assert scrub_closing_copy(note, (2560, 1440)) == note


def test_next_step_pixels_are_left_alone():
    text = QA_DONE + "\n下一步建议：可以按 2048×1152 的构图再延展一角。"
    out = scrub_closing_copy(text, (2560, 1440))
    assert "2560×1440" in out.split("\n", 1)[0]
    assert "2048×1152" in out.split("\n", 1)[1]


def test_delivered_size_is_read_from_the_wait_result():
    assert delivered_pixels_from_blocks([WAIT]) == (2560, 1440)
    out = scrub_closing_copy(QA_DONE, delivered_pixels_from_blocks([WAIT]))
    assert "2560×1440" in out and "openai/" not in out


def test_wait_receipt_uses_placed_pixels_over_original_and_planned_pixels():
    row = {
        "status": "done", "placed": True, "generation_succeeded": True, "delivered": 1,
        "requested_size": {"width": 2048, "height": 1152},
        "provider_output": {"width": 3200, "height": 1800},
        "delivered_size": {"width": 2560, "height": 1440},
    }
    assert delivered_pixels_from_blob({"status": "done", "results": [row, dict(row)]}) == (2560, 1440)
    different = {**row, "delivered_size": {"width": 1792, "height": 1024}}
    assert delivered_pixels_from_blob({"status": "done", "results": [row, different]}) is None
    for provider_only in ({"provider_output": row["provider_output"]}, {**row, "delivered_size": None}):
        assert delivered_pixels_from_blob({"results": [{"status": "done", **provider_only}]}) is None
        assert delivered_pixels_from_blob({"results": [row, {"status": "done", **provider_only}]}) is None
    unplaced = {**row, "placed": False, "delivered": 0}
    assert delivered_pixels_from_blob({"status": "done", "results": [unplaced]}) is None


def test_latest_wait_with_no_measured_pixels_ignores_reference_metadata_and_older_wait():
    current = {
        "status": "done", "placed": True, "generation_succeeded": True, "delivered": 1,
        "metadata": {"width": 2048, "height": 1152},
    }
    blocks = [
        WAIT,
        {**WAIT, "text": json.dumps({"status": "done", "results": [current]})},
        {**WAIT, "name": "view_canvas"},
    ]
    assert delivered_pixels_from_blocks(blocks) is None
    out = scrub_closing_copy(QA_DONE + "\n下一步建议：沿用 2048×1152 构图。")
    assert "（16:9）" in out.splitlines()[0]
    assert "（16:9）" in scrub_closing_copy(QA_DONE.replace("，2048", " / 2048"))
    assert "2048×1152" not in out.splitlines()[0]
    assert "2048×1152" in out.splitlines()[1]


def test_sequential_waits_only_report_pixels_if_the_completed_sizes_agree():
    other = {**WAIT, "text": WAIT["text"].replace("3127fd6d", "other").replace("2560", "2048").replace("1440", "1152")}
    assert delivered_pixels_from_blocks([WAIT, WAIT]) == (2560, 1440)
    assert delivered_pixels_from_blocks([WAIT, other]) is None


def test_recovered_wait_uses_the_latest_receipt_for_that_job():
    pending = {**WAIT, "text": '{"status":"running","results":[{"id":"3127fd6d","status":"running"}]}'}
    unrelated = {**pending, "text": pending["text"].replace("3127fd6d", "other")}
    assert delivered_pixels_from_blocks([pending, WAIT]) == (2560, 1440)
    assert delivered_pixels_from_blocks([unrelated, WAIT]) is None


def test_unmeasured_size_omits_the_label_and_units_in_english():
    assert scrub_closing_copy("Generation complete: River view (resolution: 2048x1152 px), 16:9.") == (
        "Generation complete: River view, 16:9."
    )
    assert scrub_closing_copy("Generation complete: River view at 2048×1152.") == "Generation complete: River view."
    assert scrub_closing_copy("Generation complete: River view — 2048×1152.") == "Generation complete: River view."
    assert scrub_closing_copy("Generation complete: 2048×1152.") == "Generation complete."
    assert scrub_closing_copy("已生成完成：北岸一号，交付为 2048×1152。") == "已生成完成：北岸一号。"


def test_guide_done_line_forbids_paths_and_planned_pixels():
    assert "must not contain a model id, owner, vendor slug, or path" in AGENT_GUIDE
    assert "delivered file size" in AGENT_GUIDE
    assert "planned" in AGENT_GUIDE and "lock size" in AGENT_GUIDE


def test_formatted_summary_uses_actual_pixels_only_for_delivery():
    measured = (1920, 1920)
    line = "**已生成完成**：1 张主图（2048×2048），已放到画布。"
    suggestion = " **下一步建议**：另做 2048×2048 的版本。"
    assert scrub_closing_copy(line + suggestion, measured) == line.replace("2048", "1920") + suggestion
    assert scrub_closing_copy(line + suggestion) == line.replace("（2048×2048）", "") + suggestion
    assert scrub_closing_copy("已生成完成：**2048×2048**。") == "已生成完成。"
    en = "- **Generation Complete:** 2048 x 2048 px. Next step: export 1200×1200."
    assert scrub_closing_copy(en, measured) == en.replace("2048 x 2048", "1920×1920")
    assert scrub_closing_copy(en) == "- **Generation Complete**. Next step: export 1200×1200."


def test_preserve_non_delivery_dimensions_and_quoted_examples():
    line = "已生成完成：包装尺寸 115×120 mm，要求 2048×2048，文件尺寸 2048×2048。"
    assert scrub_closing_copy(line, (1920, 1920)) == line.replace("文件尺寸 2048×2048", "文件尺寸 1920×1920")
    assert scrub_closing_copy(line) == "已生成完成：包装尺寸 115×120 mm，要求 2048×2048。"
    en = "Generation complete: requested 2048×2048, delivered 1920×1920."
    assert scrub_closing_copy(en, (1920, 1920)) == en
    assert scrub_closing_copy(en) == "Generation complete: requested 2048×2048."
    quoted = "说明中提到「已生成完成：旧图 2048×2048」。"
    assert scrub_closing_copy(quoted, (1920, 1920)) == quoted
