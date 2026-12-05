"""#1137 QA HOLD: the Done line must not show a provider path or a planned lock size.

The frozen paid sheet is 2560×1440. The model wrote 2048×1152 and
openai/gpt-image-2.6-flare/text-to-image. $0 — text rewrite only.
"""
from __future__ import annotations

from ComfyArt.bot.closing_copy import (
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


def test_delivered_size_wins_over_the_raw_provider_size():
    both = {
        "type": "tool_result",
        "text": '{"delivered_size":{"width":1536,"height":2048},'
                '"provider_output":{"width":1664,"height":2224},'
                '"metadata":{"width":1536,"height":2048,"raw_width":1664,"raw_height":2224}}',
    }
    assert delivered_pixels_from_blocks([both]) == (1536, 2048)


def test_delivered_size_is_read_from_the_wait_result():
    assert delivered_pixels_from_blocks([WAIT]) == (2560, 1440)
    out = scrub_closing_copy(QA_DONE, delivered_pixels_from_blocks([WAIT]))
    assert "2560×1440" in out and "openai/" not in out


def test_guide_done_line_forbids_paths_and_planned_pixels():
    assert "must not contain a model id, owner, vendor slug, or path" in AGENT_GUIDE
    assert "delivered file size" in AGENT_GUIDE
    assert "planned" in AGENT_GUIDE and "lock size" in AGENT_GUIDE
