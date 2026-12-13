"""#1133 One presentation cover through the shared still delivery path."""
from ComfyArt.bot import skill_output as so

SID = "ppt-visual"


def test_quote_and_generate_one_16_9_cover_and_stop():
    hint = so.run_hint(SID, user_text="做一张演示封面")
    assert "no template selected" in hint
    assert "16:9" in hint
    assert "deliver exactly 3" not in hint
    assert "PROVISIONAL" not in hint
    bare = so.apply_generate({"skill": SID, "prompt": "cover"}, SID)
    assert "width" not in bare and "height" not in bare and bare.get("count") == 1
    out = so.apply_generate({"skill": SID, "prompt": "cover", "ratio": "16:9", "count": 3}, SID)
    assert (out["width"], out["height"], out["ratio"], out["count"]) == (2048, 1152, "16:9", 1)
    assert out["size_lock"] is True
    visible = so.agent_visible_output(so.OUTPUTS[SID], "")
    assert "width" not in visible and "images" not in visible
    assert visible["ratio_pixels"] == list(so.AGENT_PLAN_RATIO_PIXELS)
    assert visible["media"] == "image"
    assert so.OUTPUTS[SID]["still_delivery"] == "ratio_cover"
    assert so.OUTPUTS[SID]["images_max"] == 1
