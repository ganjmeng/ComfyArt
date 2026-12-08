"""Regression contract for a shared self-check fix; the current product has two expected failures."""

import pytest

from case_fixture import BRIEF
from ComfyArt.bot.self_check import Goal, parse_goal


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        pytest.param(BRIEF, 1, id="kigu-frozen-two-approved-references-one-final"),
        pytest.param(
            "有两张参考图已确认。请生成三张同风格海报。",
            3,
            id="two-inputs-three-outputs",
        ),
        pytest.param("请生成两张同风格海报。", 2, id="preserve-explicit-multiple-outputs"),
    ],
)
def test_parse_goal_counts_requested_outputs(text, expected):
    assert parse_goal(text) == Goal("image", expected)
