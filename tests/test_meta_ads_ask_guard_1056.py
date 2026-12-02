"""#1056 / #911: guard multi-select empty options in ask_user and tighten #6 Stage 1 moodboard flow."""
from __future__ import annotations

from pathlib import Path
import pytest

from ComfyArt.api import bot_asks

ROOT = Path(__file__).resolve().parent.parent


def test_ask_user_rejects_empty_options_for_multi_select():
    with pytest.raises(ValueError, match="multi-select"):
        bot_asks.validate_spec({
            "questions": [{
                "id": "placements",
                "prompt": "这套广告图主要投放在哪些位置？（可多选，决定出图比例）",
                "options": [],
                "allow_other": True,
                "multi_select": True,
            }]
        })

    # Also catches prompt-inferred multi-select even when multi_select flag is omitted
    with pytest.raises(ValueError, match="multi-select"):
        bot_asks.validate_spec({
            "questions": [{
                "id": "placements",
                "prompt": "主要投放在哪些位置？（可多选）",
                "options": [],
                "allow_other": True,
            }]
        })

    # Non-multi free-text question with allow_other remains valid
    ok_free = bot_asks.validate_spec({
        "questions": [{
            "id": "notes",
            "prompt": "还有什么补充说明吗？",
            "options": [],
            "allow_other": True,
        }]
    })
    assert ok_free["questions"][0]["options"] == []

    # Valid multi-select with concrete options passes
    ok_multi = bot_asks.validate_spec({
        "questions": [{
            "id": "placements",
            "prompt": "主要投放在哪些位置？（可多选）",
            "options": [{"id": "A", "label": "Feed 4:5"}, {"id": "B", "label": "Story 9:16"}],
            "allow_other": True,
            "multi_select": True,
        }]
    })
    assert len(ok_multi["questions"][0]["options"]) == 2


def test_meta_ads_instructions_require_options_and_lean_stage1():
    ts = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    start = ts.index("id: 'meta-ads-creative-director'")
    end = ts.index("category: 'ads'", start)
    block = ts[start:end]
    assert "concrete clickable options" in block
    assert "combined multi-direction moodboard sheet" in block
    assert "Never split Stage 1" in block
    assert "uploaded file" not in block.lower()
