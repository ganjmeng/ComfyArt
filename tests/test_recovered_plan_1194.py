"""A late placement may finish only the exact checklist step it represents."""

import json

import pytest

from ComfyArt.api.recovered_plan import plan_binding


SOURCE = "江岸黄昏 · 9:16 示意源图"
POSTER = "北岸一号 · 3:4 对半抽象海报"
HOLDER = "shape:poster-holder"
POSTER_PROMPT = "One 3:4 vertical poster using the dusk photograph."


def _use(name, call_id, **kwargs):
    return {"type": "tool_use", "name": name, "id": call_id, "input": kwargs}


def _result(name, call_id, *, status="success", **kwargs):
    return {"type": "tool_result", "name": name, "id": call_id,
            "status": status, "text": json.dumps(kwargs, ensure_ascii=False)}


def _blocks():
    source_args = {"prompt": "Dusk photograph of the embankment", "ratio": "9:16", "count": 1}
    poster_args = {"prompt": POSTER_PROMPT, "ratio": "3:4", "refs": ["shape:source-output"], "count": 1}
    return [
        _use("update_plan", "source-plan", steps=[{"text": SOURCE, "status": "active"},
                                                  {"text": POSTER, "status": "pending"}]),
        _result("update_plan", "source-plan", ok=True),
        _use("quote_plan", "source-quote", steps=[{"tool": "generate_image", "text": SOURCE, "arguments": source_args}]),
        _result("quote_plan", "source-quote", ok=True, start=True),
        _use("generate_image", "source-gen", **source_args),
        _result("generate_image", "source-gen", ids=["shape:source-holder"]),
        _use("wait_generation", "source-wait", ids=["shape:source-holder"]),
        _result("wait_generation", "source-wait", results=[{"id": "shape:source-holder", "placed": True}]),
        _use("update_plan", "poster-plan", steps=[{"text": SOURCE, "status": "done"},
                                                  {"text": POSTER, "status": "active"}]),
        _result("update_plan", "poster-plan", ok=True),
        _use("quote_plan", "poster-quote", steps=[{"tool": "generate_image", "text": POSTER, "arguments": poster_args}]),
        _result("quote_plan", "poster-quote", ok=True, start=True),
        _use("generate_image", "poster-gen", width=1200, height=1600, **poster_args),
        _result("generate_image", "poster-gen", ids=[HOLDER], submitted=True),
        _use("wait_generation", "poster-wait", ids=[HOLDER]),
        _result("wait_generation", "poster-wait", results=[{"id": HOLDER, "status": "error", "placed": False}]),
        {"type": "text", "text": "海报未落板，已保留源图。"},
    ]


@pytest.mark.parametrize("prefix", ["", "mcp__comfyart__"])
def test_plan_binding_locates_only_the_original_active_poster_step(prefix):
    blocks = _blocks()
    for block in blocks:
        if "name" in block:
            block["name"] = prefix + block["name"]
    assert plan_binding(blocks, HOLDER) == {"id": "poster-plan", "step": 1}
    assert plan_binding(blocks, "shape:source-holder") is None
    assert blocks[-1]["text"] == "海报未落板，已保留源图。"


def test_plan_binding_can_close_an_independent_step_within_a_batch_quote():
    blocks = _blocks()
    blocks[8]["input"]["steps"].append({"text": "素材备选", "status": "pending"})
    blocks[10]["input"]["steps"].append({
        "tool": "generate_image", "text": "素材备选", "arguments": {"prompt": "Two alternatives", "count": 2},
    })
    assert plan_binding(blocks, HOLDER) == {"id": "poster-plan", "step": 1}


@pytest.mark.parametrize("bad_receipt", [
    _result("generate_image", "different-call", ids=[HOLDER]),
    _result("generate_image", "poster-gen", status="error", ids=[HOLDER]),
    _result("generate_image", "poster-gen", ids=[HOLDER], submitted=False),
    _result("generate_image", "poster-gen", ids=[HOLDER], generation_succeeded=False),
    _result("generate_image", "poster-gen", ids=[HOLDER], replayed=True),
    _result("generate_image", "poster-gen", ids=[HOLDER, "shape:another"]),
])
def test_plan_binding_requires_unique_accepted_generation_receipt(bad_receipt):
    blocks = _blocks()
    blocks[13] = bad_receipt
    assert plan_binding(blocks, HOLDER) is None


@pytest.mark.parametrize("case", ["unconfirmed", "late_approval", "new_plan", "wrong_wait",
                                "wrong_prompt", "invalid_plan", "duplicate_label", "batch", "changed_refs",
                                "duplicate_holder", "another_call"])
def test_plan_binding_does_not_guess_when_steps_are_ambiguous(case):
    blocks = _blocks()
    quoted_steps = blocks[10]["input"]["steps"]
    if case == "unconfirmed":
        blocks[11] = _result("quote_plan", "poster-quote", ok=True, start=False)
    elif case == "late_approval":
        blocks[11], blocks[12] = blocks[12], blocks[11]
    elif case == "new_plan":
        blocks += [_use("update_plan", "revised-plan", **blocks[8]["input"]),
                   _result("update_plan", "revised-plan", ok=True)]
    elif case == "wrong_wait":
        blocks[14]["input"]["ids"] = ["shape:some-other-holder"]
    elif case == "wrong_prompt":
        blocks[12]["input"]["prompt"] = "An unrelated image"
    elif case == "invalid_plan":
        blocks[8]["input"]["steps"][0]["status"] = "unknown"
    elif case == "duplicate_label":
        quoted_steps.append({**quoted_steps[0], "arguments": {"prompt": "Another image of this role"}})
    elif case == "batch":
        quoted_steps[0]["arguments"]["count"] = blocks[12]["input"]["count"] = 2
    elif case == "changed_refs":
        blocks[12]["input"]["refs"] = ["shape:another-source"]
    elif case == "duplicate_holder":
        blocks[5] = _result("generate_image", "source-gen", ids=[HOLDER])
    elif case == "another_call":
        blocks.append(_use("generate_image", "another-generation", prompt="Another image"))
    assert plan_binding(blocks, HOLDER) is None
