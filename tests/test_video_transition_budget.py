"""The edit preview and renderer share a transition budget in presentation time."""
import json
import os
import subprocess
from pathlib import Path

import pytest
from conftest import node_ready

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not node_ready(), reason="COMFYART_SKIP_NODE_TESTS=1 and no node_modules")


@pytest.fixture(scope="module")
def edits(tmp_path_factory):
    out = tmp_path_factory.mktemp("transition-budget") / "probe.mjs"
    subprocess.run(
        [str(ROOT / "node_modules/.bin/rolldown"), "-c", "tests/js/rolldown.config.mjs"],
        cwd=ROOT, check=True, capture_output=True,
        env={**os.environ, "OUT": str(out), "ENTRY": "video_transition_budget.ts"},
    )
    return json.loads(subprocess.run(["node", str(out)], check=True, capture_output=True, text=True).stdout)


@pytest.mark.parametrize(("case", "kind", "incoming", "outgoing"), [
    ("twoFades", "fade", 0.5, 0.5),
    ("dipAndFade", "white", 0.4, 0.5),
    ("oneFade", None, 0, 0.25),
])
def test_transition_budget(edits, case, kind, incoming, outgoing):
    edit = edits[case]
    timeline = edit["timeline"]
    a, b, c = timeline["video"]
    fps = timeline["fps"]
    assert fps == 24
    demand = (incoming / 2 if kind == "white" else incoming) + outgoing
    scale = min(1, (0.5 - 1 / fps) / demand)
    incoming, outgoing = incoming * scale, outgoing * scale
    middle = 2 - incoming if kind == "fade" else 2
    last = middle + 0.5 - outgoing
    head = incoming / 2 if kind == "fade" else 0
    assert b["duration"] == pytest.approx(0.5 - head - outgoing / 2)
    assert (b["start"], b["offset"]) == pytest.approx((middle + head, 1 + head * 2))
    assert b.get("transition") == ({"type": kind, "duration": pytest.approx(incoming)} if kind else None)
    assert c["transition"] == {"type": "fade", "duration": pytest.approx(outgoing)}
    assert (a["fadeOut"], b["fadeIn"], b["fadeOut"], c["fadeIn"]) == pytest.approx(
        (incoming / 2, incoming / 2, outgoing / 2, outgoing / 2)
    )
    assert edit["position"]["offsets"] == pytest.approx([0, middle, last])
    assert edit["position"]["total"] == timeline["duration"] == pytest.approx(last + 2)
    assert edit["unchanged"]

    frames = edit["frames"]
    left = 2 + incoming / 2 if kind == "white" else 2
    i = next(i for i in reversed(range(len(frames))) if left - 1e-9 <= i / fps < last - 1e-9)
    assert frames[i] == {"dip": None, "layers": [{"clip": 1, "src": pytest.approx(1 + 2 * (i / fps - middle)), "alpha": 1}]}
    if kind == "fade":
        frame = frames[46]
        assert frame["dip"] is None and [layer["clip"] for layer in frame["layers"]] == [0, 1]
        assert frame["layers"][1]["alpha"] == pytest.approx((46 / fps - middle) / incoming)
    if kind == "white":
        assert frames[49]["dip"] == {"color": "#ffffff", "alpha": pytest.approx(1 - (49 / fps - 2) / (incoming / 2))}
