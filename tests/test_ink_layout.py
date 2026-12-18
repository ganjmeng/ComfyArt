"""Optical alignment must survive real font rendering and preserve line spacing."""
import pytest

from ComfyArt.api import banner_compose as bc
from ComfyArt.api.ink_layout import align_left_ink


@pytest.mark.parametrize("title", ["jigsaw", "「明日」"])
def test_overhang_and_full_width_punctuation(title):
    plan = bc.layout(title, "Paper & pigment", "Fridays")
    line, *rest = plan.lines
    assert not plan.wrapped and line.text == title
    assert line.ink == bc._render_layer(line).getbbox()
    assert line.ink[0] == bc.TARGET_BOX[0]
    assert line.ink[2] <= bc.TARGET_BOX[2]
    assert all(other.x == bc.TARGET_BOX[0] for other in rest)


def test_normal_bearings_and_half_open_edges():
    column = (20, 120)
    assert align_left_ink((24, 0, 120, 30), column, 32) == 0
    assert align_left_ink((24, 0, 121, 30), column, 32) == -4
    assert align_left_ink((19, 0, 119, 30), column, 32) == 1
    # A run too wide for the column is left for the caller's wrap policy.
    assert align_left_ink((19, 0, 120, 30), column, 32) == 0
