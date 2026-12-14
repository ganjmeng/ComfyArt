"""#707 size compatibility: requested pixels, the payload the adapter would submit,
and the pixels a provider file would deliver are three different facts.

The catalog fixture supplies schemas. No WaveSpeed HTTP and no new image file.
A 1584×396 provider file in one test is an explicit mock standing in for the
already-authorized Qwen check; this file does not re-run that check.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import uuid
from pathlib import Path

import pytest

from ComfyArt.api import paid_guard, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import GUARD_CHAT_ID
from ComfyArt.api.skill_size import (
    VERIFIED, accepts_exact_pixels, audit_file, linkedin_decision, provider_submit, reconcile,
)
from ComfyArt.api.wavespeed import _schema

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests/fixtures/wavespeed_catalog_subset.json").read_text(encoding="utf-8"))
FLARE = "openai/gpt-image-2.5-flare/text-to-image"
DEFAULT_T2I = "openai/gpt-image-2.6-flare/text-to-image"
QWEN = VERIFIED["text_to_image"]
QWEN_EDIT = VERIFIED["image_edit"]
SENT: list[tuple[str, dict]] = []
# Recorded from a read-only GET of the live WaveSpeed catalog. Unit tests never
# fetch that endpoint; re-check with scripts/check_wavespeed_fixture.py (not CI).
# /edit size is x-hidden; /text-to-image size is visible and has a default.
LIVE_QWEN20_SIZE = {
    QWEN_EDIT: {
        "description": "Image dimensions in width*height format (e.g., 1024*1024, 1280*720)",
        "maximum": 4096,
        "minimum": 256,
        "type": "string",
        "x-hidden": True,
    },
    QWEN: {
        "default": "1024*1024",
        "description": "Image dimensions in width*height format (e.g., 1024*1024, 1280*720)",
        "maximum": 4096,
        "minimum": 256,
        "type": "string",
    },
}


def _flare():
    return _schema(FIXTURE[FLARE])


def _qwen():
    return _schema(FIXTURE[QWEN])


def test_flare_snaps_and_qwen_schema_submits_exact_size():
    flare = provider_submit(_flare(), 1584, 396)
    assert flare.get("aspect_ratio") == "3:1"
    assert flare.get("resolution") == "2k"
    assert "size" not in flare
    assert accepts_exact_pixels(_flare(), 1584, 396) is False
    # A prompt that merely mentions 1584x396 does not make this payload exact.
    assert "1584*396" not in json.dumps(flare)
    qwen = provider_submit(_qwen(), 1584, 396)
    assert qwen == {"size": "1584*396"}
    assert accepts_exact_pixels(_qwen(), 1584, 396) is True
    broken = {"properties": {"prompt": {}}}
    assert accepts_exact_pixels(broken, 1584, 396) is False


def test_delivery_follows_provider_pixels_not_the_request():
    # Mock file sizes only. Nothing here opens an image or calls a provider.
    same = reconcile((1584, 396), (1584, 396))
    assert same["requested"] == {"width": 1584, "height": 396}
    assert same["provider_output"] == same["delivered"] == {"width": 1584, "height": 396}
    assert same["match"] is True
    snapped = reconcile((1584, 396), (2048, 682))
    assert snapped["requested"]["width"] == 1584
    assert snapped["delivered"] == {"width": 2048, "height": 682}
    assert snapped["match"] is False
    assert reconcile((1584, 396), None)["delivered"] is None


def test_auto_uses_qwen_only_while_its_schema_accepts_exact_size():
    cfg = wavespeed.load_config()
    choice = linkedin_decision(
        {"prompt": "LinkedIn banner with the words Data", "skill": "linkedin-banner", "width": 1584, "height": 396},
        FIXTURE, cfg)
    assert "block" not in choice
    assert choice["args"]["model"] == QWEN
    assert choice["args"]["size_lock"] is True
    assert choice["args"]["size_candidates"] == [QWEN]
    assert "auto_model" not in choice["args"]
    assert choice["choice"]["provider_submit"] == {"size": "1584*396"}
    # Schema no longer accepts exact size: do not keep the id, and do not snap to flare.
    bare = json.loads(json.dumps(FIXTURE))
    bare[QWEN]["api_schema"]["api_schemas"][0]["request_schema"]["properties"].pop("size")
    refused = linkedin_decision(
        {"prompt": "banner", "skill": "linkedin-banner", "width": 1584, "height": 396}, bare, cfg)
    assert refused["block"]["submitted"] is False
    assert refused["block"]["model"] == ""
    assert QWEN not in refused["block"]["note"]
    assert "1584" in refused["block"]["note"]


def test_named_flare_is_refused_before_submit():
    cfg = wavespeed.load_config()
    got = linkedin_decision(
        {"prompt": "banner 1584x396", "skill": "linkedin-banner", "model": FLARE, "width": 1584, "height": 396},
        FIXTURE, cfg)
    block = got["block"]
    assert block["submitted"] is False and block["status"] == "failed"
    assert block["model"] == FLARE
    assert block["requested_size"] == {"width": 1584, "height": 396}
    assert block["provider_submit"]["aspect_ratio"] == "3:1"
    assert block["provider_output"] is None and block["delivered_size"] is None
    assert "没有提交" in block["note"] and "没有换模型" in block["note"]
    assert "1584*396" not in json.dumps(block["provider_submit"])


def test_other_skills_and_plain_banner_keep_the_table():
    # #825: banner/poster keywords hit poster_text -> 2.6 Flare; feature default is also flare
    plain = canvas._auto_choice("generate_image", {"prompt": "LinkedIn banner for a data engineer"})
    assert plain["model"] == DEFAULT_T2I and plain["category"] == "poster_text"
    poster = canvas._auto_choice("generate_image", {"prompt": "Movie poster with the headline SUMMER"})
    assert poster["model"] == DEFAULT_T2I and poster["category"] == "poster_text"
    cfg = wavespeed.load_config()
    assert cfg["features"]["text_to_image"]["default"] == DEFAULT_T2I
    # Qwen 2.0 stays off the Lovart dropdown. The skill path uses it only when the schema accepts the size.
    assert QWEN not in cfg["features"]["text_to_image"]["recommended"]
    assert QWEN not in [m["id"] for m in cfg["features"]["text_to_image"]["models"]]


@pytest.fixture
def relay(monkeypatch):
    SENT.clear()

    async def submit(action, args, project, timeout, chat=""):
        SENT.append((action, dict(args)))
        return {"ids": ["shape:g1"], "model": args.get("model") or args.get("edit_model")}

    async def catalog(refresh=False):
        return FIXTURE

    async def no_approval(label):
        return None

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "maybe_ask_run_approval", no_approval)
    monkeypatch.setattr(wavespeed, "catalog", catalog)


def _run(tool, **args):
    chat = paid_guard.noturn_key(f"size-{uuid.uuid4().hex}")
    token = GUARD_CHAT_ID.set(chat)
    try:
        return asyncio.run(canvas.TOOLS[tool]["handler"](args))
    finally:
        GUARD_CHAT_ID.reset(token)
        paid_guard.TURNS.pop(chat, None)


def test_relay_auto_submits_qwen_and_does_not_claim_a_file(relay):
    out = _run("generate_image", prompt="Professional LinkedIn banner, headline in quotes", skill="linkedin-banner")
    assert SENT and SENT[0][0] == "generate_image"
    sent = SENT[0][1]
    assert sent["model"] == QWEN
    assert sent["width"] == 1584 and sent["height"] == 396 and sent["size_lock"] is True
    assert sent.get("model") != FLARE
    assert out["provider_submit"] == {"size": "1584*396"}
    assert out["requested_size"] == {"width": 1584, "height": 396}
    assert out["provider_output"] is None and out["delivered_size"] is None
    assert out["model_choice"]["model"] == QWEN
    assert "1584" in out["model_choice"]["note"]


def test_relay_named_flare_does_not_submit(relay):
    out = _run("generate_image", prompt="banner", skill="linkedin-banner", model=FLARE, width=1820, height=1024)
    assert SENT == []
    assert out["submitted"] is False
    assert out["requested_size"] == {"width": 1584, "height": 396}  # skill size replaces the invented 1820×1024
    assert out["provider_submit"]["aspect_ratio"] == "3:1"
    assert out["provider_output"] is None


def test_relay_refs_use_the_edit_schema_not_flare(relay):
    out = _run("generate_image", prompt="banner", skill="linkedin-banner", refs=["shape:face"])
    assert SENT[0][1]["edit_model"] == QWEN_EDIT
    assert SENT[0][1].get("model") != FLARE
    assert out["provider_submit"] == {"size": "1584*396"}
    assert accepts_exact_pixels(_schema(FIXTURE[QWEN_EDIT]), 1584, 396, QWEN_EDIT)


def test_fixture_qwen20_size_keeps_live_x_hidden():
    """Fail if the catalog fixture regresses to a bare `size: {}` (tests would pass for the wrong reason).

    Does not call WaveSpeed. `wavespeed-ai/qwen-image-2.0/edit` size must stay x-hidden, matching live.
    """
    assert set(LIVE_QWEN20_SIZE) == set(wavespeed.HIDDEN_SIZE_ALLOWLIST) == {QWEN_EDIT, QWEN}
    for mid, expected in LIVE_QWEN20_SIZE.items():
        got = _schema(FIXTURE[mid])["properties"]["size"]
        assert got == expected, f"{mid} fixture size drifted from the recorded live shape"
    assert _schema(FIXTURE[QWEN_EDIT])["properties"]["size"].get("x-hidden") is True


def test_hidden_size_allowlist_only_covers_qwen_image_20():
    """Live catalog marks qwen-image-2.0/edit size as x-hidden. Only the two allowlisted ids may submit it."""
    hidden = {"properties": {"size": {
        "type": "string", "minimum": 256, "maximum": 4096, "x-hidden": True,
        "description": "Image dimensions in width*height format (e.g., 1024*1024, 1280*720)",
    }}}
    other = "bytedance/seedream-v5.0-pro/edit"
    assert wavespeed.HIDDEN_SIZE_ALLOWLIST == frozenset({QWEN_EDIT, QWEN})
    assert provider_submit(hidden, 1584, 396) == {}
    assert accepts_exact_pixels(hidden, 1584, 396) is False
    assert provider_submit(hidden, 1584, 396, other) == {}
    assert accepts_exact_pixels(hidden, 1584, 396, other) is False
    assert provider_submit(hidden, 1584, 396, QWEN_EDIT) == {"size": "1584*396"}
    assert accepts_exact_pixels(hidden, 1584, 396, QWEN_EDIT) is True
    assert provider_submit(hidden, 1024, 1280, QWEN) == {"size": "1024*1280"}
    assert accepts_exact_pixels(hidden, 1024, 1824, QWEN) is True
    # Visible size still submits without being on the allowlist.
    visible = {"properties": {"size": {"type": "string", "minimum": 256, "maximum": 4096}}}
    assert provider_submit(visible, 1584, 396, other) == {"size": "1584*396"}


@pytest.mark.parametrize("skill,w,h", [
    ("linkedin-banner", 1584, 396),
    ("before-after", 1920, 1080),
    ("game-art", 1024, 1824),
])
def test_relay_exact_skills_with_refs_submit_qwen_edit_size(relay, skill, w, h):
    """#828 exact-size skills with a reference image go through generate_image and submit W*H on the edit model."""
    out = _run("generate_image", prompt="skill canvas with a reference", skill=skill, refs=["shape:face"])
    assert SENT and SENT[-1][0] == "generate_image"
    sent = SENT[-1][1]
    assert sent["edit_model"] == QWEN_EDIT
    assert sent.get("model") != FLARE
    assert sent["size_lock"] is True and sent["size_candidates"] == [QWEN_EDIT]
    assert sent["width"] == w and sent["height"] == h
    assert out["provider_submit"] == {"size": f"{w}*{h}"}
    assert out["model_choice"]["model"] == QWEN_EDIT


def test_relay_non_allowlisted_hidden_size_is_blocked(relay, monkeypatch):
    # FLARE is registered for generate_image (text_to_image dropdown). An /edit id
    # is treated as unregistered and Auto would send Qwen instead of blocking.
    # Keep only an x-hidden size field so the refusal is the allowlist, not a snapped ratio.
    mid = FLARE
    catalog = json.loads(json.dumps(FIXTURE))
    catalog[mid]["api_schema"]["api_schemas"][0]["request_schema"]["properties"] = {
        "prompt": {},
        "size": {"type": "string", "minimum": 256, "maximum": 4096, "x-hidden": True},
    }

    async def catalog_fn(refresh=False):
        return catalog

    monkeypatch.setattr(wavespeed, "catalog", catalog_fn)
    out = _run("generate_image", prompt="banner", skill="linkedin-banner", model=mid, refs=["shape:face"])
    assert SENT == []
    assert out["submitted"] is False
    assert out["model"] == mid
    assert "size" not in (out.get("provider_submit") or {})
    assert "没有提交" in (out.get("note") or out.get("error") or "")


def test_build_payload_sends_allowlisted_hidden_size_only():
    hidden_size = {"type": "string", "minimum": 256, "maximum": 4096, "x-hidden": True}
    schema = {"properties": {
        "prompt": {"type": "string"},
        "size": hidden_size,
        "foo": {"type": "string", "x-hidden": True},
    }}
    inputs = {"prompt": "banner", "width": 1584, "height": 396}
    allowed = asyncio.run(wavespeed.build_payload(None, schema, inputs, QWEN_EDIT))
    assert allowed["size"] == "1584*396"
    assert allowed["prompt"] == "banner"
    assert "foo" not in allowed  # allowlist is only for size, not every hidden field
    blocked = asyncio.run(wavespeed.build_payload(None, schema, inputs, "bytedance/seedream-v5.0-pro/edit"))
    assert "size" not in blocked
    assert "foo" not in blocked
    # text-to-image is also allowlisted if its size is later marked hidden
    t2i = asyncio.run(wavespeed.build_payload(None, schema, {"prompt": "x", "width": 1024, "height": 1824}, QWEN))
    assert t2i["size"] == "1024*1824"


PRO_EDIT = "google/nano-banana-pro/edit"
NANO_EDIT = "google/nano-banana-2.1/edit"


def test_relay_game_art_uses_exact_size_not_flare(relay):
    out = _run("generate_image", prompt="skill canvas", skill="game-art")
    sent = SENT[-1][1]
    assert sent["model"] == QWEN and sent.get("model") != FLARE
    assert sent["size_lock"] is True and sent["size_candidates"] == [QWEN]
    assert sent["width"] == 1024 and sent["height"] == 1824
    assert out["model_choice"]["model"] == QWEN
    assert out["provider_submit"] == {"size": "1024*1824"}


def test_relay_pose_fission_without_refs_refuses_before_submit(relay):
    out = _run("generate_image", prompt="skill canvas", skill="pose-fission")
    assert SENT == []
    assert out.get("submitted") is False
    blob = " ".join(str(out.get(k) or "") for k in ("user_message", "error", "note"))
    assert "请上传一张人物照片" in blob
    dumped = json.dumps(out)
    assert QWEN not in dumped and QWEN_EDIT not in dumped


def test_relay_pose_fission_with_refs_uses_skill_pin(relay):
    out = _run("generate_image", prompt="Change only: profile", skill="pose-fission", refs=["shape:base"])
    assert SENT and SENT[0][0] == "generate_image"
    sent = SENT[0][1]
    assert sent["edit_model"] == PRO_EDIT
    assert sent.get("edit_resolution") == "2k"
    assert sent.get("ratio") == "3:4"
    assert sent.get("size_lock") is not True
    assert sent.get("width") != 1536 and sent.get("height") != 2048
    assert "1536*2048" not in json.dumps(sent)
    assert sent.get("model") not in {QWEN, QWEN_EDIT, FLARE}
    assert out["model_choice"]["model"] == PRO_EDIT
    assert out["model_choice"]["category"] == "skill"


def test_relay_pose_fission_with_base_uses_skill_pin(relay):
    out = _run("generate_image", prompt="Change only: profile", skill="pose-fission", base="shape:base")
    assert SENT
    sent = SENT[-1][1]
    assert sent["edit_model"] == PRO_EDIT
    assert sent.get("edit_resolution") == "2k" and sent.get("ratio") == "3:4"
    assert sent.get("size_lock") is not True
    assert out["model_choice"]["model"] == PRO_EDIT


def test_relay_pose_fission_fallback_only_nano_banana_21(relay):
    out = _run("generate_image", prompt="Change only: profile", skill="pose-fission",
               refs=["shape:base"], fallback_for=PRO_EDIT)
    assert SENT
    sent = SENT[-1][1]
    assert sent["edit_model"] == NANO_EDIT
    assert sent.get("edit_resolution") == "2k" and sent.get("ratio") == "3:4"
    assert sent.get("size_lock") is not True
    assert sent.get("width") != 1536 and sent.get("height") != 2048
    assert QWEN not in (sent.get("model"), sent.get("edit_model"))
    assert QWEN_EDIT not in (sent.get("model"), sent.get("edit_model"))
    assert out["model_choice"]["model"] == NANO_EDIT
    assert out["model_choice"]["category"] == "skill_fallback"
    assert out["model_choice"].get("fallback") == PRO_EDIT


def test_relay_pose_fission_second_failure_does_not_use_qwen(relay):
    out = _run("generate_image", prompt="Change only: profile", skill="pose-fission",
               refs=["shape:base"], fallback_for=NANO_EDIT)
    assert SENT == []
    dumped = json.dumps(out)
    assert QWEN not in dumped and QWEN_EDIT not in dumped


def test_exact_skills_pin_inventory():
    from ComfyArt.api.auto_models import skill_pin
    from ComfyArt.api.skill_size import EXACT_SKILLS
    pins = {s: skill_pin(s) for s in sorted(EXACT_SKILLS)}
    pinned = {s: p for s, p in pins.items() if p}
    assert set(EXACT_SKILLS) == {"linkedin-banner", "before-after", "pose-fission", "game-art"}
    assert set(pinned) == {"pose-fission"}
    row = pinned["pose-fission"]
    assert row["model"] == PRO_EDIT
    assert row["resolution"] == "2k" and row["ratio"] == "3:4"
    assert row["fallback"] == NANO_EDIT
    assert row["feature"] == "image_edit"


def test_relay_every_auto_models_pin_is_honoured_with_refs(relay, monkeypatch):
    """Every skill pin in api/auto_models.json must reach generate_image as that full model id.

    A reference image is present so the image_edit pin applies. The real
    generate_image entry must go through select_model (pin → exact size → Auto
    table). Exact-size routing and Auto must not substitute another model.
    """
    table = json.loads((ROOT / "api/auto_models.json").read_text(encoding="utf-8")).get("skills") or {}
    pins = {name: row for name, row in table.items()
            if name != "_comment" and isinstance(row, dict) and row.get("model")}
    assert pins, "auto_models.json must list at least one skill pin"
    through = []
    real = canvas.select_model

    def wrapped(*a, **k):
        choice = real(*a, **k)
        through.append(choice)
        return choice

    monkeypatch.setattr(canvas, "select_model", wrapped)
    seen = []
    for skill, pin in sorted(pins.items()):
        SENT.clear()
        # #957: portrait-studio with refs requires an explicit valid shot.
        # This fixture only supplies that contract; pin assertions stay unchanged.
        kwargs = dict(prompt=f"{skill} pin honour", skill=skill, refs=["shape:base"])
        if skill == "portrait-studio":
            kwargs["shot"] = "closeup"
        out = _run("generate_image", **kwargs)
        assert SENT, f"{skill}: expected a submit of the pinned model, nothing was sent"
        sent = SENT[-1][1]
        submitted = sent.get("edit_model") or sent.get("model")
        # A dual t2i/edit pin (ai-model) submits edit_model when a reference is present.
        expected = pin.get("edit_model") or pin["model"]
        assert submitted == expected, (
            f"{skill}: submitted {submitted!r}, expected pin {expected!r}")
        assert submitted not in {QWEN, QWEN_EDIT, FLARE}
        assert out.get("model_choice", {}).get("model") == expected
        seen.append((skill, submitted))
    assert through, "generate_image must pick the model via select_model"
    assert any(
        (c or {}).get("model") == (pin.get("edit_model") or pin["model"])
        and (c or {}).get("category") == "skill"
        for pin in pins.values() for c in through
    )
    # pose-fission stays pinned; ai-model is a dual t2i/edit pin. Visit whatever the table lists.
    assert "pose-fission" in {s for s, _m in seen}


@pytest.mark.parametrize("skill,w,h,size", [
    ("before-after", 1920, 1080, "1920*1080"),
    ("game-art", 1024, 1824, "1024*1824"),
    ("linkedin-banner", 1584, 396, "1584*396"),
])
def test_relay_unpinned_exact_skills_with_refs_still_qwen(relay, skill, w, h, size):
    out = _run("generate_image", prompt="skill canvas", skill=skill, refs=["shape:ref1"])
    sent = SENT[-1][1]
    assert sent["edit_model"] == QWEN_EDIT
    assert sent.get("model") not in {FLARE, PRO_EDIT, NANO_EDIT}
    assert sent["size_lock"] is True and sent["width"] == w and sent["height"] == h
    assert out["provider_submit"] == {"size": size}
    assert out["model_choice"]["model"] == QWEN_EDIT


def test_select_model_without_catalog_does_not_block_unpinned_exact_skills():
    """_price_call and local_llm fallback call _auto_choice with no catalog.

    A missing catalog must not run linkedin_decision (an empty {} catalog would
    look like there is no eligible exact-size model and block the call).
    Unpinned exact-size skills fall through to the Auto table, and reading
    the chosen model must not raise KeyError.
    """
    # Mirror bot/local_llm.py: _price_call uses _auto_choice(...) or {}; the
    # fallback path used to do picked["model"] and throw on a block dict.
    cases = [
        {"prompt": "price/local_llm no-catalog path", "skill": "linkedin-banner"},
        {"prompt": "price/local_llm no-catalog path", "skill": "before-after"},
        {"prompt": "price/local_llm no-catalog path", "skill": "game-art"},
        {"prompt": "price/local_llm no-catalog path", "skill": "linkedin-banner", "refs": ["shape:r"]},
        {"prompt": "price/local_llm no-catalog path", "skill": "before-after", "refs": ["shape:r"]},
        {"prompt": "price/local_llm no-catalog path", "skill": "game-art", "refs": ["shape:r"]},
    ]
    for args in cases:
        choice = canvas.select_model("generate_image", args)  # catalog omitted on purpose
        assert choice is not None, args
        assert "block" not in choice, args
        # same access pattern as local_llm after the fix (and _price_call)
        failed = str((choice or {}).get("model") or "")
        priced = str(choice.get("edit_model") or choice.get("model") or "")
        assert failed and priced, (args, choice)
        # Auto table, not a Qwen exact-size pick (no catalog to prove the schema)
        assert priced != QWEN and priced != QWEN_EDIT, (args, priced)

    # The KeyError path: a block-shaped result must not blow up .get("model")
    blocked = canvas.select_model("generate_image", {"prompt": "p", "skill": "pose-fission"})
    assert blocked and blocked.get("block")
    assert str((blocked or {}).get("model") or "") == ""


def test_relay_and_price_survive_when_catalog_raises(relay, monkeypatch):
    """generate_image / _auto_choice must not fail closed if catalog() raises."""

    async def boom(refresh=False):
        raise RuntimeError("catalog down")

    monkeypatch.setattr(wavespeed, "catalog", boom)
    # A plain Auto call never needed the catalog.
    out = _run("generate_image", prompt="a red apple on a table")
    assert SENT and SENT[-1][0] == "generate_image"
    assert (out.get("model_choice") or {}).get("model")
    SENT.clear()
    # An unpinned exact-size skill without a catalog falls through to Auto, not a block.
    out = _run("generate_image", prompt="skill canvas", skill="game-art")
    assert SENT, out
    assert out.get("submitted") is not False
    assert "block" not in (out or {})
    priced = str((out.get("model_choice") or {}).get("model") or "")
    assert priced and priced != QWEN


def test_relay_before_after_uses_exact_size_not_flare(relay):
    out = _run("generate_image", prompt="beauty before after comparison banner", skill="before-after")
    assert SENT
    sent = SENT[-1][1]
    assert sent["model"] == QWEN and sent.get("model") != FLARE
    assert sent["size_lock"] is True and sent["size_candidates"] == [QWEN]
    assert sent["width"] == 1920 and sent["height"] == 1080
    assert out["model_choice"]["model"] == QWEN
    assert out["model_choice"]["category"] == "skill_size"
    assert out["provider_submit"] == {"size": "1920*1080"}


def test_size_lock_model_submits_without_joining_the_dropdown():
    with pytest.raises(wavespeed.WaveSpeedError):
        wavespeed.resolve_model("text_to_image", QWEN)
    assert wavespeed.resolve_model("text_to_image", QWEN, size_lock=True) == QWEN
    with pytest.raises(wavespeed.WaveSpeedError):
        wavespeed.resolve_model("text_to_image", "made/up-model", size_lock=True)
    cfg = wavespeed.load_config()
    assert QWEN not in [m["id"] for m in cfg["features"]["text_to_image"]["models"]]
    assert cfg["features"]["text_to_image"]["default"] == DEFAULT_T2I


def _png(w: int, h: int) -> bytes:
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (1, 2, 3)).save(buf, format="PNG")
    return buf.getvalue()


def test_audit_file_reads_bytes_then_reconciles():
    ok = audit_file(_png(1584, 396), (1584, 396))
    assert ok["match"] is True and ok["error"] is None
    assert ok["requested"] == ok["provider_output"] == ok["delivered"] == {"width": 1584, "height": 396}
    bad = audit_file(_png(2048, 682), (1584, 396))
    assert bad["match"] is False and bad["read_error"] is False
    assert bad["provider_output"] == {"width": 2048, "height": 682}
    assert bad["delivered"] == bad["provider_output"]
    assert "2048×682" in bad["error"] and "已按原图交付" in bad["error"]
    assert bad["error"] == "出图尺寸低于预期（实际 2048×682），已按原图交付。 / Output is smaller than expected (2048×682). Delivered as generated."
    dead = audit_file(b"NOTPNG", (1584, 396))
    assert dead["read_error"] is True and dead["provider_output"] is None and dead["delivered"] is None
    assert dead["error"] == "出图尺寸未能核对，已按原图交付。 / Output size could not be checked. Delivered as generated."
    # The same three facts stay distinct from a request that merely named the size.
    assert reconcile((1584, 396), (2048, 682))["match"] is False


def test_size_lock_preference_cases():
    """Not-in-dropdown is allowed. An unchecked model is not forced on. No candidate left means nothing submitted."""
    proc = subprocess.run(
        ["node", "--experimental-strip-types", "--disable-warning=ExperimentalWarning",
         str(ROOT / "tests/js/size_lock_pref_run.ts")],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
    got = json.loads(proc.stdout)
    qwen = QWEN
    seedream = "bytedance/seedream-v5.0-lite/text-to-image"
    assert got["absent"] == {"ok": True, "model": qwen, "reason": "not_in_dropdown"}
    assert got["disabled"] == {"ok": False, "reason": "disabled"}
    assert got["allDisabled"] == {"ok": False, "reason": "disabled"}
    assert got["keepsOther"] == {"ok": True, "model": seedream, "reason": "checked"}
    assert got["keepsOther"]["model"] != qwen
    assert got["permittedOffDropdown"] == {"ok": True, "model": qwen, "reason": "checked"}
    assert "没有可用的尺寸兼容模型" in got["refused"] and got["refused"].startswith("没有提交：")
    assert got["refusedKept"] is True
    assert "默认模型" in got["refused"]
    assert got["match"] is None
    assert "2048×682" in got["mismatch"] and "1584×396" in got["mismatch"] and got["mismatchKept"] is True
    assert "读不出像素" in got["unread"] and got["unreadKept"] is True
    assert got["placed"] == got["mismatch"]
    assert got["quiet"] is None
    bot = (ROOT / "src/botCommands.ts").read_text(encoding="utf-8")
    gate = bot.split("async function startGenerator", 1)[1].split("const id = createGenerator", 1)[0]
    assert "pickSizeModel(" in gate and "SIZE_LOCK_REFUSED" in gate
    assert "const locked: ModelDef | undefined = lockId" not in bot
    gen = (ROOT / "src/generate.ts").read_text(encoding="utf-8")
    assert "size_lock: true" in gen
    poll = (ROOT / "api/wavespeed.py").read_text(encoding="utf-8")
    body = poll.split("async def _poll_once", 1)[1].split("\nasync def ", 1)[0]
    assert "_audit_locked_files(job, refs)" in body and "audit_file(" in poll
    assert "isOwnSizeError(msg)" in (ROOT / "src/wsErrors.ts").read_text(encoding="utf-8")
    # P1 hotfix (#911): the page checks the lock but always places a charged file (notice, not refusal).
    jobs = (ROOT / "src/jobs.ts").read_text(encoding="utf-8")
    assert "lockedDeliveryNotice(holder.meta, media)" in jobs and "throw new Error(refused)" not in jobs
    assert wavespeed.load_config()["features"]["text_to_image"]["default"] == DEFAULT_T2I


def test_failed_banner_is_not_retried_on_flare(relay):
    out = _run("generate_image", prompt="banner", skill="linkedin-banner", fallback_for=QWEN)
    assert SENT == []
    assert out["submitted"] is False
    assert FLARE not in out["note"]
    assert "没有提交" in out["note"]


@pytest.mark.asyncio
@pytest.mark.parametrize("ratio", [None, "1:1"])
async def test_declared_exact_default_uses_same_model_and_size_in_quote_and_dispatch(relay, monkeypatch, ratio):
    args = {"skill": "logo-abstract", "prompt": "a minimal mark", "refs": ["shape:source"], "ref_modes": ["content"]}
    if ratio:
        args["ratio"] = ratio
        args["model"] = "auto"
    else:
        args.update(width=2048, height=2048)
    model, inputs = canvas.quote_route("generate_image", args, catalog=FIXTURE)
    assert model == QWEN_EDIT
    assert inputs["images"] == ["ref-1"]
    assert (inputs["width"], inputs["height"], inputs["size"]) == (2048, 2048, "2048*2048")
    priced = await wavespeed.priced_inputs(model, inputs)
    assert priced["size"] == "2048*2048" and "aspect_ratio" not in priced

    result = await canvas._relay_run("generate_image", args, "", 20)
    [(action, dispatched)] = SENT
    assert action == "generate_image" and dispatched["edit_model"] == model
    assert dispatched["size_candidates"] == [model] and "size_lock_mode" not in dispatched
    assert dispatched["model"] == model and dispatched["auto_model"] is False
    assert dispatched["model_choice"]["auto"] is True
    assert dispatched["refs"] == args["refs"] and dispatched["ref_modes"] == ["content"]
    assert result["provider_submit"] == {"size": "2048*2048"}

    async def mock_upload(_session, source):
        assert source == "shape:source"
        return "http://fixture.invalid/source.png"

    monkeypatch.setattr(wavespeed, "_media", mock_upload)
    supplied = await wavespeed.build_payload(None, _schema(FIXTURE[model]), {**dispatched, "images": dispatched["refs"]}, model)
    assert supplied["size"] == priced["size"]
    assert "aspect_ratio" not in supplied
    assert supplied["images"] == ["http://fixture.invalid/source.png"]


@pytest.mark.asyncio
@pytest.mark.parametrize("unavailable", [True, False])
async def test_declared_exact_default_blocks_quote_dispatch_and_fallback_without_exact_schema(relay, monkeypatch, unavailable):
    from ComfyArt.bot.plan_quote import _price_step

    catalog = {} if unavailable else {FLARE: FIXTURE[FLARE]}

    async def lookup(refresh=False):
        if unavailable:
            raise wavespeed.WaveSpeedError("offline catalog fixture")
        return catalog

    async def no_pricing(*_args):
        pytest.fail("A blocked exact default must not price another model")

    monkeypatch.setattr(wavespeed, "catalog", lookup)
    monkeypatch.setattr(wavespeed, "cached_models", lambda: catalog)
    args = {"skill": "logo-abstract", "prompt": "a minimal mark", "ratio": "1:1", "refs": ["shape:source"]}
    model, refusal = canvas.quote_route("generate_image", args)
    assert model == "" and refusal["param_blocked"]["submitted"] is False
    assert refusal["param_blocked"]["requested_size"] == {"width": 2048, "height": 2048}
    line = await _price_step({"tool": "generate_image", "model": "", "arguments": args},
                             no_pricing, no_pricing, canvas.quote_route)
    assert line.blocked and line.units == 0

    for failed in ("", QWEN_EDIT):
        result = await canvas._relay_run("generate_image", args, failed, 20)
        assert result["submitted"] is False
        assert result["requested_size"] == {"width": 2048, "height": 2048}
    assert SENT == []


@pytest.mark.asyncio
async def test_declared_exact_default_leaves_normalized_explicit_ratio_on_existing_edit_route(relay, monkeypatch):
    from ComfyArt.bot.skill_output import apply_generate

    args = apply_generate({"skill": "logo-abstract", "prompt": "a minimal mark", "ratio": "1:1",
                           "refs": ["shape:source"]}, user_text="请按 4:5 出图")
    model, inputs = canvas.quote_route("generate_image", args, catalog={})
    assert model == wavespeed.load_config()["features"]["image_edit"]["default"]
    assert (inputs["width"], inputs["height"], inputs["ratio"]) == (1638, 2048, "4:5")
    assert "size" not in inputs and "size_candidates" not in inputs

    async def unavailable(refresh=False):
        raise wavespeed.WaveSpeedError("offline catalog fixture")

    monkeypatch.setattr(wavespeed, "catalog", unavailable)
    await canvas._relay_run("generate_image", args, "", 20)
    [(_, dispatched)] = SENT
    assert dispatched["edit_model"] == model
    assert (dispatched["width"], dispatched["height"], dispatched["ratio"]) == (1638, 2048, "4:5")
    assert "size_candidates" not in dispatched


def test_declared_exact_default_does_not_fill_an_unplanned_canvas():
    args = {"skill": "logo-abstract", "prompt": "a minimal mark", "refs": ["shape:source"]}
    model, inputs = canvas.quote_route("generate_image", args, catalog={})
    assert model == wavespeed.load_config()["features"]["image_edit"]["default"]
    assert {"width", "height", "size"}.isdisjoint(inputs)


@pytest.mark.asyncio
@pytest.mark.parametrize("named_edit, accepts", [(QWEN_EDIT, True), (FLARE, False), (QWEN, False)])
async def test_declared_exact_default_validates_the_named_edit_before_pricing_or_dispatch(relay, named_edit, accepts):
    args = {"skill": "logo-abstract", "prompt": "a minimal mark", "ratio": "1:1", "refs": ["shape:source"],
            "model": "auto", "edit_model": named_edit}
    model, inputs = canvas.quote_route("generate_image", args, catalog=FIXTURE)
    out = await canvas._relay_run("generate_image", args, "", 20)
    if accepts:
        assert model == named_edit and inputs["size"] == "2048*2048"
        [(_, dispatched)] = SENT
        assert dispatched["model"] == dispatched["edit_model"] == named_edit
        assert dispatched["size_candidates"] == [named_edit] and not dispatched.get("auto_model")
    else:
        assert model == "" and inputs["param_blocked"]["model"] == named_edit
        assert out["submitted"] is False and SENT == []


@pytest.mark.asyncio
async def test_declared_exact_default_refuses_route_changing_structure_without_supplier(relay, monkeypatch):
    args = {"skill": "logo-abstract", "prompt": "a minimal mark", "ratio": "1:1",
            "refs": ["shape:source"], "ref_modes": ["canny"]}

    async def no_catalog(*_args, **_kwargs):
        pytest.fail("A structure refusal must precede provider metadata and dispatch")

    monkeypatch.setattr(wavespeed, "catalog", no_catalog)
    model, inputs = canvas.quote_route("generate_image", args, catalog={})
    result = await canvas._relay_run("generate_image", args, "", 20)
    assert model == "" and inputs["param_blocked"] == result
    assert result["submitted"] is False and SENT == []


@pytest.mark.asyncio
async def test_structure_guards_do_not_change_other_ratios_or_base_editing(relay):
    args = {"skill": "logo-abstract", "prompt": "a minimal mark", "refs": ["shape:source"], "ref_modes": ["canny"]}
    model, _ = canvas.quote_route("generate_image", {**args, "ratio": "4:5"}, catalog=FIXTURE)
    assert model == wavespeed.load_config()["features"]["image_edit"]["default"]
    await canvas._relay_run("generate_image", {**args, "ratio": "4:5"}, "", 20)
    [(_, portrait)] = SENT
    assert portrait["ratio"] == "4:5" and portrait["ref_modes"] == ["canny"]
    model, inputs = canvas.quote_route("generate_image", {**args, "ratio": "1:1", "base": "shape:base"}, catalog=FIXTURE)
    assert model == QWEN_EDIT and inputs["size"] == "2048*2048"

@pytest.mark.parametrize(("overrides", "message"), [
    ({"output_format": "svg"}, ""),
    ({"output_format": "gif"}, ""),
    ({"ratio": "4:5"}, ""),
    ({}, "Please render at 1024x1024"),
    ({"skill": "taobao-product"}, ""),
])
def test_exact_default_keeps_special_formats_and_user_canvas_out_of_default_route(overrides, message):
    args = {"skill": "logo-abstract", "ratio": "1:1", "prompt": "symbol", **overrides}
    assert canvas._schema_exact_default_args("generate_image", args, message) is None
