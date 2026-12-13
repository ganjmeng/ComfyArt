"""#1135 (#911 #43 crt-interface): plaza direct entry, one-round zero-preselect ask_user,
and a single confirmed 4:3 CRT hero. $0 — no paid API calls."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ComfyArt.api import bot_asks
from ComfyArt.bot import plan_quote as pq
from ComfyArt.bot.skill_output import (
    AGENT_PLAN_RATIO_PIXELS,
    CALL_PLAN_SKILLS,
    OUTPUTS,
    TYPE_OUTPUTS_982,
    TYPED_USER_RATIOS_994,
    USER_RATIOS,
    VIDEO_SKILLS,
    agent_visible_output,
    strip_ask_preselect,
    apply_generate,
    resolve,
    run_hint,
)

ROOT = Path(__file__).resolve().parent.parent
SID = "crt-interface"
SKILLS_TS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
ZH = json.loads((ROOT / "src/locales/zh.json").read_text(encoding="utf-8"))
EN = json.loads((ROOT / "src/locales/en.json").read_text(encoding="utf-8"))


def _entry() -> str:
    m = re.search(rf"\{{ id: '{SID}', name: t\('[^']+'\), instructions: [\s\S]*?inputs: [^\n]+\}},", SKILLS_TS)
    assert m, "crt-interface skill entry missing"
    return m.group(0)


def _instructions() -> str:
    m = re.search(r"instructions:\s*'((?:\\'|[^'])*)'", _entry())
    assert m, "instructions missing"
    return m.group(1).replace("\\'", "'").replace("\\n", "\n")


def test_locales_cover_featured_and_hover_pins_stay():
    assert ZH["skills.crtInterface"] == "CRT 复古界面"
    assert EN["skills.crtInterface"] == "CRT Retro Interface"
    assert ZH["skills.desc.crt-interface"] == "主题化 CRT 复古界面插画"
    assert EN["skills.desc.crt-interface"] == "Theme-driven CRT retro interface illustrations"
    assert ZH["skills.cat.crt-interface"] == "社媒"
    assert EN["skills.cat.crt-interface"] == "Social Media"
    e = _entry()
    assert "cover: cover812('crt-interface')" in e
    assert "examples: ex812('crt-interface', [1, 2])" in e
    assert "featured: feat812('crt-interface', [1, 2])" in e
    assert "video:" not in e  # #812 hover stays unset
    for alias in (SID, "CRT 复古界面", "CRT Retro Interface"):
        assert resolve(alias) == SID


def test_plaza_direct_entry_drops_presets_and_uses_reference_card_inputs():
    e = _entry()
    assert "plazaComposerDefault: true" in e
    assert e.index("plazaComposerDefault: true") < e.index("inputs:")
    assert "presets:" not in e
    assert "P('" not in e
    assert "inputs: REF_CARD_INPUTS_687" in e
    for gone in ("P('green'", "P('amber'", "P('blue'", "I('theme'", "VISUAL"):
        assert gone not in e, gone


def test_backend_and_frontend_single_4_3_agent_plan():
    assert SID not in TYPE_OUTPUTS_982
    row = OUTPUTS[SID]
    assert (row["width"], row["height"], row["ratio"], row["images"]) == (2048, 1536, "4:3", 1)
    assert row["images_max"] == 1
    assert row["media"] == "image"
    assert row["agent_plan"] is True
    assert row["no_template_default"] is True
    assert row["no_placeholder_quote"] is True
    assert row["ratio_pixels"] is AGENT_PLAN_RATIO_PIXELS
    assert row["ratio_pixels"]["4:3"] == (2048, 1536)
    assert row["always_confirm"] is True
    assert row["confirm_ttl_s"] == 600
    assert row["ask_allow_other"] is True
    assert "calls" not in row and "provisional" not in row
    assert SID not in CALL_PLAN_SKILLS
    assert SID not in VIDEO_SKILLS
    assert USER_RATIOS[SID] == dict(TYPED_USER_RATIOS_994)
    assert USER_RATIOS[SID]["4:3"] == AGENT_PLAN_RATIO_PIXELS["4:3"]

    m = re.search(rf"'{SID}':\s*\{{([^}}]+)\}}", SKILLS_TS)
    assert m, "SKILL_OUTPUT crt-interface missing"
    body = m.group(1)
    for needle in (
        "width: 2048", "height: 1536", "ratio: '4:3'", "images: 1", "images_max: 1",
        "media: 'image'", "agent_plan: true", "no_placeholder_quote: true",
        "ratio_pixels: AGENT_PLAN_RATIO_PIXELS",
    ):
        assert needle in body, needle
    assert "calls:" not in body and "provisional:" not in body

    vis = agent_visible_output(row, "")
    assert vis is not None
    for key in ("width", "height", "ratio", "images"):
        assert key not in vis
    assert vis["ratio_pixels"] == list(AGENT_PLAN_RATIO_PIXELS)


def test_instructions_are_one_round_zero_preselect_and_one_hero():
    instr = _instructions()
    low = instr.lower()
    assert low.startswith("you are a production crt retro-interface illustrator")
    assert "call ask_user once" in low
    assert "nothing is preselected" in low and "allow_other true on every question" in low
    assert "phosphor color" in low and "interface information modules" in low and "aspect ratio" in low
    assert "do not hardcode the question count, wording, options, pixel size, or model name" in low
    assert "wait for the user to submit before quoting or generating" in low
    assert 'call quote_plan once for a single still (skill="crt-interface", count=1)' in low
    assert "default to 4:3" in low and "output lock ratio table" in low
    assert "wait for explicit confirmation" in low
    assert "call generate_image once with count=1" in low and "call wait_generation and stop" in low
    assert "never generate video or auto-continue" in low
    assert "count_table" not in low and "palette_table" not in low and "ratio_table" not in low
    assert "hard-pixel" in low and "no gradients" in low and "no transparency" in low
    assert "scanlines" in low and "barrel distortion" in low
    assert "deep ink" in low and "classic green phosphor" in low
    assert "unframed foreground" in low
    assert "mascot identity anchor" in low and "invent an exaggerated terminal mascot" in low
    assert "ref_modes content" in low
    assert "in quotes" in low and "tait-crt-interface-skill" in low
    for banned in (
        "lovart", "uploaded file", "seedream", "nano-banana", "nano banana",
        "flux", "gpt-image", "gpt image", "taktflow", "mora atelier", "2048", "1536", "1024",
    ):
        assert banned not in low, banned


def test_apply_generate_quotes_one_4_3_and_skips_placeholder():
    frame = apply_generate(
        {"skill": SID, "prompt": "crt hero", "ratio": "4:3", "count": 5},
        SID,
    )
    assert (frame["width"], frame["height"], frame["ratio"], frame["count"]) == (2048, 1536, "4:3", 1)
    assert frame["size_lock"] is True
    assert frame["skill"] == SID
    bare = apply_generate({"skill": SID, "prompt": "hero"}, SID)
    assert "width" not in bare and "height" not in bare and "size_lock" not in bare
    hint = run_hint(SID)
    assert "skill='crt-interface'" in hint
    assert "quote_plan" in hint
    assert "4:3" in hint
    assert "deliver exactly 3" not in hint and "deliver exactly 5" not in hint
    assert "PROVISIONAL" not in hint
    assert "2048" not in hint and "1536" not in hint
    assert "at most 1 image" in hint


def test_ask_allow_other_strips_preselect_on_every_question():
    raw = {
        "questions": [
            {
                "id": "phosphor",
                "prompt": "磷光配色？",
                "allow_other": False,
                "defaults": ["green"],
                "options": [
                    {"id": "green", "label": "经典绿磷光（推荐）"},
                    {"id": "amber", "label": "琥珀"},
                ],
            },
            {
                "id": "modules",
                "prompt": "界面要哪些信息模块？",
                "allow_other": False,
                "options": [
                    {"id": "wave", "label": "波形示波器 (Recommended)"},
                    {"id": "seq", "label": "16 步音序器"},
                ],
            },
            {
                "id": "ratio",
                "prompt": "画幅？",
                "allow_other": False,
                "options": [
                    {"id": "43", "label": "4:3"},
                    {"id": "169", "label": "16:9"},
                ],
            },
        ]
    }
    out = strip_ask_preselect(raw, SID)
    blob = json.dumps(out, ensure_ascii=False)
    assert "推荐" not in blob and "Recommended" not in blob and "defaults" not in blob
    assert all(q["allow_other"] is True for q in out["questions"])
    spec = bot_asks.validate_spec(out)
    assert all(q["allow_other"] is True and not q.get("defaults") for q in spec["questions"])


async def test_single_hero_quote_always_confirms_under_the_line():
    async def _pricer(_model: str, _params: dict):
        return 0.04

    async def _models(_kind: str):
        return [("openai/gpt-image-2.6-flare/edit", 0.04)]

    q = await pq.build_quote(
        [{
            "tool": "generate_image",
            "arguments": {
                "prompt": "PULSE-84 4:3 CRT phosphor hero",
                "count": 1,
                "skill": SID,
                "ratio": "4:3",
            },
        }],
        "zh",
        threshold=100.0,
        pricer=_pricer,
        models_for=_models,
    )
    assert q is not None and q.ask is True
    assert len(q.lines) == 1
    assert q.lines[0].units == 1
    assert q.total == 0.04
    one = apply_generate(
        {"skill": SID, "prompt": "crt hero", "ratio": "4:3", "count": 1},
        SID,
    )
    assert (one["width"], one["height"], one["ratio"], one["count"]) == (2048, 1536, "4:3", 1)


@pytest.mark.parametrize("choice", ["start", "cancel"])
async def test_dispatch_quotes_and_sends_at_most_one_hero(monkeypatch, choice):
    from ComfyArt.bot.local_llm import LocalLlmProvider, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(chat_id="crt-quote", user_text="Make a CRT hero", lang="en",
                       mcp_endpoint="http://127.0.0.1/mcp", model="m")
    run = provider._paid_run_context(turn, window=32768, lang="en", policy=provider._run_policy())
    run.current_skill = SID
    starts, submits, quote_uses = [], [], []

    async def price(model, inputs):
        return 0.04

    async def budget_price(name, args):
        return 0.04

    async def confirm(spec, turn, handle, **kwargs):
        assert not submits
        spec["confirmation_id"] = "crt-approval"
        starts.append(spec)
        return choice

    async def call(session, endpoint, name, args):
        assert name == "generate_image"
        submits.append(args)
        return '{"ids": ["shape:hero"], "submitted": true}', []

    async def emit(event):
        if event.t == "tool_use" and event.name == "quote_plan":
            quote_uses.append(event.input)

    monkeypatch.setattr(provider, "_quote_route", lambda *args: ("test/image-model", {}))
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", call)
    run.pricer = budget_price
    args = {"skill": SID, "prompt": "PULSE-84 hero", "ratio": "4:3", "count": 5}
    steps = [
        {"tool": "generate_image", "arguments": args},
        {"tool": "generate_image", "arguments": {**args, "prompt": "Unapproved alternate"}},
    ]
    batch = [
        {"id": "quote", "function": {"name": "quote_plan", "arguments": json.dumps({"steps": steps})}},
        *({"id": f"image-{i}", "function": {"name": "generate_image", "arguments": json.dumps(args)}}
          for i in range(2)),
    ]
    await provider._dispatch_tools(
        batch, session=None, turn=turn, emit=emit, handle=TurnHandle(), messages=[], done=[], lang="en",
        skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": run},
        gate=_PlanGate(turn.chat_id), usage=None, llm_model="m",
    )

    [approval] = starts
    assert approval["kind"] == "plan_quote" and len(approval["lines"]) == 1
    assert approval["total"] == "4 credits"
    [quote_use] = quote_uses
    [step] = quote_use["steps"]
    assert step["arguments"]["count"] == 1
    if choice == "start":
        [frame] = submits
        assert (frame["width"], frame["height"], frame["ratio"], frame["count"]) == (2048, 1536, "4:3", 1)
        assert frame["prompt"] == args["prompt"]
    else:
        assert submits == []


@pytest.mark.parametrize("same_batch", [False, True])
async def test_mixed_quote_preserves_each_approved_row_across_restore(monkeypatch, same_batch):
    from ComfyArt.api.run_store_sqlite import SqliteRunStore
    from ComfyArt.bot.local_llm import LocalLlmProvider, _PLAN_REFUSE, _PlanGate
    from ComfyArt.bot.providers import TurnHandle, TurnRequest

    chat = "crt-mixed-quote"
    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
    turn = TurnRequest(chat_id=chat, user_text="Create a CRT hero and a presentation visual", lang="en",
                       mcp_endpoint="http://127.0.0.1/mcp", model="m")
    run = provider._paid_run_context(turn, window=32768, lang="en", policy=provider._run_policy())
    store = run.store = SqliteRunStore()
    run.current_skill = SID
    store.create_run(run_id=run.run_id, chat_id=chat, message_id="", mode=run.mode, goal=run.goal,
                     owner_id=run.owner_id, workspace_id=run.workspace_id, project_id=run.project_id,
                     state=run.state())
    assert store.acquire_lease(run.run_id, run.lease_owner, float(run.policy["lease_s"]))
    confirmations, submits, results = [], [], {}

    async def price(model, inputs):
        return 0.04

    async def budget_price(name, args):
        return 0.04

    async def confirm(spec, turn, handle, **kwargs):
        assert not submits
        spec["confirmation_id"] = "mixed-approval"
        confirmations.append(spec)
        return "start"

    async def call(session, endpoint, name, args):
        submits.append((name, args))
        return json.dumps({"ids": [f"shape:asset-{len(submits)}"], "submitted": True}), []

    async def emit(event):
        if event.t == "tool_result":
            results[event.id] = event.text

    def tool_call(call_id, name, arguments):
        return {"id": call_id, "function": {"name": name, "arguments": json.dumps(arguments)}}

    async def dispatch(ctx, calls):
        await provider._dispatch_tools(
            calls, session=None, turn=turn, emit=emit, handle=TurnHandle(), messages=[], done=[], lang="en",
            skill_cache={}, loop={"repeat": 0, "last_key": "", "cache_hits": 0, "gens": {}, "run": ctx},
            gate=_PlanGate(chat, ctx.confirmed_plan_scope), usage=None, llm_model="m",
        )

    monkeypatch.setattr(provider, "_quote_route", lambda *args: ("test/model", {}))
    monkeypatch.setattr(provider, "_price_one", price)
    monkeypatch.setattr(provider, "_confirm_plan", confirm)
    monkeypatch.setattr(provider, "_mcp_call_tool", call)
    run.pricer = budget_price
    crt = {"skill": SID, "prompt": "CRT hero", "ratio": "4:3", "count": 5}
    slide = {"skill": "ppt-visual", "prompt": "Presentation visual", "ratio": "16:9", "count": 1}
    video = {"prompt": "A separate approved video", "duration": 5}
    steps = [
        {"tool": "generate_image", "arguments": crt},
        {"tool": "generate_image", "arguments": {**crt, "prompt": "Skip the duplicate CRT line"}},
        {"tool": "generate_video", "arguments": video},
        {"tool": "generate_image", "arguments": slide},
    ]
    if same_batch:
        await dispatch(run, [tool_call("quote", "quote_plan", {"steps": steps}),
                             tool_call("crt", "generate_image", crt),
                             tool_call("video", "generate_video", video),
                             tool_call("slide", "generate_image", slide)])
        assert len(confirmations) == 1
        assert [args["prompt"] for _, args in submits] == [crt["prompt"], video["prompt"], slide["prompt"]]
        assert [row["remaining"] for row in run.confirmed_image_rows] == [0, 0]
        return
    await dispatch(run, [tool_call("quote", "quote_plan", {"steps": steps}),
                         tool_call("crt", "generate_image", crt),
                         tool_call("video", "generate_video", video)])
    assert len(confirmations) == 1 and len(confirmations[0]["lines"]) == 3
    assert confirmations[0]["total"] == "12 credits"
    assert run.confirmed_image_quote == ("mixed-approval", 2)
    assert [row["remaining"] for row in run.confirmed_image_rows] == [0, 1]
    assert run.count_table_sent == {"mixed-approval": 1}
    run.checkpoint()

    restored = provider._paid_run_context(turn, window=32768, lang="en", policy=provider._run_policy())
    state = store.get_run(run.run_id)["state"]
    restored.current_skill = SID
    restored.pricer = budget_price
    restored.paid = state["paid"]
    restored.load_persisted_counters(state)
    assert [row["remaining"] for row in restored.confirmed_image_rows] == [0, 1]
    results.clear()
    await dispatch(restored, [tool_call("crt", "generate_image", crt),
                              tool_call("duplicate", "generate_image", crt),
                              tool_call("extra", "generate_image", {**slide, "prompt": "An extra slide"}),
                              tool_call("slide", "generate_image", slide)])

    assert restored.confirmed_image_quote == ("mixed-approval", 2)
    assert [row["remaining"] for row in restored.confirmed_image_rows] == [0, 0]
    assert restored.count_table_sent == {"mixed-approval": 2}
    assert [args["prompt"] for _, args in submits] == [crt["prompt"], video["prompt"], slide["prompt"]]
    assert "shape:asset-1" in results["crt"]
    assert results["duplicate"] == _PLAN_REFUSE["en"]
    assert results["extra"] == _PLAN_REFUSE["en"]
