"""#1136: one ask_user question that hides three questions and A–E choices in the prompt.

QA captured six tries. Each log line kept only the first 1500 characters, so the
JSON is cut off. Try 1 and try 2 are completed by one line after the cut. The
shape stays: choices live in the prompt, and the question has no options and
no allow_other. No paid API calls.
"""
from __future__ import annotations

import pytest

from ComfyArt.api import bot_asks

# Try 1, cut at "柱状频谱 + VU". One line finishes that option.
TRY1_PROMPT = (
    "PULSE-84 的磷光配色想用哪一种？(CRT 屏幕的发光主色，背景统一为深墨色，扫描线与桶形畸变保持在边缘）\n\n"
    "Which phosphor color for PULSE-84's CRT screen? (deep ink background, scanlines and barrel distortion kept at the edges) — 可自由填写其他颜色 / free text allowed for any other color。\n\n"
    "交付物默认是单张主视觉 / deliverable defaults to a single hero。\n\n"
    "画幅比例与界面信息模块见下一题 / ratio and UI modules are in the next questions。\n\n"
    "提交后我会先给出报价，确认后再开始绘制 / after you submit I'll quote first, and only draw after you confirm。\n\n"
    "（本卡共 3 题 / 3 questions in this card）\n\n"
    "第 1 题 / Question 1 of 3：磷光配色 / Phosphor color\n\n"
    "选项 / Options：\n"
    "A. 经典绿磷光 / Classic green phosphor — 深墨底 + 单色绿，最像 80 年代终端 / deep ink + monochrome green, the most 1980s terminal\n"
    "B. 琥珀橙磷光 / Amber phosphor — 深墨底 + 琥珀橙，暖调老监视器 / deep ink + amber, warm old monitor\n"
    "C. 青蓝磷光 / Cyan phosphor — 深墨底 + 青蓝，冷调示波器感 / deep ink + cyan, cold oscilloscope feel\n"
    "D. 双色：绿 + 琥珀 / Two-tone: green + amber — 主绿辅琥珀，波形用琥珀强调 / green primary with amber waveform accents\n"
    "E. 品红 + 青 / Magenta + cyan — 合成器霓虹感，仍保持硬像素 / synthwave neon, still hard-pixel\n\n"
    "可自由填写其他配色 / free text for any other palette。\n\n"
    "第 2 题 / Question 2 of 3：界面信息模块 / Interface information modules\n\n"
    "选项 / Options：\n"
    "A. 波形示波器 / Waveform oscilloscope — 主波形窗 + 网格刻度 / main waveform window with grid ticks\n"
    "B. 振荡器参数面板 / Oscillator panel — 波形选择、频率、包络旋钮 / waveform select, frequency, envelope knobs\n"
    "C. 16 步音序器网格 / 16-step sequencer grid — 步进格 + 播放头 / step cells with playhead\n"
    "D. 频谱 / 电平表 / Spectrum & level meters — 柱状频谱 + VU 表 / bar spectrum plus VU meters"
)

# Try 2, cut at "冷调". One line finishes that phosphor option.
TRY2_PROMPT = (
    "磷光配色：PULSE-84 的 CRT 屏幕发光主色用哪一种？（背景统一深墨色，扫描线与桶形畸变保持在边缘）交付物默认单张主视觉。提交后我先报价，确认后再画。第 1/3 题。可自由填写其他颜色。 / Phosphor color for PULSE-84's CRT screen (deep ink background, scanlines and barrel distortion at the edges). Deliverable defaults to a single hero. I quote first, then draw after you confirm. Q1 of 3. Free text allowed for any other color。\n\n"
    "A. 经典绿磷光 — 深墨底 + 单色绿，最像 80 年代终端\n"
    "B. 琥珀橙磷光 — 深墨底 + 琥珀橙，暖调老监视器\n"
    "C. 青蓝磷光 — 深墨底 + 青蓝，冷调示波器感\n"
    "D. 双色：绿 + 琥珀 — 主绿辅琥珀，波形用琥珀强调\n"
    "E. 品红 + 青 — 合成器霓虹感，仍保持硬像素\n\n"
    "可自由填写其他配色。 / Free text for any other palette。\n\n"
    "第 2/3 题：界面信息模块（可多选，可自由填写）。 / Q2 of 3: interface information modules (multi-select, free text allowed)。\n\n"
    "A. 波形示波器 — 主波形窗 + 网格刻度\n"
    "B. 振荡器参数面板 — 波形选择、频率、包络旋钮\n"
    "C. 16 步音序器网格 — 步进格 + 播放头\n"
    "D. 频谱 / 电平表 — 柱状频谱 + VU 表\n"
    "E. 系统终端日志 — 启动自检、命令行文本\n\n"
    "第 3/3 题：画幅比例。 / Q3 of 3: aspect ratio。\n\n"
    "A. 4:3 — 经典 CRT 显示器比例\n"
    "B. 16:9 — 横向宽屏终端\n"
    "C. 1:1 — 方形海报\n"
    "D. 3:4 — 竖向海报\n"
    "E. 9:16 — 竖屏手机壁纸\n\n"
    "可自由填写其他比例。 / Free text for any other ratio。\n\n"
    "（本卡共 3 题，请分别作答） / 3 questions in this card, please answer each。\n\n"
    "提交后我会先给出报价，确认后再开始绘制。 / After you submit I'll quote first, and only draw after you confirm。\n\n"
    "（本卡共 3 题 / 3 questions in this card）\n\n"
    "第 1 题 / Question 1 of 3：磷光配色 / Phosphor color\n\n"
    "选项 / Options：\n"
    "A. 经典绿磷光 / Classic green phosphor — 深墨底 + 单色绿，最像 80 年代终端 / deep ink + monochrome green, the most 1980s terminal\n"
    "B. 琥珀橙磷光 / Amber phosphor — 深墨底 + 琥珀橙，暖调老监视器 / deep ink + amber, warm old monitor\n"
    "C. 青蓝磷光 / Cyan phosphor — 深墨底 + 青蓝，冷调示波器感 / deep ink + cyan, cold oscilloscope feel"
)

# The same three questions, each with its own options. Labels are the A–E lines from try 2.
_Q1 = [
    ("A", "经典绿磷光 — 深墨底 + 单色绿，最像 80 年代终端"),
    ("B", "琥珀橙磷光 — 深墨底 + 琥珀橙，暖调老监视器"),
    ("C", "青蓝磷光 — 深墨底 + 青蓝，冷调示波器感"),
    ("D", "双色：绿 + 琥珀 — 主绿辅琥珀，波形用琥珀强调"),
    ("E", "品红 + 青 — 合成器霓虹感，仍保持硬像素"),
]
_Q2 = [
    ("A", "波形示波器 — 主波形窗 + 网格刻度"),
    ("B", "振荡器参数面板 — 波形选择、频率、包络旋钮"),
    ("C", "16 步音序器网格 — 步进格 + 播放头"),
    ("D", "频谱 / 电平表 — 柱状频谱 + VU 表"),
    ("E", "系统终端日志 — 启动自检、命令行文本"),
]
_Q3 = [
    ("A", "4:3 — 经典 CRT 显示器比例"),
    ("B", "16:9 — 横向宽屏终端"),
    ("C", "1:1 — 方形海报"),
    ("D", "3:4 — 竖向海报"),
    ("E", "9:16 — 竖屏手机壁纸"),
]


def _opts(rows):
    return [{"id": oid, "label": label} for oid, label in rows]


def _stuffed(prompt: str) -> dict:
    question = {"id": "phosphor", "prompt": prompt}
    assert "options" not in question and "allow_other" not in question
    return {"questions": [question]}


_REPAIR = "把每道题拆进 questions[]，每道题自带 options（2..12 个）"


def _repair_instructions(message: str) -> None:
    assert "没有渲染卡片" in message and "重新调用 ask_user" in message
    assert _REPAIR in message
    assert "must not write its options in the prompt" in message
    assert "pass them as options" in message
    assert "。." not in message


@pytest.fixture(autouse=True)
def _zh(monkeypatch):
    monkeypatch.setattr(bot_asks, "card_lang", lambda: "zh")


def test_letter_options_are_rejected_even_with_placeholder():
    with pytest.raises(ValueError) as err:
        bot_asks.validate_spec({"questions": [{
            "id": "ratio",
            "prompt": "A. 4:3 B. 16:9",
            "placeholder": "other ratio",
            "allow_other": True,
        }]})
    _repair_instructions(str(err.value))


def test_text_question_with_placeholder_may_number_notes_in_the_prompt():
    """A text question is not a choice list. Numbered notes in the prompt stay free text."""
    spec = bot_asks.validate_spec({"questions": [{
        "id": "brief",
        "prompt": "Describe: 1. brand name 2. key selling point",
        "placeholder": "brand, then the selling point",
        "allow_other": True,
    }]})
    q = spec["questions"][0]
    assert q["options"] == [] and q["allow_other"] is True
    assert q["placeholder"] == "brand, then the selling point"


@pytest.mark.parametrize("prompt", [TRY1_PROMPT, TRY2_PROMPT], ids=["try1", "try2"])
def test_stuffed_phosphor_card_is_rejected_with_a_repair_plan(prompt):
    call = _stuffed(prompt)
    assert list(call["questions"][0]) == ["id", "prompt"]
    with pytest.raises(ValueError) as err:
        bot_asks.validate_spec(call)
    _repair_instructions(str(err.value))
    assert bot_asks.PENDING == {}


def test_the_same_card_split_into_three_questions_passes():
    spec = bot_asks.validate_spec({"questions": [
        {"id": "phosphor", "prompt": "磷光配色：PULSE-84 的 CRT 屏幕发光主色用哪一种？",
         "options": _opts(_Q1), "allow_other": True},
        {"id": "modules", "prompt": "界面信息模块（可多选，可自由填写）",
         "options": _opts(_Q2), "allow_other": True, "multi_select": True},
        {"id": "ratio", "prompt": "画幅比例",
         "options": _opts(_Q3), "allow_other": True},
    ], "allow_skip": True, "page_count": 1})
    assert [q["id"] for q in spec["questions"]] == ["phosphor", "modules", "ratio"]
    assert [len(q["options"]) for q in spec["questions"]] == [5, 5, 5]
    assert spec["questions"][1]["max_selections"] == 5
    for q in spec["questions"]:
        assert q["allow_other"] is True
        assert "A." not in q["prompt"] and "B." not in q["prompt"]
