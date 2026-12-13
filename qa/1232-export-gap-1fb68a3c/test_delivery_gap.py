"""Reproduce #1226 export receipt false positives against the integrated draft."""
import pytest
from test_native_artboard_self_check import FRAME, RECEIPT, check, export_blocks

@pytest.mark.parametrize("goal,edited", [
    ("Export artboard shape:comparison as one PNG at 2048x1152.", True),
    ("Export artboard shape:second as one PNG at 1080x1080.", False),
    ("Export two PNGs from artboards shape:comparison and shape:second.", False),
], ids=["edit-after-export", "different-target", "two-distinct-exports"])
def test_unverified_artboard_must_not_pass(goal, edited):
    blocks = export_blocks({**RECEIPT, "content_revision": "1" * 64})
    if edited:
        blocks.extend([
            {"type": "tool_use", "id": "edit", "name": "add_text",
             "input": {"text": "New headline", "frame": FRAME}},
            {"type": "tool_result", "id": "edit", "name": "add_text",
             "status": "success", "text": '{"id":"shape:newtitle"}'},
        ])
    sc = check(goal, blocks, canvas_artboards={FRAME: (2048, 1152)})
    assert not sc.passed, sc
