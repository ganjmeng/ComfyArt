"""product-to-packaging flow (Lovart e304e2fa7d22fc6c560d3ba1cb628423f03ebc46, skill 2q60dfulue4g).

Lovart's Product to Packaging System on one product photo (「用这张产品图做一套包装。」): one ask card
of three questions (1 of 3, nothing preselected, free-text last row, question 3 multi-select), then
GPT Image 2.6 Sunburst delivers 4 images: the anchor (3:4) and three extensions of it (4:3).

Question 1's product noun and the options of questions 1 and 2 are written from the product photo
(Lovart: 「这瓶滴管产品」, 护肤精华油 / 口服酊剂 / 香氛, 琥珀棕 / 琥珀为主 / 深墨绿); the server keeps them and
locks everything else.

$0: no WaveSpeed call. submit_command and the run approval are mocked. Pins and the untouched
files are locked by literal sha256 values (no historical git objects, so a depth-1 clone works);
bot/skill_output.py is pinned to the #1048 revision (plaza skill read and Output lock
hide placeholder pixels; ratio table is names only; collection templates stay).
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import uuid
from pathlib import Path

import pytest

from ComfyArt.api import bot_asks, paid_guard
from ComfyArt.api import product_packaging as pk
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import GUARD_CHAT_ID

ROOT = Path(__file__).resolve().parents[1]
SKILLS = (ROOT / "src/skills.ts").read_text(encoding="utf-8")
SUNBURST_EDIT = "openai/gpt-image-2.6-sunburst/edit"
SUNBURST_T2I = "openai/gpt-image-2.6-sunburst/text-to-image"

# Lovart e304e2fa card (question-card-1-*.png; notes.txt Q&A log), verbatim. Live parts as Lovart wrote them
# for the dropper bottle.
LOVART_Q1 = "这瓶滴管产品具体是什么？品牌名/产品名怎么定（直接决定包装上的文案与必要信息版面）"
LOVART_Q1_OPTS = ["护肤精华油 / Serum（30ml 滴管瓶）", "口服酊剂 / 保健滴剂", "香氛 / 身体护理油"]
LOVART_Q2 = "包装的主色方向选哪个？"
LOVART_Q2_OPTS = ["琥珀棕 ＋ 暖沙白，延续产品照片", "琥珀为主 ＋ 蓝色品牌色点缀", "深墨绿 ＋ 暖沙白"]
LOVART_Q3 = "这套包装要交付到哪个范围？（可多选）"
LOVART_Q3_OPTS = ["核心三件：外盒 ＋ 瓶标 ＋ 内托", "延伸件：运输箱 ＋ 手提袋 ＋ 封条/感谢卡",
                  "变体家族：同系列多支 / 多香型陈列", "技术件：标注尺寸的结构的构图纸 ＋ 平面刀版稿"]
PLACEHOLDERS = {
    "zh": ["自己填：品类 ＋ 品牌名 ＋ 产品名（不给的话我会先提案一版）...", "其它方向...", "其它，请直接输入..."],
    "en": ["Write your own: category + brand name + product name (if not, I'll propose one first)...",
           "Another direction...", "Other, type it here..."],
}
# en UI only (Lovart showed zh): our translation, locked the same way.
EN_Q1 = ("What exactly is this dropper product? How should the brand name / product name be set "
         "(it decides the copy and the required-info layout on the packaging)")
EN_Q2 = "Which main color direction for the packaging?"
EN_Q3 = "Which scope should this packaging set cover? (multi-select)"
EN_Q3_OPTS = ["Core three: outer box + bottle label + inner tray",
              "Extensions: shipping carton + tote bag + seal / thank-you card",
              "Variant family: several in the same line / multi-scent display",
              "Technical: dimensioned structural drawing + flat dieline"]
# Default / missing-noun fallback (product #930: not Lovart's dropper-bottle noun).
FALLBACK_Q1 = "这款产品具体是什么？品牌名/产品名怎么定（直接决定包装上的文案与必要信息版面）"
FALLBACK_Q1_EN = ("What exactly is this product? How should the brand name / product name be set "
                  "(it decides the copy and the required-info layout on the packaging)")
FIXED = {"zh": (LOVART_Q1, LOVART_Q2, LOVART_Q3, LOVART_Q3_OPTS), "en": (EN_Q1, EN_Q2, EN_Q3, EN_Q3_OPTS)}
IDS = ["pk_product", "pk_color", "pk_scope"]


def _opts(labels):
    return [{"id": "ABCD"[i], "label": lb} for i, lb in enumerate(labels)]


# What Lovart's own card would look like as an ask_user call.
LOVART_CALL = {
    "questions": [
        {"id": "pk_product", "prompt": LOVART_Q1, "options": _opts(LOVART_Q1_OPTS), "page": 1, "allow_other": True},
        {"id": "pk_color", "prompt": LOVART_Q2, "options": _opts(LOVART_Q2_OPTS), "page": 1, "allow_other": True},
        {"id": "pk_scope", "prompt": LOVART_Q3, "options": _opts(LOVART_Q3_OPTS), "page": 1, "allow_other": True,
         "min_selections": 1, "max_selections": 4},
    ],
    "page_count": 3, "allow_skip": True,
}
EN_LIVE = {
    "pk_product": ["Skincare serum oil / Serum (30ml dropper bottle)", "Oral tincture / wellness drops", "Fragrance / body oil"],
    "pk_color": ["Amber brown + warm sand white, from the product photo", "Mostly amber + a blue brand accent",
                 "Deep ink green + warm sand white"],
}
EN_CALL = {
    "questions": [
        {"id": "pk_product", "prompt": EN_Q1, "options": _opts(EN_LIVE["pk_product"])},
        {"id": "pk_color", "prompt": EN_Q2, "options": _opts(EN_LIVE["pk_color"])},
        {"id": "pk_scope", "prompt": EN_Q3, "options": _opts(EN_Q3_OPTS), "max_selections": 4},
    ],
    "page_count": 3, "allow_skip": True,
}
LIVE = {"zh": {"pk_product": LOVART_Q1_OPTS, "pk_color": LOVART_Q2_OPTS}, "en": EN_LIVE}
CALL = {"zh": LOVART_CALL, "en": EN_CALL}


@pytest.fixture(autouse=True)
def no_paid_keys(monkeypatch):
    for key in ("WAVESPEED_API_KEY", "DEEPSEEK_API_KEY", "REPLICATE_API_TOKEN"):
        monkeypatch.delenv(key, raising=False)


def _instructions() -> str:
    m = re.search(r"\{ id: 'product-to-packaging', name: t\('skills.productToPackaging'\), instructions: '((?:\\.|[^'\\])*)'", SKILLS)
    assert m, "product-to-packaging instructions did not parse"
    return (
        m.group(1)
        .replace("\\\\", "\0")
        .replace("\\n", "\n")
        .replace("\\'", "'")
        .replace('\\"', '"')
        .replace("\\t", "\t")
        .replace("\0", "\\")
    )


def _with_lang(lang: str | None, goal_text: str, fn):
    chat = paid_guard.noturn_key(f"pk-{uuid.uuid4().hex}")
    token = GUARD_CHAT_ID.set(chat)
    try:
        if lang is not None:
            paid_guard.begin_turn(chat, text=goal_text, provider_text="", lang=lang)
        return fn()
    finally:
        GUARD_CHAT_ID.reset(token)
        paid_guard.TURNS.pop(chat, None)


def _assert_card(spec: dict, lang: str, q1: str | None = None, live: dict | None = None, scope_labels: list | None = None) -> None:
    p1, p2, p3, scope = FIXED[lang]
    assert spec["page_count"] == 3
    assert spec["allow_skip"] is True
    assert "defaults" not in spec
    qs = spec["questions"]
    assert [q["id"] for q in qs] == IDS
    assert [q["prompt"] for q in qs] == [q1 or p1, p2, p3]
    assert spec["prompt"] == qs[0]["prompt"]
    for q, placeholder in zip(qs, PLACEHOLDERS[lang]):
        assert q["page"] == 1 and q["allow_other"] is True, q["id"]
        assert q["placeholder"] == placeholder, q["id"]
        assert "defaults" not in q, q["id"]
        assert not any(o.get("recommended") for o in q["options"]), q["id"]
        assert not any("推荐" in o["label"] or "ecommended" in o["label"] for o in q["options"]), q["id"]
    assert [o["label"] for o in qs[2]["options"]] == (scope_labels or scope)
    assert [o["id"] for o in qs[2]["options"]] == ["A", "B", "C", "D"]
    assert qs[2]["min_selections"] == 1 and qs[2]["max_selections"] == 4  # 可多选
    for q in qs[:2]:
        if live is not None:
            assert [o["label"] for o in q["options"]] == live[q["id"]], q["id"]
        if q["options"]:
            assert [o["id"] for o in q["options"]] == ["A", "B", "C"][:len(q["options"])]
            assert q["min_selections"] == 1 and q["max_selections"] == 1, q["id"]


# --- card ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("lang", ["zh", "en"])
def test_lovart_card_goes_through_unchanged(lang):
    """Lovart's own card (as an ask_user call) is the card we show: titles, options, placeholders."""
    spec = _with_lang(lang, "", lambda: bot_asks.validate_spec(json.loads(json.dumps(CALL[lang]))))
    _assert_card(spec, lang, live=LIVE[lang])


def test_zh_fixed_text_is_lovart_e304e2fa_verbatim():
    zh = {q["id"]: q for q in pk.CARD["zh"]}
    # Q1 noun is live from the photo; the locked default is the generic fallback.
    assert zh["pk_product"]["prompt"] == FALLBACK_Q1
    assert pk.FALLBACK_SUBJECT["zh"] + pk.PRODUCT_REST["zh"] == FALLBACK_Q1
    assert pk.LOVART_SUBJECT["zh"] + pk.PRODUCT_REST["zh"] == LOVART_Q1
    assert zh["pk_color"]["prompt"] == LOVART_Q2
    assert zh["pk_scope"]["prompt"] == LOVART_Q3
    assert [o["label"] for o in zh["pk_scope"]["options"]] == LOVART_Q3_OPTS
    assert [zh[i]["placeholder"] for i in IDS] == PLACEHOLDERS["zh"]
    assert zh["pk_product"]["options"] is None and zh["pk_color"]["options"] is None  # live, from the photo
    assert pk.PAGE_COUNT == 3


@pytest.mark.parametrize("lang,ui,goal", [("zh", "zh", ""), ("en", "en", ""), ("zh", "en", "用这张产品图做一套包装。"),
                                          ("en", "zh", "Make a packaging set from this product photo.")])
def test_model_card_is_rewritten_to_the_locked_skeleton_in_the_ask_card_language(lang, ui, goal):
    # A sloppy model card: short titles, pages 1/2/3, a default, a recommended flag, 4 options,
    # invented question-3 options, an extra invented question, allow_skip false.
    raw = {
        "questions": [
            {"id": "q1", "prompt": "这瓶滴管产品具体是什么？品牌名/产品名怎么定",
             "options": [{"id": "1", "label": "护肤精华油（推荐）", "recommended": True}, {"id": "2", "label": "口服酊剂"},
                         {"id": "3", "label": "香氛"}, {"id": "4", "label": "发油"}], "defaults": ["1"], "page": 1},
            {"id": "pk_color", "prompt": "主色？", "options": [{"id": "a", "label": "琥珀棕"}, {"id": "b", "label": "深墨绿"}], "page": 2},
            {"id": "pk_scope", "prompt": "交付范围？", "options": [{"id": "a", "label": "只要外盒"}, {"id": "b", "label": "全套"}],
             "page": 3, "max_selections": 1},
            {"id": "q4", "prompt": "要不要烫金？", "options": [{"id": "a", "label": "要"}, {"id": "b", "label": "不要"}], "page": 3},
        ],
        "page_count": 4,
        "allow_skip": False,
    }
    spec = _with_lang(ui, goal, lambda: bot_asks.validate_spec(raw))
    # Q3 wording is live per letter (matched by position here); wrong language -> reference wording.
    # The raw Q1 noun is zh (这瓶滴管产品); kept on a zh card, generic fallback on an en card.
    scope = ["只要外盒", "全套"] + LOVART_Q3_OPTS[2:] if lang == "zh" else EN_Q3_OPTS
    q1 = LOVART_Q1 if lang == "zh" else FALLBACK_Q1_EN
    _assert_card(spec, lang, q1=q1, scope_labels=scope)
    qs = spec["questions"]
    assert [o["label"] for o in qs[0]["options"]] == ["护肤精华油", "口服酊剂", "香氛"]  # live, cut to 3, no 推荐
    assert [o["label"] for o in qs[1]["options"]] == ["琥珀棕", "深墨绿"]
    assert "要不要烫金" not in json.dumps(spec, ensure_ascii=False)


@pytest.mark.parametrize("prompt,lang,expected", [
    (LOVART_Q1, "zh", LOVART_Q1),
    ("这罐面霜具体是什么？品牌名/产品名怎么定（直接决定包装上的文案与必要信息版面）", "zh",
     "这罐面霜具体是什么？品牌名/产品名怎么定（直接决定包装上的文案与必要信息版面）"),
    ("这款蓝牙耳机具体是什么？品牌名/产品名怎么定", "zh",
     "这款蓝牙耳机具体是什么？品牌名/产品名怎么定（直接决定包装上的文案与必要信息版面）"),
    ("What exactly is this jar of face cream? How should the brand name / product name be set", "en",
     "What exactly is this jar of face cream? How should the brand name / product name be set "
     "(it decides the copy and the required-info layout on the packaging)"),
    ("", "zh", FALLBACK_Q1),  # no noun written: generic fallback, not the dropper-bottle noun
    ("", "en", FALLBACK_Q1_EN),
    ("What exactly is this jar of face cream? How should the brand name / product name be set", "zh", FALLBACK_Q1),  # other language
    ("这罐面霜具体是什么？品牌名/产品名怎么定", "en", FALLBACK_Q1_EN),
])
def test_question_1_keeps_the_product_noun_from_the_photo(prompt, lang, expected):
    raw = {"questions": [{"id": "pk_product", "prompt": prompt or "x", "options": _opts(["a", "b", "c"])}]}
    spec = pk.card_spec(raw["questions"], lang)
    assert spec["questions"][0]["prompt"] == expected


def test_live_options_need_two_else_the_question_is_free_text():
    spec = bot_asks.validate_spec(pk.card_spec([{"id": "pk_color", "prompt": LOVART_Q2, "options": [{"id": "a", "label": "only"}]}], "zh"))
    q = spec["questions"][1]
    assert q["options"] == [] and q["allow_other"] is True and q["placeholder"] == "其它方向..."
    assert spec["questions"][0]["options"] == []  # question 1 was not sent: free text with its placeholder


def test_legacy_single_question_call_becomes_the_full_card():
    raw = {"prompt": LOVART_Q2, "options": _opts(LOVART_Q2_OPTS), "defaults": ["A"]}
    spec = _with_lang("zh", "", lambda: bot_asks.validate_spec(raw))
    _assert_card(spec, "zh", q1=FALLBACK_Q1)
    assert [o["label"] for o in spec["questions"][1]["options"]] == LOVART_Q2_OPTS


def test_unknown_ui_language_defaults_to_zh():
    spec = _with_lang(None, "", lambda: bot_asks.validate_spec({"questions": [{"id": "pk_scope", "prompt": "x", "allow_other": True}]}))
    _assert_card(spec, "zh", q1=FALLBACK_Q1)


def test_other_skill_cards_are_untouched():
    raw = {"questions": [{"id": "look", "prompt": "模特长相方向选哪一档？", "options": [{"id": "A", "label": "x"}, {"id": "B", "label": "y"}],
                          "defaults": ["A"]}], "page_count": 3}
    assert pk.normalize_card(dict(raw)) == raw
    spec = bot_asks.validate_spec(dict(raw))
    assert spec["questions"][0]["prompt"] == "模特长相方向选哪一档？"
    assert spec["questions"][0]["defaults"] == ["A"]
    from ComfyArt.api import portrait_studio as ps
    portrait = _with_lang("zh", "", lambda: bot_asks.validate_spec(ps.card_spec("zh")))
    assert [q["id"] for q in portrait["questions"]] == ["ps_shots", "ps_outfit", "ps_scene"]


def _visible(payload: dict) -> list[str]:
    out: list[str] = [str(payload.get("prompt") or "")]
    for q in payload.get("questions") or []:
        for key in ("prompt", "placeholder", "title"):
            if q.get(key):
                out.append(str(q[key]))
        for opt in q.get("options") or []:
            for key in ("label", "description"):
                if opt.get(key):
                    out.append(str(opt[key]))
    return out


_DEBUG = ("pk_product", "pk_color", "pk_scope", "e304e2fa", "review-assets", "Lovart", "lovart",
          "product-to-packaging", "dry-run", "skill", "debug", "id ")


@pytest.mark.parametrize("lang", ["zh", "en"])
def test_card_is_one_language_and_has_no_debug_copy(lang):
    other = "en" if lang == "zh" else "zh"
    card = _with_lang(lang, "", lambda: bot_asks.validate_spec(json.loads(json.dumps(CALL[lang]))))
    visible = "\n".join(_visible(card))
    p1, p2, p3, scope = FIXED[other]
    for text in (p1, p2, p3, *scope, *PLACEHOLDERS[other]):
        assert text not in visible
    assert bool(re.search(r"[\u4e00-\u9fff]", visible)) is (lang == "zh")
    for needle in _DEBUG:
        assert needle not in visible, needle


def test_no_reference_brand_name_in_shared_ask_and_bot_files():
    for path in ("api/ask_store.py", "api/bot_asks.py", "src/bot.ts"):
        assert "lovart" not in (ROOT / path).read_text(encoding="utf-8").lower(), path


# --- skill text ----------------------------------------------------------------------------------

def test_skill_text_is_zero_hardcode_anchor_then_extend():
    """#1106: instructions are concise principles, not a 4.4KB verbatim card script."""
    instr = _instructions()
    assert "ask_user" in instr
    assert "allow_other: true" in instr
    assert "zero-preselection" in instr
    assert "Do not re-ask" in instr
    assert "quote_plan" in instr
    assert "3:4 anchor hero" in instr or "anchor hero image" in instr
    assert 'ref_modes: ["content"]' in instr
    assert "shape id" in instr
    assert "skill ratio table" in instr
    assert 'skill: "product-to-packaging"' in instr
    assert "plain text" in instr
    assert "Do not send another ask_user card" in instr
    # Old hardcoded stems, typo, hash, page_count, and fixed pixels are gone.
    for needle in (
        "e304e2fa", "page_count 3", "结构的构图纸",
        FALLBACK_Q1, LOVART_Q1, LOVART_Q2, LOVART_Q3,
        *LOVART_Q3_OPTS, LOVART_Q1_OPTS[0], LOVART_Q2_OPTS[0],
        *PLACEHOLDERS["zh"],
        "id \"pk_product\"", "id \"pk_color\"", "id \"pk_scope\"",
        "1536", "2048",
        "GPT Image", "Sunburst",
    ):
        assert needle not in instr, needle


def test_default_output_is_4_images_anchor_then_extensions():
    assert pk.DEFAULT_IMAGES == 4
    assert pk.RATIOS == ("3:4", "4:3", "4:3", "4:3")
    assert [pk.ratio_for(i) for i in range(4)] == list(pk.RATIOS)
    assert paid_guard.DEFAULT_CAP >= pk.DEFAULT_IMAGES  # the 4 calls fit the default turn cap


# --- one call per image: anchor 3:4 then 4:3, Sunburst, 2k ----------------------------------------

SENT: list = []
APPROVALS: list = []


@pytest.fixture
def relay(monkeypatch):
    SENT.clear()
    APPROVALS.clear()

    async def submit(action, args, project, timeout, chat=""):
        if action == "wait_generation":
            return {"status": "done", "results": [
                {"id": args["ids"][0], "status": "done", "placed": True, "shapes": ["shape:anchor"]},
            ]}
        SENT.append((action, dict(args)))
        return {"ids": [f"shape:g{len(SENT)}"], "model": args.get("edit_model") or args.get("model")}

    async def approval(label):
        APPROVALS.append(label)
        return None

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approval)


def _run_turn(lang, calls):
    async def go():
        generate = canvas.TOOLS["generate_image"]["handler"]
        first, *rest = calls
        result = await generate(dict(first))
        if rest and pk.applies(first):
            await canvas.TOOLS["wait_generation"]["handler"]({"ids": result["ids"]})
        return [result, *[await generate(dict(args)) for args in rest]]
    return _with_lang(lang, "", lambda: asyncio.run(go()))


def _call(prompt, refs=None, **extra):
    a = {"prompt": prompt, "skill": "product-to-packaging", "count": 1, **extra}
    if refs is not None:
        a["refs"] = refs
    return a


def _accept_call(args, holder):
    prepared = pk.lock_request(args)
    pk.record_submitted({"ids": [holder]}, prepared, pk.relay_lock())
    return prepared


def test_repeated_reference_roles_follow_each_occurrence():
    from ComfyArt.api.reference_roles import remember_references, restore_references

    lock = {"refs": None}
    first = {"refs": ["a", "b", "a"], "ref_modes": ["content", "depth", "style"]}
    restore_references(first, lock, append=True)
    assert first["refs"] == ["a", "b", "a"]
    remember_references(lock, first)

    extension = {"refs": ["b", "a", "a", "a"], "ref_modes": ["style", "composition", "content", "style"]}
    restore_references(extension, lock, append=True)
    assert extension == {"refs": ["a", "b", "a", "a"], "ref_modes": ["composition", "style", "content", "style"]}

    shot = {"refs": ["a", "extra"], "ref_modes": ["composition", "style"]}
    restore_references(shot, lock, append=False)
    assert shot == {"refs": ["a", "b", "a"], "ref_modes": ["composition", "content", "style"]}


def test_with_product_photo_4_calls_anchor_3x4_then_4x3_sunburst_edit_2k(relay):
    original_refs = ["shape:product", "shape:style"]
    extension_refs = [*original_refs, "shape:anchor"]
    calls = [_call("anchor: box + bottle key visual", original_refs, ref_modes=["content", "style"]),
             _call("outer box multi-angle board", extension_refs),
             _call("bottle label close-ups", ["shape:anchor"], ref_modes=["composition"]),
             _call("unboxing with inner tray", extension_refs, ref_modes=["content", "composition", "content"])]
    _run_turn("zh", calls)
    assert [a for a, _ in SENT] == ["generate_image"] * 4
    reqs = [r for _, r in SENT]
    assert [r["ratio"] for r in reqs] == ["3:4", "4:3", "4:3", "4:3"]
    for r in reqs:
        assert r["edit_model"] == SUNBURST_EDIT and r.get("model") != SUNBURST_T2I
        assert r["edit_resolution"] == "2k"
        assert r["count"] == 1
        assert "width" not in r and "height" not in r and "size_lock" not in r
        assert r["refs"][0] == "shape:product"  # the turn's product photo stays first
    assert reqs[0]["refs"] == original_refs
    assert all(r["refs"] == extension_refs for r in reqs[1:])
    assert [r.get("ref_modes") for r in reqs] == [
        ["content", "style"],
        ["content", "style", "content"],
        ["content", "style", "composition"],
        ["content", "composition", "content"],
    ]
    assert [r["prompt"] for r in reqs] == [c["prompt"] for c in calls]  # prompts are the model's


def test_without_product_photo_anchor_is_text_to_image(relay):
    _run_turn("en", [_call("anchor"), _call("box board", ["shape:anchor"])])
    first, second = SENT[0][1], SENT[1][1]
    assert first["model"] == SUNBURST_T2I and "edit_model" not in first and "refs" not in first
    assert (first["ratio"], first["edit_resolution"]) == ("3:4", "2k")
    assert second["edit_model"] == SUNBURST_EDIT and second["refs"] == ["shape:anchor"]
    assert (second["ratio"], second["edit_resolution"]) == ("4:3", "2k")


def test_model_size_args_are_replaced(relay):
    _run_turn("zh", [_call("anchor", ["shape:p"], width=1024, height=1024, ratio="1:1", resolution="4k", edit_resolution="1k"),
                     _call("ext", ["shape:p", "shape:anchor"], ratio="3:4", width=1536, height=2048)])
    a, b = SENT[0][1], SENT[1][1]
    assert (a["ratio"], a["edit_resolution"]) == ("3:4", "2k") and "resolution" not in a and "width" not in a
    assert (b["ratio"], b["edit_resolution"]) == ("4:3", "2k") and "width" not in b


def test_a_new_turn_starts_a_new_set(relay):
    _run_turn("zh", [_call("anchor", ["shape:p1"]), _call("ext", ["shape:p1", "shape:anchor"])])
    _run_turn("zh", [_call("anchor 2", ["shape:p2"])])
    assert [r["ratio"] for _, r in SENT] == ["3:4", "4:3", "3:4"]
    assert SENT[2][1]["refs"] == ["shape:p2"]


@pytest.mark.parametrize("cancel_in_browser", [False, True])
def test_cancelled_anchor_keeps_next_quote_and_accepted_retry_in_anchor_slot(monkeypatch, cancel_in_browser):
    cancelled = {"status": "declined", "cancelled": True, "submitted": False}
    submitted = []
    deny = True

    async def approve(_label):
        return cancelled if deny and not cancel_in_browser else None

    async def submit(action, args, project, timeout, chat=""):
        if action == "wait_generation":
            return {"results": [{"id": "shape:accepted", "status": "done", "placed": True,
                                 "shapes": ["shape:placed-anchor"]}]}
        submitted.append(args)
        return cancelled if deny else {"ids": ["shape:accepted"]}

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve)
    monkeypatch.setattr(canvas, "submit_command", submit)

    async def go():
        nonlocal deny
        chat = paid_guard.resolve_guard_chat_id()
        generate = canvas.TOOLS["generate_image"]["handler"]
        assert (await generate(_call("cancelled anchor", ["shape:unconfirmed-product"])))["cancelled"]
        assert pk.anchor_for(chat) == "" and len(submitted) == int(cancel_in_browser)
        retry = _call("approved anchor", ["shape:product"])
        quote = canvas.quote_route("generate_image", retry, position=0)[1]
        assert quote["ratio"] == "3:4" and quote["image_role"] == pk.ANCHOR_ROLE
        deny = False
        # A separately approved attempt can proceed under the shared guard's next plan item.
        paid_guard.TURNS[chat].plan_item = "revised anchor"
        assert (await generate(retry))["ids"] == ["shape:accepted"]
        assert submitted[-1]["ratio"] == "3:4" and submitted[-1]["refs"] == ["shape:product"]
        assert pk.anchor_for(chat) == ""
        await canvas.TOOLS["wait_generation"]["handler"]({"ids": ["shape:accepted"]})
        assert pk.anchor_for(chat) == "shape:placed-anchor"
        extension = canvas.quote_route("generate_image", _call("outer box", ["shape:product", "shape:placed-anchor"]), position=0)[1]
        assert extension["ratio"] == "4:3" and extension["image_role"] == pk.EXTENSION_ROLE

    _with_lang("zh", "", lambda: asyncio.run(go()))


def test_a_fallback_retry_keeps_the_image_place():
    def go():
        a = _accept_call(_call("anchor", ["shape:p"]), "shape:first")
        b = _accept_call(_call("anchor", ["shape:p"], fallback_for="x/y"), "shape:fallback")
        c = pk.lock_request(_call("ext", ["shape:p"]))
        return a, b, c
    a, b, c = _with_lang("zh", "", go)
    assert (a["ratio"], b["ratio"], c["ratio"]) == ("3:4", "3:4", "4:3")
    assert a["count"] == b["count"] == c["count"] == 1


def test_count_is_one_per_call():
    out = _with_lang("zh", "", lambda: pk.lock_request(_call("anchor", ["shape:p"], count=3)))
    assert out["count"] == 1 and out["ratio"] == "3:4"


@pytest.mark.parametrize("skill", [None, "studio-model", "portrait-studio", "ai-model"])
def test_other_skills_are_not_locked(relay, skill):
    args = {"prompt": "x", "count": 1, "refs": ["shape:a"], "ratio": "1:1"}
    if skill:
        args["skill"] = skill
    before = dict(pk._LOCKS)
    _run_turn("zh", [args, args])
    assert pk._LOCKS == before
    if skill in (None, "studio-model"):
        assert all(r.get("ratio") == "1:1" for _, r in SENT), SENT


def test_packaging_skill_is_locked_by_its_own_template_contract(relay):
    """#1047: packaging-design-director default path is agent-planned.

    A call that already names a ratio keeps that ratio's canvas from the shared
    table. It still is not product-to-packaging's lock (_LOCKS unchanged).
    """
    args = {"prompt": "x", "count": 1, "refs": ["shape:a"], "ratio": "1:1",
            "skill": "packaging-design-director"}
    before = dict(pk._LOCKS)
    _run_turn("zh", [args])
    assert pk._LOCKS == before
    assert SENT and all(r.get("ratio") == "1:1" and r.get("width") == 2048
                        and r.get("height") == 2048 and not r.get("preset")
                        for _, r in SENT), SENT


# --- goal self-check: counts the 4 images like any delivery (#926 rules) -------------------------

def _blocks(*results):
    out = []
    for n, (tool, data, status) in enumerate(results):
        out.append({"type": "tool_use", "id": f"t{n}", "name": f"mcp__comfyart__{tool}", "input": {"skill": "product-to-packaging"}})
        res = {"type": "tool_result", "id": f"t{n}", "name": f"mcp__comfyart__{tool}", "text": json.dumps(data, ensure_ascii=False)}
        if status:
            res["status"] = status
        out.append(res)
    return out


def _delivery(n):
    steps = [("generate_image", {"ids": [f"j{i}"]}, None) for i in range(n)]
    steps += [("wait_generation", {"results": [{"id": f"j{i}", "status": "done", "shapes": [{"id": f"shape:{i}"}]}
                                               for i in range(n)]}, None)]
    return _blocks(*steps)


@pytest.mark.parametrize("goal,expected", [("帮我做 4 张包装图", 4), ("Make 4 packaging images from this product photo", 4)])
def test_self_check_counts_the_set(goal, expected):
    from ComfyArt.bot import self_check
    sc = self_check.check(goal, _delivery(4))
    assert sc.applies and sc.goal.count == expected and sc.generated == 4 and sc.passed
    short = self_check.check(goal, _delivery(3))
    assert short.applies and short.generated == 3 and not short.passed


def test_self_check_on_the_reference_request_passes_the_4_image_set():
    from ComfyArt.bot import self_check
    for goal in ("用这张产品图做一套包装。", "Make a packaging set from this product photo."):
        sc = self_check.check(goal, _delivery(4))
        assert sc.applies and (sc.goal.kind, sc.goal.count) == ("image", 1)  # no number in the request: at least 1
        assert sc.generated == 4 and sc.passed
        assert not self_check.check(goal, _delivery(0)).passed


@pytest.mark.parametrize("lang,goal,warn", [("zh", "帮我做 4 张包装图", "目标核对未通过"), ("en", "Make 4 packaging images", "Goal check failed")])
def test_self_check_still_reports_a_failed_set(lang, goal, warn):
    from ComfyArt.bot import self_check
    blocks = _blocks(("generate_image", {"ids": ["j1"], "submitted": True}, None),
                     ("wait_generation", {"results": [{"id": "j1", "status": "error", "error": "content filter"}]}, "error"))
    blocks.append({"type": "text", "text": "完成。" if lang == "zh" else "Done."})
    out, info = self_check.apply_to_blocks(goal, blocks, lang)
    assert info["self_check"] == "fail" and info["generated"] == 0 and info["expected"] == 4, info
    notes = [b for b in out if b.get("type") == "notice"]
    assert len(notes) == 1 and notes[0]["text"].startswith(warn)


# --- untouched -----------------------------------------------------------------------------------

# #935: a shallow (depth-1) clone has no e8c4a855 object. These locks used to run
# read e8c4a855:<path> from history and compared bytes; they are now literal sha256 values
# computed once from those same pinned bytes. A one-byte edit still fails.
PINNED_SHA256 = {
    "api/auto_models.json": "30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944",
    "api/skill_size.py": "1d4efa799c7c85ae3d219d15476eec5aff04a17cbb9f7c1e4f04308482c9884e",
    "api/curated_models.json": "53c77b0a449f86b8b2aa9b48044678dddaf5aa3cdad40486f0c981386b8d2dce",
    "api/wavespeed_models.json": "3f70cc34de378fd675a2afffb7b7c15b533c67db424e1ae25b6ba3356dd082d1",
    "bot/skill_output.py": "3ce45cf8bbf3e14eeea7602bc74157cac61af6d189386bac8ff4f891203e4b24",  # #1106 packaging plan
    "api/portrait_studio.py": "96a31db315e189f7c0e2b6ec82d4ff2f48c12efc92dbba1901eccb1d21dcb801",  # #1106 shared reference roles
    "bot/self_check.py": "f4525ff3a08d1ab3375087d205723625a1bb1367a837cb352d3f674743513431",  # #1452 standalone exports and coordinated exclusions
}


@pytest.mark.parametrize("path", ["api/auto_models.json", "api/skill_size.py", "api/curated_models.json",
                                  "api/wavespeed_models.json"])
def test_pins_sizes_and_model_tables_match_pinned_sha256(path):
    assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == PINNED_SHA256[path], path


@pytest.mark.parametrize("path", ["api/portrait_studio.py", "bot/self_check.py", "bot/skill_output.py"])
def test_portrait_studio_and_self_check_match_pinned_sha256(path):
    assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == PINNED_SHA256[path], path


# Locales are compared as JSON so a sibling skill can add its own keys. product-to-packaging
# still adds none. Allowed extras only:
# - youtube-channel-banner: bot.composeBannerText
# - portrait-studio redo/follow-up (#927): bot.portraitStudioPlan / Done / Redo
# - #943: runStop.stillGenerating
# - #936: models.minimaxH3Image (picker copy; the row itself is model_display.json)
# - confirmed multi-angle progress card: bot.angle*
# - #1144: settings.usageUnknownCost for uncertain billing in Usage
BANNER_LOCALE = {"zh": "排版横幅文字", "en": "Set banner text"}
PROJECT_REFERENCE_LOCALE = {
    "zh": {"referencePanel.addPurpose": "添加用途", "referencePanel.options": "选项",
           "referencePanel.placeOnCanvas": "放到画布", "referencePanel.purpose": "参考用途",
           "referencePanel.purposePlaceholder": "这张图用来参考什么？", "referencePanel.removeFromChat": "从草稿移除",
           "referencePanel.draftPosition": "草稿附件第 {0} 项"},
    "en": {"referencePanel.addPurpose": "Add a note", "referencePanel.options": "Options",
           "referencePanel.placeOnCanvas": "Place on canvas", "referencePanel.purpose": "Reference purpose",
           "referencePanel.purposePlaceholder": "What should this image guide?", "referencePanel.removeFromChat": "Remove from draft",
           "referencePanel.draftPosition": "Draft attachment {0}"},
}
PORTRAIT_LOCALE = {
    "zh": {
        "bot.portraitStudioPlan": "形象照方案",
        "bot.portraitStudioDone": "形象照小结",
        "bot.portraitStudioRedo": "重做一张",
    },
    "en": {
        "bot.portraitStudioPlan": "Portrait plan",
        "bot.portraitStudioDone": "Portrait summary",
        "bot.portraitStudioRedo": "Redo one image",
    },
}
RUN_STOP_LOCALE = {
    "zh": "图片还在生成，生成好后会自动出现在画布上，不会重复扣费。",
    "en": "The image is still generating. It will appear on the canvas when it's ready, with no extra charge.",
}
RATIO_REFUSAL_LOCALE_994 = {
    "zh": "该模型不支持你指定的比例；未提交、未扣费。请明确选择它支持的比例或另一个模型，不会自动改回默认值。",
    "en": "Requested ratio is not supported by this model. Nothing submitted; no charge. Choose a supported ratio or a different model explicitly; the default was not substituted.",
}
H3_IMAGE_LOCALE = {
    "zh": "6 步出图，2K 下细节丰富，可带多张参考图",
    "en": "6-step generation with dense detail at 2K, takes several reference images",
}
QUOTE_LINE_LOCALE = {
    "zh": {
        "quote.lineartPreview": "线稿预览",
        "quote.lineartPreviewSize": "线稿预览 · {0}×{1} · {2}",
    },
    "en": {
        "quote.lineartPreview": "Line-art preview",
        "quote.lineartPreviewSize": "Line-art preview · {0}×{1} · {2}",
    },
}
# #1019: brand dialog with no tile selected. Not the first template's name.
DEFAULT_WORKFLOW_LOCALE = {"zh": "默认流程", "en": "Default workflow"}
USAGE_UNKNOWN_LOCALE = {"zh": "扣费情况未知", "en": "Billing unknown"}
EDITABLE_TEXT_REQUIRED_LOCALE = {
    "zh": "此图层没有可编辑文字。可通过 get_canvas 找到可编辑文字图层（ca-text）。",
    "en": "This shape has no editable text. Use get_canvas to find an editable text layer (ca-text).",
}
ANGLE_PROGRESS_LOCALE = {
    "zh": {
        "bot.angleSummary": "预览 {0} + 成品 {1}/{2}",
        "bot.angleGenerating": "生成中 · 预览 {0} + 成品 {1}/{2}",
        "bot.angleInterrupted": "已中断 · 预览 {0} + 成品 {1}/{2}",
        "bot.anglePreview": "预览",
        "bot.angleFinal": "成品 {0}",
        "bot.angleSlotDelivered": "已交付",
        "bot.angleSlotGenerating": "生成中",
        "bot.angleSlotPending": "待查询",
        "bot.angleSlotFailed": "生成失败",
        "bot.angleSlotWaiting": "未开始",
        "bot.angleRetry": "重试",
        "bot.angleRetryFinal": "只重试成品 {0}",
        "bot.angleRetryPreview": "只重试预览",
    },
    "en": {
        "bot.angleSummary": "Preview {0} + Finals {1}/{2}",
        "bot.angleGenerating": "Generating · Preview {0} + Finals {1}/{2}",
        "bot.angleInterrupted": "Interrupted · Preview {0} + Finals {1}/{2}",
        "bot.anglePreview": "Preview",
        "bot.angleFinal": "Final {0}",
        "bot.angleSlotDelivered": "Delivered",
        "bot.angleSlotGenerating": "Generating",
        "bot.angleSlotPending": "Awaiting results",
        "bot.angleSlotFailed": "Failed",
        "bot.angleSlotWaiting": "Not started",
        "bot.angleRetry": "Retry",
        "bot.angleRetryFinal": "Retry final {0} only",
        "bot.angleRetryPreview": "Retry the preview only",
    },
}
REVIEW_LOCALE = {
    "zh": {
        "chatMessage.optionReasons": "选案理由（可选）",
        "chatMessage.reviewArtboards": "查看候选画板",
        "chatMessage.inspectArtboard": "放大查看 {0}",
        "chatMessage.fitArtboard": "适应窗口",
        "chatMessage.selectedOptionReason": "选中 {0} — {1}",
        "chatMessage.unselectedOptionReason": "未选 {0} — {1}",
    },
    "en": {
        "chatMessage.optionReasons": "Option reasons (optional)",
        "chatMessage.reviewArtboards": "Review artboards",
        "chatMessage.inspectArtboard": "Inspect {0}",
        "chatMessage.fitArtboard": "Fit",
        "chatMessage.selectedOptionReason": "Selected {0} — {1}",
        "chatMessage.unselectedOptionReason": "Passed over {0} — {1}",
    },
}
MIXED_GUIDES_LOCALE = {
    "zh": "使用结构控制时，所有参考图都需选择结构模式，并移除底图。如需保留普通参考图或底图，可将结构模式改为「构图」。",
    "en": "Structure guides require a structure mode for every reference and no base image. To keep ordinary images, switch the guides to Composition."
}
LOCALE_EXTRAS = {
    lang: {"genPanel.mixedGuides": MIXED_GUIDES_LOCALE[lang],
           "bot.composeBannerText": BANNER_LOCALE[lang], **PORTRAIT_LOCALE[lang],
           "runStop.stillGenerating": RUN_STOP_LOCALE[lang],
           "wsErr.userRatioUnsupported": RATIO_REFUSAL_LOCALE_994[lang],
           "models.minimaxH3Image": H3_IMAGE_LOCALE[lang],
           "skillRun.defaultWorkflow": DEFAULT_WORKFLOW_LOCALE[lang],
           "settings.usageUnknownCost": USAGE_UNKNOWN_LOCALE[lang],
           "err.editableTextRequired": EDITABLE_TEXT_REQUIRED_LOCALE[lang],
           **QUOTE_LINE_LOCALE[lang], **ANGLE_PROGRESS_LOCALE[lang], **PROJECT_REFERENCE_LOCALE[lang],
           **REVIEW_LOCALE[lang]}
    for lang in ("zh", "en")
}
# Canonical locale JSON minus the extras above, including the two standalone import labels pinned in #463.
LOCALE_BASE_SHA256 = {
    "src/locales/zh.json": "cc9c1548966a429b50c6ab478eb45ae17c4294aa4308043a9727604caa11300e",
    "src/locales/en.json": "6a9909ca4072681c53b4d7f4aa03c99a25251eba8e14e2bac69022a799e62e0e",
}


def _canonical_json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize("path,lang", [("src/locales/zh.json", "zh"), ("src/locales/en.json", "en")])
def test_locales_match_pinned_sha256_except_allowed_extras(path, lang):
    ours = json.loads((ROOT / path).read_text(encoding="utf-8"))
    extras = LOCALE_EXTRAS[lang]
    assert {k: ours.get(k) for k in extras} == extras, path
    base = {k: v for k, v in ours.items() if k not in extras}
    assert hashlib.sha256(_canonical_json(base)).hexdigest() == LOCALE_BASE_SHA256[path], path


# --- question 3: live wording per letter, locked skeleton (Product, final) ----------------------

BOX_Q3 = ["核心三件：外盒 ＋ 内衬 ＋ 封口贴", "延伸件：快递箱 ＋ 手提袋 ＋ 感谢卡",
          "变体家族：同系列多口味 / 礼盒装", "技术件：标注尺寸的结构图 ＋ 平面刀版稿"]


def _q3(options, lang="zh"):
    spec = pk.card_spec([{"id": "pk_scope", "prompt": LOVART_Q3, "options": options}], lang)
    return _with_lang(lang, "", lambda: bot_asks.validate_spec(spec))["questions"][2]


def test_q3_model_wording_is_used():
    q = _q3(_opts(BOX_Q3))
    assert [o["label"] for o in q["options"]] == BOX_Q3
    assert q["prompt"] == LOVART_Q3 and q["placeholder"] == "其它，请直接输入..."
    assert (q["min_selections"], q["max_selections"]) == (1, 4) and q["allow_other"] is True
    assert not any("瓶标" in o["label"] or "多香型" in o["label"] for o in q["options"])
    en = _q3(_opts(["Core three: pouch + label + mailer", "Extensions: carton + bag + card",
                    "Variant family: flavors", "Technical: dieline + drawing"]), "en")
    assert [o["label"] for o in en["options"]][0] == "Core three: pouch + label + mailer"


@pytest.mark.parametrize("bad", [None, "", "   ", "Core three: box", "（推荐）"])
def test_q3_falls_back_per_missing_option(bad):
    opts = _opts(BOX_Q3)
    if bad is None:
        opts = [o for o in opts if o["id"] != "B"]  # B missing
    else:
        opts[1]["label"] = bad  # B empty / wrong language / only a 推荐 marker
    q = _q3(opts)
    assert [o["label"] for o in q["options"]] == [BOX_Q3[0], LOVART_Q3_OPTS[1], BOX_Q3[2], BOX_Q3[3]]
    en = _q3(_opts(BOX_Q3), "en")  # all zh wording on an en card -> every option falls back
    assert [o["label"] for o in en["options"]] == EN_Q3_OPTS


def test_q3_skeleton_cannot_be_reordered_or_expanded():
    reordered = [{"id": i, "label": BOX_Q3["ABCD".index(i)]} for i in "DCBA"]
    q = _q3(reordered + [{"id": "E", "label": "其它：多一个"}, {"id": "F", "label": "再来一个"}])
    assert [o["id"] for o in q["options"]] == ["A", "B", "C", "D"]
    assert [o["label"] for o in q["options"]] == BOX_Q3  # each wording stays on its own letter
    six = _q3([{"id": str(n), "label": f"第{n}项：内容"} for n in range(6)])
    assert [o["id"] for o in six["options"]] == ["A", "B", "C", "D"]
    assert [o["label"] for o in six["options"]] == [f"第{n}项：内容" for n in range(4)]
    assert _q3([])["options"] == [{"id": i, "label": lb} for i, lb in zip("ABCD", LOVART_Q3_OPTS)]
    for o in _q3([{"id": "A", "label": "核心三件：外盒", "recommended": True}])["options"]:
        assert set(o) == {"id", "label"}


# --- images 2-4 follow the Q3 answer (Product point 4) -------------------------------------------

def _spec_with_q3(labels=LOVART_Q3_OPTS):
    return bot_asks.validate_spec(pk.card_spec([{"id": "pk_scope", "prompt": LOVART_Q3, "options": _opts(labels)}], "zh"))


def _answered_turn(answers, labels=LOVART_Q3_OPTS, calls=4):
    """ask_user answered in this turn, then `calls` generate_image calls through the per-image hook."""
    def go():
        plan = pk.record_card_answer(_spec_with_q3(labels), answers)
        reqs = [_accept_call(_call(f"image {n + 1}", ["shape:p"]), f"shape:{n}") for n in range(calls)]
        return plan, reqs
    return _with_lang("zh", "", go)


def _shows(req):
    lines = [ln for ln in req["prompt"].split("\n") if ln.startswith(pk.SHOWS_HEAD)]
    assert len(lines) <= 1
    return lines[0][len(pk.SHOWS_HEAD):].strip().rstrip(".") if lines else None


def _sel(*letters, other=""):
    a = {"selected": list(letters)}
    if other:
        a["other_text"] = other
    return {"pk_product": {"selected": ["A"]}, "pk_color": {"selected": ["A"]}, "pk_scope": a}


@pytest.mark.parametrize("answers,expected", [
    (_sel("A"), ["外盒", "瓶标", "内托"]),
    (_sel("B"), ["运输箱", "手提袋", "封条/感谢卡"]),
    (_sel("B", "A"), ["外盒; 内托", "运输箱; 手提袋; 封条/感谢卡", "瓶标"]),  # A-D order, round-robin
    ({}, ["外盒", "瓶标", "内托"]),  # whole card skipped -> A
    (_sel(), ["外盒", "瓶标", "内托"]),  # Q3 not answered -> A
    (None, ["外盒", "瓶标", "内托"]),
    (_sel(other="金属礼盒"), ["金属礼盒", "金属礼盒", "金属礼盒"]),  # free text alone is the scope
    (_sel("A", other="金属礼盒"), ["外盒; 内托", "金属礼盒", "瓶标"]),  # free text counts after D
])
def test_extension_images_follow_the_q3_answer(answers, expected):
    plan, reqs = _answered_turn(answers)
    assert [r["ratio"] for r in reqs] == ["3:4", "4:3", "4:3", "4:3"]
    assert _shows(reqs[0]) is None  # three scopes or fewer: the anchor is the model's own prompt
    assert plan[0] == pk.ANCHOR_PLAN
    assert [_shows(r) for r in reqs[1:]] == expected
    assert plan[1:] == expected and len(plan) == 4
    for n, r in enumerate(reqs):
        assert r["prompt"].startswith(f"image {n + 1}")


def test_extension_images_use_the_wording_shown_on_the_card():
    _, reqs = _answered_turn(_sel("A"), labels=BOX_Q3)
    assert [_shows(r) for r in reqs[1:]] == ["外盒", "内衬", "封口贴"]


def test_shows_line_is_replaced_not_stacked_and_kept_on_retry():
    def go():
        pk.record_card_answer(_spec_with_q3(), _sel("B"))
        a = _accept_call(_call("anchor", ["shape:p"]), "shape:first")
        b = _accept_call(_call("x\nThis image shows: something else.", ["shape:p"]), "shape:ext")
        c = pk.lock_request({**_call("x", ["shape:p"]), "fallback_for": "m"})
        return a, b, c
    a, b, c = _with_lang("zh", "", go)
    assert _shows(b) == _shows(c) == "运输箱" and b["prompt"].count(pk.SHOWS_HEAD) == 1


def test_no_card_answer_this_turn_leaves_prompts_alone():
    reqs = _with_lang("zh", "", lambda: [pk.lock_request(_call(f"p{n}", ["shape:p"])) for n in range(4)])
    assert [r["prompt"] for r in reqs] == ["p0", "p1", "p2", "p3"]


def test_batched_packaging_extensions_keep_each_accepted_slot(monkeypatch):
    requests = []

    async def submit(action, args, project, timeout, chat=""):
        if action == "wait_generation":
            return {"results": [{"id": "shape:g1", "status": "done", "placed": True,
                                 "shapes": ["shape:placed-anchor"]}]}
        requests.append(dict(args))
        holder = f"shape:g{len(requests)}"
        await asyncio.sleep(0)
        return {"ids": [holder]}

    async def approve(_label):
        return None

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve)
    monkeypatch.setattr(canvas, "submit_command", submit)

    async def go():
        pk.record_card_answer(_spec_with_q3(), _sel("A"))
        generate = canvas.TOOLS["generate_image"]["handler"]
        await generate(_call("anchor", ["shape:product"]))
        await canvas.TOOLS["wait_generation"]["handler"]({"ids": ["shape:g1"]})
        results = await asyncio.gather(*(
            generate(_call(prompt, ["shape:product", "shape:placed-anchor"]))
            for prompt in ("outer box", "label", "tray")
        ))
        assert [r["ids"] for r in results] == [["shape:g2"], ["shape:g3"], ["shape:g4"]]

    _with_lang("zh", "", lambda: asyncio.run(go()))
    assert [r["ratio"] for r in requests] == ["3:4", "4:3", "4:3", "4:3"]
    assert [_shows(r) for r in requests[1:]] == ["外盒", "瓶标", "内托"]


def test_unknown_packaging_handoff_holds_queued_generation(monkeypatch):
    requests = []

    async def submit(action, args, project, timeout, chat=""):
        requests.append(dict(args))
        await asyncio.sleep(0)
        raise canvas.BrowserReplyUncertain("browser acceptance unknown")

    async def approve(_label):
        return None

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve)
    monkeypatch.setattr(canvas, "submit_command", submit)

    async def go():
        generate = canvas.TOOLS["generate_image"]["handler"]
        unknown, held = await asyncio.gather(
            generate(_call("anchor", ["shape:product"])),
            generate(_call("another image", ["shape:product"])),
        )
        assert unknown["status"] == "unknown" and held["status"] == "failed"
        assert unknown["possibly_billed"] and held["submitted"] is False and held["charged"] is False
        assert "possibly_billed" not in held
        assert held["fallback_blocked"] and pk.anchor_for(paid_guard.resolve_guard_chat_id()) == ""

        from ComfyArt.bot.local_llm import LocalLlmProvider
        from ComfyArt.bot.plan_quote import PlanQuoteRefused

        async def forbidden_price(*_args):
            pytest.fail("An unknown packaging handoff must not request another price")

        provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
        monkeypatch.setattr(provider, "_price_one", forbidden_price)
        step = {"tool": "generate_image", "arguments": _call("another anchor", ["shape:product"])}
        with pytest.raises(PlanQuoteRefused, match="no browser receipt") as refused:
            await provider._quote_steps([step], "en", chat_id=paid_guard.resolve_guard_chat_id())
        assert refused.value.result["fallback_blocked"]
        assert refused.value.result["submitted"] is False and refused.value.result["charged"] is False

    _with_lang("zh", "", lambda: asyncio.run(go()))
    assert [r["ratio"] for r in requests] == ["3:4"]


def test_queued_packaging_extension_rechecks_placement_under_the_relay_lock(monkeypatch):
    requests = []

    async def go():
        anchor_dispatched = asyncio.Event()
        accept_anchor = asyncio.Event()

        async def submit(action, args, project, timeout, chat=""):
            if action == "wait_generation":
                return {"results": [{"id": "shape:holder", "status": "done", "placed": True,
                                     "shapes": ["shape:placed-anchor"]}]}
            requests.append(dict(args))
            if len(requests) == 1:
                anchor_dispatched.set()
                await accept_anchor.wait()
                return {"ids": ["shape:holder"]}
            return {"ids": ["shape:extension"]}

        async def approve(_label):
            return None

        monkeypatch.setattr(canvas, "submit_command", submit)
        monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve)
        generate = canvas.TOOLS["generate_image"]["handler"]
        anchor = asyncio.create_task(generate(_call("anchor", ["shape:product"])))
        await anchor_dispatched.wait()
        wrong = _call("extension", ["shape:product", "shape:wrong-anchor"])
        queued = asyncio.create_task(generate(wrong))
        await asyncio.sleep(0)
        assert not queued.done() and len(requests) == 1
        accept_anchor.set()

        assert (await anchor)["ids"] == ["shape:holder"]
        denied = await queued
        assert denied["kind"] == "packagingAnchorRefused"
        assert denied["submitted"] is False and denied["charged"] is False
        assert len(requests) == 1

        await canvas.TOOLS["wait_generation"]["handler"]({"ids": ["shape:holder"]})
        assert (await generate(wrong))["submitted"] is False
        delivered = await generate(_call("extension", ["shape:product", "shape:placed-anchor"]))
        assert delivered["ids"] == ["shape:extension"]
        assert [request["ratio"] for request in requests] == ["3:4", "4:3"]

    _with_lang("zh", "", lambda: asyncio.run(go()))


@pytest.mark.parametrize("after_dispatch", [False, True])
def test_packaging_task_cancellation_holds_only_a_dispatched_role(monkeypatch, after_dispatch):
    requests = []

    async def go():
        interrupted = asyncio.Event()
        approvals = 0

        async def approve(_label):
            nonlocal approvals
            approvals += 1
            if approvals == 1 and not after_dispatch:
                interrupted.set()
                await asyncio.Future()

        async def submit(action, args, project, timeout, chat=""):
            requests.append(dict(args))
            if len(requests) == 1 and after_dispatch:
                interrupted.set()
                await asyncio.Future()
            return {"ids": ["shape:accepted"]}

        monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve)
        monkeypatch.setattr(canvas, "submit_command", submit)
        generate = canvas.TOOLS["generate_image"]["handler"]
        first = asyncio.create_task(generate(_call("first anchor", ["shape:p1"])))
        await interrupted.wait()
        second = asyncio.create_task(generate(_call("second anchor", ["shape:p2"])))
        await asyncio.sleep(0)
        assert not second.done()

        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        result = await second
        if after_dispatch:
            assert len(requests) == 1
            assert result["submitted"] is False and result["charged"] is False
            assert result["fallback_blocked"]
        else:
            assert result["ids"] == ["shape:accepted"]

    _with_lang("zh", "", lambda: asyncio.run(go()))
    assert [r["ratio"] for r in requests] == ["3:4"]
    assert [r["refs"] for r in requests] == [["shape:p1" if after_dispatch else "shape:p2"]]


def test_only_the_first_actual_placement_binds_the_accepted_packaging_holder():
    def go():
        _accept_call(_call("anchor", ["shape:product"]), "shape:holder")

        def receipt(holder, shape, placed):
            return {"results": [{"id": holder, "status": "done", "placed": placed, "shapes": [shape]}]}

        assert pk.record_wait(receipt("shape:wrong-holder", "shape:wrong", True)) == ""
        assert pk.record_wait(receipt("shape:holder", "shape:unplaced", False)) == ""
        assert pk.record_wait(receipt("shape:holder", "shape:actual-anchor", True)) == "shape:actual-anchor"
        assert pk.record_wait(receipt("shape:holder", "shape:other", True)) == "shape:actual-anchor"

    _with_lang("zh", "", go)


@pytest.mark.parametrize(("refunded", "accepted_extension", "ratio"), [
    (True, False, "3:4"),
    (False, False, None),
    (True, True, "4:3"),
])
def test_packaging_void_reopens_only_the_current_unused_anchor(monkeypatch, refunded, accepted_extension, ratio):
    from ComfyArt.api import mcp

    requests = []
    first_holder = "shape:g1"
    placed_anchor = "shape:placed-anchor"
    wait_calls = 0
    extension_sent = asyncio.Event()
    release_extension = asyncio.Event()
    void_seen = asyncio.Event()

    async def submit(action, args, project, timeout, chat=""):
        nonlocal wait_calls
        if action == "wait_generation":
            wait_calls += 1
            if accepted_extension and wait_calls == 1:
                return {"results": [{"id": first_holder, "status": "done", "placed": True,
                                     "generation_succeeded": True, "shapes": [placed_anchor]}]}
            void_seen.set()
            return {"results": [{"id": first_holder, "status": "error", "placed": False,
                                 "generation_succeeded": False, "refunded": refunded,
                                 "charged": not refunded}]}
        requests.append(dict(args))
        if accepted_extension and len(requests) == 2:
            extension_sent.set()
            await release_extension.wait()
        return {"ids": [f"shape:g{len(requests)}"], "submitted": True}

    async def approve(_label):
        return None

    monkeypatch.setattr(canvas, "maybe_ask_run_approval", approve)
    monkeypatch.setattr(canvas, "submit_command", submit)

    async def go():
        async def call(tool, args):
            packet = await mcp._tools_call({"name": tool, "arguments": args})
            assert not packet.get("isError"), packet
            return json.loads(packet["content"][0]["text"])

        await call("generate_image", _call("original anchor", ["shape:product"]))
        args = {"ids": [first_holder]}
        if accepted_extension:
            await call("wait_generation", args)
            confirmed_refs = ["shape:product", placed_anchor]
            extension = asyncio.create_task(call("generate_image", _call("extension", confirmed_refs)))
            await asyncio.wait_for(extension_sent.wait(), timeout=3)
            waiting = asyncio.create_task(call("wait_generation", args))
            await asyncio.wait_for(void_seen.wait(), timeout=3)
            release_extension.set()
            await asyncio.gather(extension, waiting)
        else:
            await call("wait_generation", args)
        turn = paid_guard.TURNS[paid_guard.resolve_guard_chat_id()]
        assert turn.used[turn.plan_item] == 1 + int(accepted_extension) - int(refunded)

        retry = _call("another packaging asset", confirmed_refs) if accepted_extension else _call("replace the failed anchor")
        _, quote = canvas.quote_route("generate_image", retry, position=0)
        if ratio is None:
            assert quote["param_blocked"]["kind"] == "packagingAnchorRefused"
            assert len(requests) == 1
            return
        assert quote["ratio"] == ratio
        if accepted_extension:
            assert quote["image_index"] == 3
        if ratio == "3:4":
            await call("wait_generation", args)  # repeated void cannot affect the retry
            await call("generate_image", retry)
            assert requests[-1]["ratio"] == "3:4" and requests[-1]["refs"] == ["shape:product"]
            await call("wait_generation", args)  # late void for the old holder stays ignored
            _, next_quote = canvas.quote_route("generate_image", retry, position=0)
            assert next_quote["param_blocked"]["kind"] == "packagingAnchorRefused"
            assert turn.used[turn.plan_item] == 1

    _with_lang("zh", "", lambda: asyncio.run(go()))


def test_other_cards_record_nothing():
    def go():
        assert pk.record_card_answer({"questions": [{"id": "ps_shots"}]}, {"ps_shots": {"selected": ["A"]}}) is None
        return pk.lock_request(_call("p", ["shape:p"]))
    assert _with_lang("zh", "", go)["prompt"] == "p"


def test_ask_user_returns_the_image_plan(monkeypatch):
    from ComfyArt.api.mcp_tools import bot_tools

    async def fake_await(chat_id, state, spec):
        return {"status": "answered", "selected": [], "other_text": "", "answers": _sel("B")}
    monkeypatch.setattr(bot_tools, "_await_ask", fake_await)
    monkeypatch.setattr(bot_tools, "bot_turn_state", lambda: ("chat-x", object()))
    out = _with_lang("zh", "", lambda: asyncio.run(bot_tools.ask_user(json.loads(json.dumps(LOVART_CALL)))))
    assert out["image_plan"][1:] == ["运输箱", "手提袋", "封条/感谢卡"]
    assert "image_plan" not in _with_lang("zh", "", lambda: asyncio.run(bot_tools.ask_user(
        {"questions": [{"id": "x", "prompt": "随便问问？", "options": _opts(["a", "b"])}]})))


# --- _LOCKS only holds live turns (Tech) ----------------------------------------------------------

def test_locks_drop_ended_and_replaced_turns():
    pk._LOCKS.clear()
    chats = [paid_guard.noturn_key(f"pk-lock-{n}") for n in range(3)]
    for c in chats:  # three turns that start, use the hook, then end
        token = GUARD_CHAT_ID.set(c)
        try:
            paid_guard.begin_turn(c, text="", provider_text="", lang="zh")
            pk.lock_request(_call("p", ["shape:p"]))
            assert c in pk._LOCKS
            paid_guard.end_turn(c)
        finally:
            GUARD_CHAT_ID.reset(token)
    _with_lang("zh", "", lambda: pk.lock_request(_call("p", ["shape:p"])))
    assert not any(c in pk._LOCKS for c in chats)  # ended turns are gone
    assert len(pk._LOCKS) <= 1
    # Same chat, new turn: the old entry is replaced, not kept beside it.
    c = paid_guard.noturn_key("pk-lock-same")
    token = GUARD_CHAT_ID.set(c)
    try:
        g1 = paid_guard.begin_turn(c, text="", provider_text="", lang="zh")
        pk.lock_request(_call("p", ["shape:p"]))
        g2 = paid_guard.begin_turn(c, text="", provider_text="", lang="zh")
        out = pk.lock_request(_call("p", ["shape:p"]))
        assert out["ratio"] == "3:4" and pk._LOCKS[c]["guard"] is g2 is not g1
        assert sum(1 for lk in pk._LOCKS.values() if lk["guard"] in (g1, g2)) == 1
    finally:
        GUARD_CHAT_ID.reset(token)
        paid_guard.TURNS.pop(c, None)


# --- more than three scopes with A: the anchor is A (Product, 22:25) ------------------------------

@pytest.mark.parametrize("answers,anchor,expected", [
    # A+B+C+D (any click order): anchor A, then B / C / D, no A+D squeeze.
    (_sel("D", "C", "B", "A"), "外盒; 瓶标; 内托",
     ["运输箱; 手提袋; 封条/感谢卡", "同系列多支 / 多香型陈列", "标注尺寸的结构的构图纸; 平面刀版稿"]),
    # A+B+C+D + free text: anchor A; B, C, D, E round-robin over images 2-4 (E shares image 2 with B).
    (_sel("A", "B", "C", "D", other="金属礼盒"), "外盒; 瓶标; 内托",
     ["运输箱; 手提袋; 封条/感谢卡; 金属礼盒", "同系列多支 / 多香型陈列", "标注尺寸的结构的构图纸; 平面刀版稿"]),
    # A+B+C + free text (4 scopes incl. E): anchor A, then B / C / E.
    (_sel("A", "B", "C", other="金属礼盒"), "外盒; 瓶标; 内托",
     ["运输箱; 手提袋; 封条/感谢卡", "同系列多支 / 多香型陈列", "金属礼盒"]),
])
def test_more_than_three_scopes_with_a_put_a_on_the_anchor(answers, anchor, expected):
    plan, reqs = _answered_turn(answers)
    assert [r["ratio"] for r in reqs] == ["3:4", "4:3", "4:3", "4:3"]
    assert _shows(reqs[0]) == anchor
    assert [_shows(r) for r in reqs[1:]] == expected
    assert plan[0] == f"{pk.ANCHOR_PLAN}; it shows {anchor}" and plan[1:] == expected
    assert reqs[0]["prompt"].startswith("image 1")


def test_more_than_three_scopes_without_a_keep_the_anchor_free():
    """B+C+D + free text: no A, so the anchor has no scope line; the four share images 2-4 round-robin."""
    plan, reqs = _answered_turn(_sel("B", "C", "D", other="金属礼盒"))
    assert _shows(reqs[0]) is None and plan[0] == pk.ANCHOR_PLAN
    assert [_shows(r) for r in reqs[1:]] == ["运输箱; 手提袋; 封条/感谢卡; 金属礼盒", "同系列多支 / 多香型陈列",
                                            "标注尺寸的结构的构图纸; 平面刀版稿"]


def test_skill_text_does_not_hardcode_scope_to_image_assignment():
    """#1106: scope-to-image assignment is planned from the user's selection, not a verbatim script."""
    instr = _instructions()
    assert "selected extension view boards" in instr
    assert "More than three scopes with A among them: image 1, the anchor, is A" not in instr
    assert "A+B+C+D is A / B / C / D" not in instr
    assert "round-robin in A-D order" not in instr
