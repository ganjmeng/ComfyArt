"""Bind one checked prompt literal to the original benchmark planner call."""
from hashlib import sha256
import json
from pathlib import Path

PROMPT_SHA = "fc41a90430a449b64435a7b1ff5acaac5cefce2ac6e848a4e8c69ea48e6d3c9f"
MODEL = "openai/gpt-image-2.6-flare/text-to-image"
TIER = {"resolution": "2k", "aspect_ratio": "2:3"}
COPY_GROUPS = ("晨屿咖啡 MORNING ISLE", "一口海风入夏", "海盐柚子冷萃 · 限时上新", "立即尝鲜")
PLAN = json.loads(Path(__file__).with_name("prompt-plan.json").read_text())
PROMPT = PLAN["prompt"]
assert sha256(PROMPT.encode()).hexdigest() == PLAN["prompt_sha256"] == PROMPT_SHA
assert PLAN["model"] == MODEL and PLAN["tier"] == TIER and PLAN["sourceCount"] == 0
assert all(PROMPT.count(f"「{copy}」") == 3 for copy in COPY_GROUPS)


def install(monkeypatch, case_fixture):
    board = case_fixture.BOARD
    assert board["skill"] == case_fixture.SKILL and board["stage"] == board["count"] == 1
    assert board["ratio"] == TIER["aspect_ratio"] and not board.get("refs")
    monkeypatch.setitem(board, "prompt", PROMPT)
