"""#959: the product-to-packaging multi-step pre-quote equals each image's real submit.

The four default packaging images are one anchor (3:4) and three extensions (4:3),
each one Sunburst edit call at 2k with count 1 and 1 resp. 2 references. The quote
card must plan those four images in order (virtual image 1..4, never all image 1)
and price exactly the parameters that will be submitted, while previewing must not
consume the real execution sequence.

$0: a deliberately amplified MOCK price table (3:4 base $0.03, 4:3 base $0.05,
2k +$0.02, every extra reference +$0.01), mocked submit/approval, no real keys and
no supplier call. The mock totals prove calculation consistency only; they are not
a real quote or a charge.
"""
from __future__ import annotations

import asyncio
import copy
import json
import os
from pathlib import Path

import pytest

from ComfyArt.api import chat_store, mcp, paid_guard, portrait_studio as ps, product_packaging as pk
from ComfyArt.api import skill_param_guard as guard
from ComfyArt.api.auto_models import skill_pin
from ComfyArt.api.mcp_tools import bot_tools, canvas
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID
from ComfyArt.bot.local_llm import _PLAN_REFUSE, _PlanGate, LocalLlmProvider
from ComfyArt.bot.plan_quote import PlanQuoteRefused, build_quote, canon_key
from tests.test_agent_budget_391 import Rig, calls, reply

SKILL = pk.SKILL
PRODUCT = "/api/view?filename=product-959.png&type=input"
ANCHOR_PLAN = "shape:anchor-planned"   # plan placeholder: the anchor does not exist when the quote runs
ANCHOR_HOLDER = "shape:anchor-holder-959"  # the anchor generator shape returned by generate_image
ANCHOR = "shape:anchor-placed-959"         # the placed anchor image shape (holder replaced after delivery)
WAIT_URL = "/api/view?filename=anchor-959.png&type=output"
WRONG_ANCHOR = "shape:wrong-anchor-959"
WRONG_URL = "/api/view?filename=wrong-anchor-959.png&type=output"
PRODUCT_B = "/api/view?filename=product-b-959.png&type=input"
SUNBURST_EDIT = str(skill_pin(SKILL)["edit_model"])

# QA #959 mock table, deliberately amplified so a wrong tier/ratio/ref count is visible.
MOCK_UNIT = {"3:4": 0.03, "4:3": 0.05}
MOCK_2K = 0.02
MOCK_REF = 0.01

EXPECTED = [  # one row per image: index, role, ratio, resolution, refs, mock price
    (1, pk.ANCHOR_ROLE, "3:4", "2k", 1, 0.05),
    (2, pk.EXTENSION_ROLE, "4:3", "2k", 2, 0.08),
    (3, pk.EXTENSION_ROLE, "4:3", "2k", 2, 0.08),
    (4, pk.EXTENSION_ROLE, "4:3", "2k", 2, 0.08),
]

SENT: list[tuple[str, dict]] = []


def _mock_price(inputs: dict) -> float:
    """The #959 mock table over the fields the price table reads."""
    ratio = str(inputs.get("ratio") or "3:4")
    unit = MOCK_UNIT[ratio]
    if str(inputs.get("resolution") or "1k") == "2k":
        unit += MOCK_2K
    unit += MOCK_REF * max(0, len(inputs.get("images") or []) - 1)
    return round(unit, 6)


def _freeze(locks: dict) -> dict:
    return {k: {kk: list(vv) if isinstance(vv, list) else vv for kk, vv in v.items()} for k, v in locks.items()}


@pytest.fixture(autouse=True)
def _isolate():
    keys = ("WAVESPEED_API_KEY", "KIE_API_KEY", "DEEPSEEK_API_KEY", "REPLICATE_API_TOKEN")
    saved = {k: os.environ.pop(k, None) for k in keys}
    turns = dict(paid_guard.TURNS)
    locks_ps = _freeze(ps._LOCKS)
    locks_pk = _freeze(pk._LOCKS)
    SENT.clear()
    try:
        yield
    finally:
        for k in list(paid_guard.TURNS):
            if k not in turns:
                paid_guard.TURNS.pop(k, None)
        ps._LOCKS.clear()
        ps._LOCKS.update(locks_ps)
        pk._LOCKS.clear()
        pk._LOCKS.update(locks_pk)
        for k, v in saved.items():
            if v is not None:
                os.environ[k] = v


@pytest.fixture
def relay(monkeypatch):
    SENT.clear()

    async def submit(action, args, project, timeout, chat=""):
        if action == "wait_generation":
            return {"status": "done", "results": [{
                "id": ANCHOR_HOLDER, "status": "done", "placed": True,
                "generation_succeeded": True, "delivered": 1,
                "urls": [WAIT_URL], "shapes": [ANCHOR]}]}
        SENT.append((action, copy.deepcopy(dict(args))))
        anchor = ANCHOR_HOLDER if len(SENT) == 1 else f"shape:ext{len(SENT)}"
        return {"ids": [anchor], "submitted": True,
                "model": args.get("edit_model") or args.get("model")}

    async def approval(label):
        return None

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approval)


def _chat(user_text="用这张产品图做一套包装。"):
    """One chat whose current task is product-to-packaging on an uploaded product photo."""
    chat = chat_store.create_chat(user="default", project="p959", provider="local-llm")
    chat_store.create_message(chat_id=chat["id"], role="user", blocks=[
        {"type": "skill", "name": SKILL},
        {"type": "image", "url": PRODUCT, "shape": "loose:0", "name": "product.png"},
        {"type": "text", "text": user_text},
    ])
    answers = {"pk_product": {"selected": ["A"]}, "pk_color": {"selected": ["A"]},
               "pk_scope": {"selected": ["A"]}}
    chat_store.create_message(chat_id=chat["id"], role="assistant", blocks=[{
        "type": "ask", "status": "answered", "ask_id": "a-pk-959",
        "questions": pk.card_questions(None, "zh"),
        "answers": answers,
    }])
    return chat, answers


def _seed(chat_id: str, answers: dict) -> None:
    """The card was answered this turn: the extension images follow its Q3 scopes."""
    token = BOT_CHAT_ID.set(chat_id)
    try:
        pk.record_card_answer(pk.card_spec(None, "zh"), answers)
    finally:
        BOT_CHAT_ID.reset(token)


def _steps() -> list[dict]:
    """The agent's four-step plan: same arguments it will pass to generate_image."""
    prompts = ["anchor: the package and the product in one key visual",
               "the outer box from several angles",
               "the label close up",
               "the unboxing with the inner tray"]
    steps = []
    for i, prompt in enumerate(prompts):
        refs = [PRODUCT] if i == 0 else [PRODUCT, ANCHOR_PLAN]
        steps.append({"text": f"图 {i + 1}", "tool": "generate_image", "model": "",
                      "arguments": {"prompt": prompt, "skill": SKILL, "refs": refs, "count": 1}})
    return steps


def _actual_calls() -> list[dict]:
    """What the agent submits after the user accepts: the anchor is a real shape for images 2-4."""
    steps = _steps()
    for i, step in enumerate(steps):
        if i:
            step["arguments"]["refs"] = [PRODUCT, ANCHOR]
    return [step["arguments"] for step in steps]


def _quote(chat_id: str, steps: list[dict]):
    """Build the quote; capture every routed step and what the price table was asked."""
    routed: list[dict] = []
    priced: list[tuple[str, dict]] = []

    def router(tool, args, position):
        model, inputs = canvas.quote_route(tool, args, position=position)
        routed.append({"position": position, "model": model, "inputs": copy.deepcopy(inputs)})
        return model, inputs

    async def pricer(model, inputs):
        priced.append((model, copy.deepcopy(inputs)))
        return _mock_price(inputs)

    async def models_for(feature):  # a packaging quote is pinned: it never falls back to a feature table
        raise AssertionError(f"must not price the dearest model of {feature}")

    token = BOT_CHAT_ID.set(chat_id)
    try:
        quote = asyncio.run(build_quote(steps, "zh", threshold=0.0, pricer=pricer,
                                        models_for=models_for, router=router))
    finally:
        BOT_CHAT_ID.reset(token)
    return quote, routed, priced


def _execute(chat_id: str, calls: list[dict]) -> None:
    token = BOT_CHAT_ID.set(chat_id)

    async def go():
        return [await canvas.TOOLS["generate_image"]["handler"](dict(a)) for a in calls]

    try:
        asyncio.run(go())
    finally:
        BOT_CHAT_ID.reset(token)


def _wait(chat_id: str, ids: list[str]) -> dict:
    """The real wait_generation tool: binds the placed anchor shape for #963."""
    token = BOT_CHAT_ID.set(chat_id)

    async def go():
        return await canvas.TOOLS["wait_generation"]["handler"]({"ids": ids})

    try:
        return asyncio.run(go())
    finally:
        BOT_CHAT_ID.reset(token)


def _anchor_from(messages: list) -> str:
    """The anchor the agent can reference: the placed image shape after wait_generation."""
    for m in reversed(messages):
        if m.get("role") != "tool":
            continue
        try:
            data = json.loads(str(m.get("content") or ""))
        except ValueError:
            continue
        if not isinstance(data, dict):
            continue
        results = data.get("results")
        if isinstance(results, list) and results:
            row = results[0] if isinstance(results[0], dict) else {}
            shapes = row.get("shapes") or []
            if isinstance(shapes, list) and shapes:
                return str(shapes[0])
            if row.get("id"):
                return str(row["id"])
            if row.get("urls"):
                return str(row["urls"][0])
        ids = data.get("ids")
        if isinstance(ids, list) and ids:
            return str(ids[0])
    return ""


def _preview(chat_id: str, steps: list[dict]) -> list[dict]:
    """The validated args the quote walks, step by step (preview only: the turn does not move)."""
    token = BOT_CHAT_ID.set(chat_id)
    try:
        return [guard.preview_locked_args(step["arguments"], i) for i, step in enumerate(steps)]
    finally:
        BOT_CHAT_ID.reset(token)


def test_quote_plan_equals_the_actual_submit_for_all_four_images(relay):
    chat, answers = _chat()
    _seed(chat["id"], answers)
    steps = _steps()
    preview = _preview(chat["id"], steps)
    quote, routed, priced = _quote(chat["id"], steps)

    assert quote is not None and len(quote.lines) == 4
    assert [r["position"] for r in routed] == [0, 1, 2, 3]
    # The old #959 defect: four previews all image 1 at 3:4/1k, $0.15 vs $0.29 actual.
    assert [r["inputs"]["image_index"] for r in routed] == [1, 2, 3, 4]
    assert quote.total == round(sum(row[5] for row in EXPECTED), 4) == 0.29
    assert quote.total == round(sum(line.amount for line in quote.lines), 4)

    actual = _actual_calls()
    _execute(chat["id"], actual[:1])
    _wait(chat["id"], [ANCHOR_HOLDER])
    _execute(chat["id"], actual[1:])
    assert [action for action, _ in SENT] == ["generate_image"] * 4

    for i, (index, role, ratio, resolution, refs, price) in enumerate(EXPECTED):
        got = routed[i]["inputs"]
        sent = SENT[i][1]
        # --- preview plan: index / role / aspect / resolution / refs / model / price ---
        assert routed[i]["model"] == SUNBURST_EDIT and routed[i]["model"] == sent.get("edit_model")
        assert (got["image_index"], got["image_role"]) == (index, role)
        assert (got["ratio"], got["resolution"]) == (ratio, resolution)
        assert len(got["images"]) == refs
        assert (priced[i][0], priced[i][1]["ratio"], priced[i][1]["resolution"]) == (SUNBURST_EDIT, ratio, resolution)
        assert len(priced[i][1]["images"]) == refs
        assert quote.lines[i].amount == price == _mock_price(priced[i][1])
        # --- real submit (i+1-th call): identical spec; the preview annotations are not sent ---
        assert index == i + 1
        assert sent["ratio"] == ratio
        assert sent["edit_resolution"] == resolution
        assert sent["count"] == 1
        assert len(sent["refs"]) == refs
        assert sent["refs"][0] == PRODUCT
        assert "image_index" not in sent and "image_role" not in sent
        assert _mock_price({"ratio": sent["ratio"], "resolution": sent["edit_resolution"],
                            "images": sent["refs"]}) == price

    # refs order: the uploaded product photo stays first; the second ref is the planned
    # anchor placeholder in the quote and the placed anchor shape at submit.
    assert preview[0]["refs"] == SENT[0][1]["refs"] == [PRODUCT]
    for i in (1, 2, 3):
        assert preview[i]["refs"] == [PRODUCT, ANCHOR_PLAN]
        assert SENT[i][1]["refs"] == [PRODUCT, ANCHOR]
    # same prompt plan (the "This image shows:" line comes from the answered card)
    assert [p["prompt"] for p in preview] == [sent["prompt"] for _, sent in SENT]


def test_preview_does_not_consume_the_real_execution_sequence(relay):
    chat, answers = _chat()
    _seed(chat["id"], answers)
    before = _freeze(pk._LOCKS)

    first, routed_first, _ = _quote(chat["id"], _steps())
    assert pk._LOCKS == before, "a quote must not create, advance or rewrite the turn lock"
    # A repeated quote (the user reopens the card) walks the same plan again, not 5..8.
    second, routed_second, _ = _quote(chat["id"], _steps())
    assert pk._LOCKS == before
    assert [r["inputs"]["image_index"] for r in routed_first] == [1, 2, 3, 4]
    assert [r["inputs"]["image_index"] for r in routed_second] == [1, 2, 3, 4]
    assert ([r["inputs"]["ratio"] for r in routed_first]
            == [r["inputs"]["ratio"] for r in routed_second] == ["3:4", "4:3", "4:3", "4:3"])
    assert first.total == second.total == 0.29

    actual = _actual_calls()
    _execute(chat["id"], actual[:1])
    _wait(chat["id"], [ANCHOR_HOLDER])
    _execute(chat["id"], actual[1:])
    # The real submits are the 1st..4th call of the turn, in plan order (the preview did not move them).
    assert [sent["ratio"] for _, sent in SENT] == ["3:4", "4:3", "4:3", "4:3"]
    assert all("image_index" not in sent for _, sent in SENT)


def test_quote_still_refuses_missing_refs_without_a_price(relay):
    """#958 protection stays: an incomplete packaging call is param_blocked, not priced as t2i."""
    chat, answers = _chat()
    _seed(chat["id"], answers)
    steps = _steps()
    for step in steps:
        step["arguments"].pop("refs")
    quote, routed, priced = _quote(chat["id"], steps)
    assert priced == []
    assert quote is not None and all(line.unpriced for line in quote.lines)
    assert all("param_blocked" in (r["inputs"] or {}) for r in routed if r["model"] == "")
    assert SENT == []


def test_followup_quote_prices_and_pins_the_placed_anchor(monkeypatch, relay):
    chat, answers = _chat()
    chat_id = chat["id"]
    _seed(chat_id, answers)
    actual = _actual_calls()
    _execute(chat_id, actual[:1])
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    price_calls = []

    async def price(model, inputs):
        price_calls.append((model, dict(inputs)))
        return _mock_price(inputs)

    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: 0.0)
    steps = [{**step, "arguments": args} for step, args in zip(_steps()[1:], actual[1:])]
    with pytest.raises(PlanQuoteRefused, match="先等待"):
        asyncio.run(provider._quote_steps(steps, "zh", chat_id=chat_id))
    assert price_calls == [] and len(SENT) == 1

    _wait(chat_id, [ANCHOR_HOLDER])
    # No provider-send ContextVar: quote preview starts from the trusted turn id.
    quote = asyncio.run(provider._quote_steps(steps, "zh", chat_id=chat_id))
    assert quote.ask and quote.units == 3 and quote.total == 0.24
    assert [model for model, _inputs in price_calls] == [SUNBURST_EDIT] * 3
    assert [(inputs["ratio"], inputs["resolution"], len(inputs["images"]))
            for _model, inputs in price_calls] == [("4:3", "2k", 2)] * 3
    gate = _PlanGate(chat_id)
    gate.allow(quote, True)
    for line, args in zip(quote.lines, actual[1:]):
        assert json.loads(line.key[2])["refs"] == [PRODUCT, ANCHOR]
        assert not gate.blocks("generate_image", args)

    # A later wrong row declines the complete plan, including the valid first row.
    price_calls.clear()
    bad = {**actual[2], "refs": [PRODUCT, WRONG_ANCHOR]}
    wrong = [steps[0], {**steps[1], "arguments": bad}, steps[2]]
    with pytest.raises(PlanQuoteRefused, match="placed packaging anchor") as refused:
        asyncio.run(provider._quote_steps(wrong, "en", chat_id=chat_id))
    assert refused.value.result["kind"] == "packagingAnchorRefused"
    assert not refused.value.result["submitted"] and not refused.value.result["charged"]
    assert price_calls == []

    wrong_key = canon_key("generate_image", bad)
    stale_gate = _PlanGate(chat_id, {"keys": [wrong_key], "raw_keys": [wrong_key]})
    assert stale_gate.blocks("generate_image", bad, bad)
    _execute(chat_id, [bad])
    assert len(SENT) == 1
    _execute(chat_id, actual[1:])
    assert [args["ratio"] for _action, args in SENT] == ["3:4", "4:3", "4:3", "4:3"]
    assert [args["refs"] for _action, args in SENT[1:]] == [[PRODUCT, ANCHOR]] * 3


def test_live_intake_keeps_frozen_identity_and_requires_the_confirmed_extension_group(monkeypatch, relay):
    chat = chat_store.create_chat(user="default", project="p959", provider="local-llm")
    chat_id = chat["id"]
    goal = "用这张产品图做一套包装。"
    chat_store.create_message(chat_id=chat_id, role="user", blocks=[
        {"type": "skill", "name": SKILL},
        {"type": "image", "url": PRODUCT, "shape": "loose:0", "name": "product.png"},
        {"type": "text", "text": goal},
    ])
    paid_guard.begin_turn(chat_id, text=goal, provider_text="", lang="zh")
    identity = "护肤精华 / Serum（30ml 滴管瓶）"
    palette = "暖米白 + 琥珀棕"
    hero = "主视觉：产品 + 外盒"
    boards = ["外盒多角度 4:3", "瓶身标签展开图 4:3", "开箱内托 4:3"]
    answers = {
        "category": {"selected": [], "other_text": identity},
        "palette": {"selected": ["A"]},
        "scope": {"selected": ["D", "A", "C", "B"]},
    }

    def options(labels):
        return [{"id": chr(65 + i), "label": label} for i, label in enumerate(labels)]

    questions = [
        {"id": "category", "prompt": "这是什么产品？",
         "options": options(["面部精华油 / 品牌名「MOKA」", "香氛滴管瓶"]), "defaults": ["A"]},
        {"id": "palette", "prompt": "想用哪种配色？", "options": options([palette, "深绿"])},
        {"id": "scope", "prompt": "希望看哪些图？", "allow_other": False,
         "options": options([hero, *boards, "货架陈列场景 16:9"])},
    ]

    async def answer(_chat_id, _state, spec):
        assert [q["id"] for q in spec["questions"]] == ["category", "palette", "scope"]
        assert all(q["allow_other"] and not q.get("defaults") for q in spec["questions"])
        assert spec["questions"][2]["max_selections"] == 5
        from ComfyArt.api import bot_asks
        bot_asks.validate_answer(spec, [], "", answers)
        return {"status": "answered", "answers": answers}

    monkeypatch.setattr(bot_tools, "bot_turn_state", lambda: (chat_id, object()))
    monkeypatch.setattr(bot_tools, "_await_ask", answer)
    result = asyncio.run(bot_tools.ask_user({"questions": questions}))
    assert result["confirmed_inputs"] == {
        "product_identity": [identity], "palette": [palette], "deliverables": [hero, *boards],
    }
    assert result["image_plan"] == [pk.ANCHOR_PLAN, *boards]

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    price_calls = []

    async def price(model, inputs):
        price_calls.append((model, inputs))
        return _mock_price(inputs)

    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_threshold", lambda: 0.0)

    def quote(steps):
        return asyncio.run(provider._quote_steps(steps, "en", chat_id=chat_id, active_skill=SKILL))

    anchor, *extensions = _steps()
    anchor["arguments"]["prompt"] = "Amber bottle with a matching Serum label."
    fabricated = {**anchor, "arguments": {**anchor["arguments"], "prompt": "Label the bottle 100ml."}}
    with pytest.raises(PlanQuoteRefused, match="unconfirmed capacity") as fake:
        quote([fabricated])
    assert fake.value.result["kind"] == "confirmedIntakeRefused"
    assert price_calls == []
    _execute(chat_id, [fabricated["arguments"]])
    assert SENT == []
    assert quote([anchor]).units == 1
    preview = pk.lock_request(anchor["arguments"], preview_position=0, chat_id=chat_id)
    assert f'{pk.CAPACITY_HEAD} Print "30ml" legibly' in preview["prompt"]
    _execute(chat_id, [anchor["arguments"]])
    assert SENT[0][1]["refs"] == [PRODUCT]
    assert SENT[0][1]["ratio"] == "3:4"
    assert f"{pk.IDENTITY_HEAD} {identity}" in SENT[0][1]["prompt"]
    assert f'{pk.CAPACITY_HEAD} Print "30ml" legibly' in SENT[0][1]["prompt"]
    _wait(chat_id, [ANCHOR_HOLDER])
    price_calls.clear()

    for step, label in zip(extensions, boards):
        step["text"] = label
        step["arguments"]["refs"] = [PRODUCT, ANCHOR]
        step["arguments"]["prompt"] = f"{label}\nUse the exact confirmed Serum 30 mL product."
    for proposed in (extensions[:1], list(reversed(extensions)), extensions[:2] + extensions[:1]):
        with pytest.raises(PlanQuoteRefused, match="Quote these confirmed extension boards") as short:
            quote(proposed)
        assert short.value.result["expected_rows"] == boards
        assert price_calls == [] and len(SENT) == 1

    confirmed_before_quote = copy.deepcopy(pk._LOCKS[chat_id]["confirmed_intake"])
    followup = quote(extensions)
    assert pk._LOCKS[chat_id]["confirmed_intake"] == confirmed_before_quote
    assert pk._LOCKS[chat_id]["extension_labels"] == boards
    assert followup.ask and followup.units == 3 and followup.total == 0.24
    assert all(row.text.startswith(label) for row, label in zip(followup.lines, boards))
    assert [(m, p["ratio"], p["resolution"], len(p["images"])) for m, p in price_calls] == [
        (SUNBURST_EDIT, "4:3", "2k", 2),
    ] * 3
    assert [json.loads(row.key[2])["refs"] for row in followup.lines] == [[PRODUCT, ANCHOR]] * 3
    # A reordered send still attaches each paid prompt to its own confirmed board.
    _execute(chat_id, [s["arguments"] for s in reversed(extensions)])
    assert len(SENT) == 4
    for (_, sent), label in zip(SENT[1:], reversed(boards)):
        assert sent["refs"] == [PRODUCT, ANCHOR]
        assert f"{pk.SHOWS_HEAD} {label}." in sent["prompt"]
        assert f"{pk.IDENTITY_HEAD} {identity}" in sent["prompt"]
        assert sent["prompt"].count(pk.CAPACITY_HEAD) == 1


def test_live_combined_core_option_quotes_each_confirmed_board():
    chat_id = paid_guard.noturn_key("packaging-combined-confirmed")
    paid_guard.begin_turn(chat_id, text="", provider_text="", lang="zh")
    q = {
        "id": "scope", "prompt": "要交付哪些包装图？",
        "options": [
            {"id": "A", "label": "核心三件：外盒＋瓶标＋内托"},
            {"id": "B", "label": "运输外箱"},
        ],
    }
    spec = bot_tools.bot_asks.validate_spec({"questions": [q]}, skill=SKILL)
    result = pk.record_intake(spec, {"scope": {"selected": ["A"]}}, chat_id=chat_id)
    assert result["confirmed_inputs"]["deliverables"] == ["核心三件：外盒＋瓶标＋内托"]
    assert result["image_plan"] == [pk.ANCHOR_PLAN, "外盒", "瓶标", "内托"]


# --- #963: the built-in agent's plan gate must accept the real anchor ---------------------

def test_plan_gate_binds_the_placed_anchor_and_stays_strict(relay):
    """#963: the gate accepts image 2-4 only when their 2nd ref is the anchor placed this turn.

    The quote names a future anchor (plan sentinel), the submit must name the placed
    image shape. A wrong anchor id, a URL, the pre-placement holder id, a swapped
    order, 1/3/no refs, another product photo, and any prompt/model/count/ratio/
    resolution change are still refused. `paid_key` keeps the strict comparison.
    """
    chat, answers = _chat()
    _seed(chat["id"], answers)
    quote, _, _ = _quote(chat["id"], _steps())
    assert quote is not None
    actual = _actual_calls()
    gate = _PlanGate(chat["id"])
    gate.allow(quote, True)

    # Before image 1 has a placed anchor, extensions are not submittable; image 1 is.
    assert gate.blocks("generate_image", actual[0]) is False
    assert gate.blocks("generate_image", actual[1]) is True
    assert gate.blocks("generate_image", {**actual[1], "refs": [PRODUCT, ANCHOR_PLAN]}) is True

    # Image 1's holder shape is known after submit, but it is not the placed anchor yet.
    _execute(chat["id"], [actual[0]])
    assert gate.blocks("generate_image", {**actual[1], "refs": [PRODUCT, ANCHOR_HOLDER]}) is True
    assert gate.blocks("generate_image", actual[1]) is True

    # wait_generation reports the placed image shape: that is the anchor the gate binds to.
    _wait(chat["id"], [ANCHOR_HOLDER])
    assert gate.blocks("generate_image", actual[1]) is False
    assert gate.blocks("generate_image", actual[2]) is False

    def blocked(**changes):
        args = copy.deepcopy(actual[1])
        args.update(changes)
        return gate.blocks("generate_image", args)

    assert blocked(refs=[PRODUCT, WRONG_ANCHOR])          # wrong anchor id
    assert blocked(refs=[PRODUCT, WRONG_URL])             # wrong URL
    assert blocked(refs=[PRODUCT, WAIT_URL])              # the anchor's URL is not its shape id
    assert blocked(refs=[PRODUCT, ANCHOR_HOLDER])         # the deleted holder id
    assert blocked(refs=[ANCHOR, PRODUCT])                # order: product photo first
    assert blocked(refs=[PRODUCT])                        # 1 ref
    assert blocked(refs=[PRODUCT, ANCHOR, "shape:third"])  # 3 refs
    assert blocked(refs=[])                               # no refs
    assert blocked(refs=[PRODUCT_B, ANCHOR])              # the product photo itself
    assert blocked(prompt="a different extension")
    assert blocked(count=2)
    assert blocked(ratio="3:4")
    assert blocked(resolution="1k")
    assert blocked(model="openai/gpt-image-2.6-sunburst/text-to-image")
    assert blocked(skill="studio-model")
    # Image 1 stays a strict 1-ref product image; adding the anchor to it is refused.
    assert gate.blocks("generate_image", {**actual[0], "refs": [PRODUCT, ANCHOR]}) is True
    # The plan-side placeholder is never a submittable call.
    assert gate.blocks("generate_image", _steps()[1]["arguments"]) is True
    # Dedupe (paid_key) keeps the exact, strict key: a different anchor is a different call.
    from ComfyArt.bot.plan_quote import canon_key
    assert (canon_key("generate_image", actual[1])
            != canon_key("generate_image", {**actual[1], "refs": [PRODUCT, WRONG_ANCHOR]}))
    assert (canon_key("generate_image", actual[1])
            != canon_key("generate_image", {**actual[1], "refs": [PRODUCT, ANCHOR_HOLDER]}))
    # Quote side: only images 2-4 are an extension slot; a two-ref image 1 stays strict.
    img1_two = {**actual[0], "refs": [PRODUCT, PRODUCT_B]}
    assert (canon_key("generate_image", img1_two, plan=True, plan_position=0)
            != canon_key("generate_image", {**img1_two, "refs": [PRODUCT, "shape:other"]},
                         plan=True, plan_position=0))
    assert (canon_key("generate_image", actual[1], plan=True, plan_position=1)
            == canon_key("generate_image", {**actual[1], "refs": [PRODUCT, "shape:any"]},
                         plan=True, plan_position=1))


@pytest.mark.parametrize("staged", [False, True], ids=["legacy", "two_cards"])
def test_agent_loop_plan_gate_submits_all_four_with_the_real_anchor(monkeypatch, staged):
    """Full built-in agent path ($0): one or two quote cards, then four generation submits.

    Goes through LocalLlmProvider.send → agent_loop.run → _dispatch_tools → _PlanGate →
    the real MCP tool handler (lock_request / select_model / _pin_args) with submit mocked,
    not through the handler directly. Before #963 the gate refused images 2-4.
    """
    chat, answers = _chat()
    sent: list[dict] = []

    async def submit(action, args, project, timeout, chat=""):
        if action == "get_canvas":
            return {"shapes": [{"id": shape} for shape in [ANCHOR, "shape:ext2", "shape:ext3", "shape:ext4"]]}
        if action == "wait_generation":
            return {"status": "done", "results": [{
                "id": holder, "status": "done", "placed": True,
                "generation_succeeded": True, "delivered": 1,
                "urls": [WAIT_URL] if holder == ANCHOR_HOLDER else [],
                "shapes": [ANCHOR if holder == ANCHOR_HOLDER else holder]} for holder in args["ids"]]}
        sent.append(copy.deepcopy(dict(args)))
        anchor = ANCHOR_HOLDER if len(sent) == 1 else f"shape:ext{len(sent)}"
        return {"ids": [anchor], "model": args.get("edit_model") or args.get("model")}

    async def approval(label):
        return None

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approval)

    async def real_mcp(session, endpoint, name, arguments):
        """The MCP tool call with the bot chat in context (what api/mcp.py does per request)."""
        token = BOT_CHAT_ID.set(chat["id"])
        guard_token = GUARD_CHAT_ID.set(chat["id"])
        try:
            out = await mcp._tools_call({"name": name, "arguments": arguments})
        finally:
            BOT_CHAT_ID.reset(token)
            GUARD_CHAT_ID.reset(guard_token)
        content = out.get("content") or []
        text = next((b["text"] for b in content if b.get("type") == "text"), "")
        images = [b["data"] for b in content if b.get("type") == "image"]
        return text, images

    rig = Rig(monkeypatch, lambda messages, n: reply("好"), policy={"credits_usd": 5.0})
    monkeypatch.setattr(rig.p, "_mcp_call_tool", real_mcp)

    async def price_call(name, args):
        return 0.05

    async def price_one(model, inputs):
        return _mock_price(inputs)

    async def no_models(feature):
        raise AssertionError(f"a pinned packaging quote must not price the dearest {feature}")

    confirmations = []

    async def confirm_plan(spec, turn, handle, *, run=None, messages=None):
        confirmations.append(spec)
        spec["confirmation_id"] = f"packaging-quote-{len(confirmations)}"
        return "start"

    monkeypatch.setattr(rig.p, "_price_call", price_call)
    monkeypatch.setattr(rig.p, "_price_one", price_one)
    monkeypatch.setattr(rig.p, "_models_for", no_models)
    monkeypatch.setattr(rig.p, "_threshold", lambda: 0.0)
    monkeypatch.setattr(rig.p, "_confirm_plan", confirm_plan)

    captured: dict = {"quotes": [], "routed": []}
    real_quote = rig.p._quote_steps
    real_route = LocalLlmProvider._quote_route

    async def quote_capture(steps, lang, **options):
        quote = await real_quote(steps, lang, **options)
        captured["quotes"].append(quote)
        return quote

    def route_capture(tool, args, position=0, *, chat_id=None, lang=None):
        model, inputs = real_route(tool, args, position=position, chat_id=chat_id, lang=lang)
        captured["routed"].append({"position": position, "model": model, "inputs": copy.deepcopy(inputs)})
        return model, inputs

    monkeypatch.setattr(rig.p, "_quote_steps", quote_capture)
    monkeypatch.setattr(rig.p, "_quote_route", route_capture)

    plan = _steps()
    state: dict = {}

    def script(messages, n):
        if n == 0:
            return calls(("quote_plan", {"steps": plan[:1] if staged else plan}))
        if n == 1:
            return calls(("generate_image", copy.deepcopy(plan[0]["arguments"])))
        if n == 2:
            return calls(("wait_generation", {"ids": [_anchor_from(messages)]}))
        if n == 3 and staged:
            state["anchor"] = _anchor_from(messages)
            followup = copy.deepcopy(plan[1:])
            for step in followup:
                step["arguments"]["refs"] = [PRODUCT, state["anchor"]]
            return calls(("quote_plan", {"steps": followup}))
        offset = 1 if staged else 0
        if 3 + offset <= n <= 5 + offset:
            state.setdefault("anchor", _anchor_from(messages))
            args = copy.deepcopy(plan[n - 2 - offset]["arguments"])
            args["refs"] = [PRODUCT, state["anchor"]]
            return calls(("generate_image", args))
        if n == 6 + offset:
            return calls(("wait_generation", {"ids": ["shape:ext2", "shape:ext3", "shape:ext4"]}))
        return reply("好")

    rig.script = script
    from ComfyArt.bot.providers import TurnHandle, TurnRequest
    events: list = []

    async def emit(event):
        events.append(event)

    res = asyncio.run(rig.p.send(
        TurnRequest(chat_id=chat["id"], user_text="用这张产品图做一套包装。", lang="zh",
                    mcp_endpoint="http://x/mcp", model="m", goal_text=""),
        emit, TurnHandle()))

    quotes = captured["quotes"]
    assert [quote.total for quote in quotes] == ([0.05, 0.24] if staged else [0.29])
    assert len(confirmations) == len(quotes)
    lines = [line for quote in quotes for line in quote.lines]
    assert [line.amount for line in lines] == [0.05, 0.08, 0.08, 0.08]
    if staged:
        for line in lines[1:]:
            assert json.loads(line.key[2])["refs"] == [PRODUCT, ANCHOR]
            assert json.loads(line.raw_key[2])["refs"] == [PRODUCT, ANCHOR]
    # The gate let every step through and the real handler submitted it.
    assert len(sent) == 4
    assert len(captured["routed"]) == 4
    refuse = _PLAN_REFUSE["zh"]
    for event in events:
        text = str(getattr(event, "text", "") or "")
        if event.t == "tool_result":
            assert refuse not in text, text
    assert not res.error
    assert res.run["status"] == "done"
    check = res.run["self_check"]
    assert (check["expected"], check["generated"], check["placed"], check["self_check"]) == (4, 4, 4, "pass")

    for i, (index, role, ratio, resolution, refs, price) in enumerate(EXPECTED):
        routed = captured["routed"][i]
        got = routed["inputs"]
        submitted = sent[i]
        assert routed["position"] == (max(0, i - 1) if staged else i)
        assert (got["image_index"], got["image_role"]) == (index, role)
        assert (got["ratio"], got["resolution"]) == (ratio, resolution) == (submitted["ratio"], submitted["edit_resolution"])
        assert len(got["images"]) == refs == len(submitted["refs"])
        assert routed["model"] == submitted["edit_model"] == SUNBURST_EDIT
        assert submitted["count"] == 1
        assert submitted["refs"][0] == PRODUCT
        assert _mock_price({"ratio": submitted["ratio"], "resolution": submitted["edit_resolution"],
                            "images": submitted["refs"]}) == price == lines[i].amount
    # The plan placeholder is never sent to a supplier; the placed anchor replaces it.
    assert all(a["refs"] == [PRODUCT] if i == 0 else a["refs"] == [PRODUCT, ANCHOR]
               for i, a in enumerate(sent))
    assert all(ANCHOR_PLAN not in json.dumps(a) for a in sent)


def test_archived_packaging_photos_route_identically_in_both_quotes_and_submits(relay):
    fixture = json.loads((Path(__file__).parent / "fixtures/product_packaging_typography_1186.json").read_text())
    chat, answers = _chat(fixture["user_text"])
    chat_id = chat["id"]
    _seed(chat_id, answers)
    rows = [dict(row, refs=[PRODUCT] if i == 0 else [PRODUCT, ANCHOR]) for i, row in enumerate(fixture["rows"])]

    def steps(args):
        return [{"text": row["prompt"].splitlines()[0], "tool": "generate_image", "arguments": row} for row in args]

    first, anchor, _ = _quote(chat_id, steps(rows[:1]))
    assert first is not None and len(first.lines) == 1
    _execute(chat_id, rows[:1])
    _wait(chat_id, [ANCHOR_HOLDER])
    second, extensions, _ = _quote(chat_id, steps(rows[1:]))
    assert second is not None and len(second.lines) == 3
    _execute(chat_id, rows[1:])
    assert len(SENT) == 4
    for expected, quoted, (action, submitted) in zip(rows, anchor + extensions, SENT, strict=True):
        assert action == "generate_image"
        assert quoted["model"] == submitted["edit_model"] == SUNBURST_EDIT
        assert quoted["inputs"]["ratio"] == submitted["ratio"] == expected["ratio"]
        assert quoted["inputs"]["resolution"] == submitted["edit_resolution"] == "2k"
        assert len(quoted["inputs"]["images"]) == len(submitted["refs"]) == len(expected["refs"])


def test_wrong_anchor_quote_emits_refusal_without_a_completed_step(monkeypatch, relay):
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    chat, answers = _chat()
    chat_id = chat["id"]
    _seed(chat_id, answers)
    actual = _actual_calls()
    _execute(chat_id, actual[:1])
    _wait(chat_id, [ANCHOR_HOLDER])
    steps = [dict(step, arguments=args) for step, args in zip(_steps()[1:], actual[1:], strict=True)]
    steps[1]["arguments"] = {**actual[2], "refs": [PRODUCT, WRONG_ANCHOR]}
    rig = Rig(monkeypatch, [calls(("quote_plan", {"steps": steps})), reply("请使用正确的锚图。")])
    effects = []
    events = []

    async def unexpected(*args, **kwargs):
        effects.append("price or confirmation")
        raise AssertionError(effects[-1])

    async def emit(event):
        events.append(event)

    monkeypatch.setattr(rig.p, "_price_one", unexpected)
    monkeypatch.setattr(rig.p, "_confirm_plan", unexpected)
    run = asyncio.run(rig.p.send(TurnRequest(chat_id=chat_id, user_text="用这张产品图做一套包装。", lang="zh",
                                             mcp_endpoint="http://x/mcp", model="m", goal_text=""),
                                 emit, TurnHandle()))

    refusals = [event for event in events if event.t == "tool_result" and event.name == "quote_plan"]
    [refused] = refusals
    assert refused.is_error
    detail = json.loads(refused.text)
    assert detail["kind"] == "packagingAnchorRefused"
    assert detail["submitted"] is False and detail["charged"] is False
    assert not run.error and not effects and not rig.mcp and len(SENT) == 1
    [stop] = [event.input for event in events if event.t == "run_stop"]
    assert stop["done"] == "已完成：无"
