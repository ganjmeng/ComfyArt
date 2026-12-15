"""#708: pose-fission runs on google/nano-banana-pro/edit at 2K, falls back to nano-banana-2.1/edit
only after a Pro failure (logged), and never silently swaps an unregistered pin. Template follows the
#708 FINAL plan-first spec. Mocks only: no WaveSpeed HTTP."""
import json
import logging
import pathlib
import re

import pytest

from ComfyArt.api import auto_models, wavespeed
from ComfyArt.api.mcp_tools import canvas

PRO = "google/nano-banana-pro/edit"
NANO = "google/nano-banana-2.1/edit"
ROOT = pathlib.Path(canvas.__file__).resolve().parents[2]
ARGS = {"prompt": "Change only: profile", "refs": ["shape:base"], "skill": "pose-fission"}


def test_registry_row_is_explicit():
    row = json.loads((ROOT / "api/auto_models.json").read_text(encoding="utf-8"))["skills"]["pose-fission"]
    assert row["model"] == PRO and row["resolution"] == "2k" and row["ratio"] == "3:4" and row["fallback"] == NANO
    assert "ultra" not in json.dumps(row)
    assert auto_models.skill_pin("pose-fission")["model"] == PRO
    assert auto_models.skill_pin("person-swap") is None and auto_models.skill_pin(None) is None


def test_pose_fission_picks_pro_2k():
    c = canvas._auto_choice("generate_image", dict(ARGS))
    assert c["model"] == c["edit_model"] == PRO and c["category"] == "skill" and c["resolution"] == "2k"
    a = canvas._pin_args(dict(ARGS), c)
    assert a["edit_model"] == PRO and a["edit_resolution"] == "2k" and a["ratio"] == "3:4"


def test_other_calls_unchanged():
    assert canvas._auto_choice("generate_image", {"prompt": "x", "refs": ["shape:a"]})["model"] != PRO
    # a user-named model still wins over the pin
    assert canvas._auto_choice("generate_image", {**ARGS, "model": NANO})["category"] != "skill"


def test_fallback_only_after_pro_failure_and_logged(caplog):
    with caplog.at_level(logging.WARNING):
        c = canvas._fallback_choice("generate_image", dict(ARGS), PRO)
    assert c["model"] == c["edit_model"] == NANO and c["fallback"] == PRO and c["category"] == "skill_fallback"
    assert any("falling back to " + NANO in r.getMessage() for r in caplog.records)
    assert canvas._fallback_choice("generate_image", dict(ARGS), NANO) is None


def test_unregistered_pin_never_silently_falls_back(monkeypatch, caplog):
    real = canvas.load_config()
    cfg = json.loads(json.dumps(real))
    cfg["features"]["image_edit"]["models"] = [m for m in cfg["features"]["image_edit"]["models"] if m["id"] != PRO]
    monkeypatch.setattr(canvas, "load_config", lambda: cfg)
    with caplog.at_level(logging.ERROR):
        c = canvas._auto_choice("generate_image", dict(ARGS))
    assert c["category"] == "skill_unregistered" and "edit_model" not in c
    assert canvas._unregistered_block(c)["status"] == "failed"
    assert any("not in the catalog" in r.getMessage() for r in caplog.records)


def test_schema_accepts_skill():
    assert canvas.SPECS["generate_image"]["inputSchema"]["properties"]["skill"] == {"type": "string"}


def test_payload_honours_explicit_resolution():
    schema = {"properties": {"resolution": {"enum": ["1k", "2k", "4k"]}, "aspect_ratio": {"enum": ["1:1", "3:4", "4:3"]}}}
    # 3:4 at 2K short side guesses 4k from the long side; the pin keeps 2k
    assert wavespeed._resolution(["1k", "2k", "4k"], 2731) == "4k"
    assert "inputs.get(\"resolution\")" in pathlib.Path(wavespeed.__file__).read_text()


def _template():
    src = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
    m = re.search(r"\{ id: 'pose-fission'.*?instructions: '(.*?)',\n", src, re.S)
    return m.group(1)


@pytest.mark.parametrize("needle", [
    # #1113: the skill is a concise agent_plan instruction (no per-degree / per-focal template).
    "pose-fission artist", "change only pose, camera angle and composition",
    "0-cost upload prompt", "do not call generate_image or quote_plan",
    "zero-preselection ask_user card (allow_other: true)",
    "default 4 shots", "No two shots repeat", "at most one is near-frontal",
    "quote_plan", "default 3:4", "ratio table", "never a grid",
    "the same person, outfit and accessories, scene architecture and light direction stay locked",
    'skill: "pose-fission"', 'ref_modes: ["content"]', "one generate_image call each",
    "exactly the confirmed number of separate images", "≤ confirmed + 2",
    "finish in plain text",
])
def test_template_fields(needle):
    assert needle in _template()


@pytest.mark.parametrize("needle", [
    "是否生成这 4 张", "A 开始生成", "B 换一组", "C 其他", "Plan first, then confirm",
    "画面下边缘切在腰线/肚脐处", "头转向肩后 90°，下巴越过肩线", "head turned 45° from camera",
    "35mm f/2.8", "1536", "2048",
])
def test_old_hardcoded_template_is_gone_from_the_skill(needle):
    assert needle not in _template()


def test_template_no_bare_half_body_label_and_no_ultra():
    t = _template()
    assert "ultra" not in t.lower()
    assert "Describe each framing by where the frame edge falls, not by a bare label" in t


def test_navel_cut_is_hard_frame_edge():
    # #1113: the per-framing prose moved out of the skill text; the server shot pool (#710) still
    # gives the waist cut as a hard frame edge.
    from ComfyArt.bot.shot_plan import build_shots
    zh = "\n".join(s.zh() for s in build_shots(4, 0, "同参考图场景"))
    assert "画面下边缘切在腰线/肚脐，髋部不入画" in zh
