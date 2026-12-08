"""Probe the existing common reference-video contract without provider media or payment."""
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil

import folder_paths
import pytest

from ComfyArt.api import chat_store, reference_video, wavespeed
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, MCP_EXTERNAL
from ComfyArt.bot.plan_quote import canon_key
from ComfyArt.bot.providers import TurnHandle
from test_reference_video_1098 import MODEL_CATALOG, WAN, video_catalog, ws, uncurated  # noqa: F401

ROOT = Path(__file__).resolve().parent
SOURCE_SHA = "cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb"
FILES = {"video": "M21.mp4", "primary": "primary-control.png", "corroborating": "corroborating-control.png"}
SHAPES = {role: f"shape:{role}" for role in FILES}


def view(role):
    return f"/api/view?filename={FILES[role]}&type=input"


def locator(role):
    return f"{FILES[role]} [input]"


@pytest.fixture
def media_case(fresh_user_dir):
    assert os.environ["GATE"] == "1"
    source = Path(os.environ["M21_FROZEN_SOURCE"])
    assert sha256(source.read_bytes()).hexdigest() == SOURCE_SHA
    input_dir = Path(folder_paths.get_input_directory())
    input_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, input_dir / FILES["video"])
    for role in ("primary", "corroborating"):
        shutil.copyfile(ROOT / "fixtures" / FILES[role], input_dir / FILES[role])
    chat = chat_store.create_chat(user="default", project="ordered-style-probe", provider="local-llm")
    chat_store.create_message(chat_id=chat["id"], role="user", blocks=[
        {"type": "video", "url": view("video"), "shape": SHAPES["video"]},
        # Deliberately attach corroborating first. The ordered tool argument controls its role.
        {"type": "image", "url": view("corroborating"), "shape": SHAPES["corroborating"]},
        {"type": "image", "url": view("primary"), "shape": SHAPES["primary"]},
    ])
    args = {"model": WAN, "ratio": "1:1", "duration": 5, "resolution": "720p", "generate_audio": False,
            "reference_videos": [SHAPES["video"]], "reference_images": [SHAPES["primary"], SHAPES["corroborating"]],
            "prompt": "Use <Video 1> for camera and subject motion. Use <Picture 1> as the primary style guide and <Picture 2> to corroborate the flat lines. Silent output."}
    return chat["id"], args


async def test_ordered_mixed_media_contract_exists_and_preserves_image_order(media_case, monkeypatch):
    chat, args = media_case
    prepared = reference_video.prepare(args, MODEL_CATALOG, chat)
    plan = prepared[reference_video.CONTRACT]
    assert plan["model"] == WAN and plan["references"]["reference_videos"] == [SHAPES["video"]]
    assert plan["references"]["reference_images"] == [SHAPES["primary"], SHAPES["corroborating"]]
    assert plan["sources"]["reference_images"] == [view("primary"), view("corroborating")]
    assert plan["sources"]["reference_videos"] == [view("video")]
    reordered = reference_video.prepare({**args, "reference_images": list(reversed(args["reference_images"]))}, MODEL_CATALOG, chat)
    assert reordered[reference_video.CONTRACT]["sources"]["reference_images"] == [view("corroborating"), view("primary")]
    assert canon_key("generate_video", reordered, plan=True) != canon_key("generate_video", prepared, plan=True)

    resolved = []

    async def resolve_fixture(_session, ref):
        resolved.append(ref)
        return "https://reference-fixture.invalid/" + ref.split()[0]

    monkeypatch.setattr(wavespeed, "_media", resolve_fixture)
    schema = wavespeed._schema(MODEL_CATALOG[WAN])
    assert schema["properties"]["reference_images"]["maxItems"] >= 2
    assert schema["properties"]["reference_videos"]["maxItems"] >= 1
    payload = await wavespeed.build_payload(None, schema, {
        "ratio": plan["ratio"], "duration": plan["duration"], "resolution": plan["resolution"],
        "params": {"generate_audio": False}, "prompt": args["prompt"],
        "reference_images": [locator("primary"), locator("corroborating")], "reference_videos": [locator("video")],
    }, WAN)
    reference_video.validate_provider_payload(plan, payload)
    assert resolved == [locator("primary"), locator("corroborating"), locator("video")]
    assert payload["reference_images"] == ["https://reference-fixture.invalid/primary-control.png",
                                            "https://reference-fixture.invalid/corroborating-control.png"]
    assert payload["reference_videos"] == ["https://reference-fixture.invalid/M21.mp4"]
    assert payload["generate_audio"] is False and payload["duration"] == 5 and payload["aspect_ratio"] == "1:1"


async def test_current_wan_profile_fail_closes_mixed_media_before_provider_upload(media_case, ws, video_catalog, monkeypatch):
    chat, args = media_case
    monkeypatch.setitem(ACTIVE_TURNS, chat, _TurnState(TurnHandle(), chat, "mixed-media-probe"))
    prepared = reference_video.prepare(args, MODEL_CATALOG, chat)
    plan = prepared[reference_video.CONTRACT]
    source_only = reference_video.prepare({**args, "reference_images": []}, MODEL_CATALOG, chat)[reference_video.CONTRACT]
    assert source_only["price_cap_usd"] == 1.10 and plan["price_cap_usd"] is None
    assert await wavespeed.quote_detail(WAN, {reference_video.CONTRACT: plan}) == (None, "unpriced", "")

    current = BOT_CHAT_ID.set(chat)
    external = MCP_EXTERNAL.set(False)
    try:
        blocked = await canvas._relay("generate_video")(prepared)
    finally:
        MCP_EXTERNAL.reset(external)
        BOT_CHAT_ID.reset(current)
    assert blocked["submitted"] is False and blocked["fallback_blocked"] is True
    assert "Nothing was submitted or charged" in blocked["error"]

    with pytest.raises(wavespeed.WaveSpeedError, match="Nothing was submitted or charged"):
        await wavespeed.submit({
            "feature": reference_video.FEATURE, "model": WAN, "duration": 5, "resolution": "720p", "ratio": "1:1",
            "params": {"generate_audio": False}, "confirmed": True, "prompt": args["prompt"],
            "reference_videos": [locator("video")], "reference_images": [locator("primary"), locator("corroborating")],
            "_reference_video_holder": "shape:holder", reference_video.CONTRACT: reference_video.sealed(plan, chat),
        })
    assert not ws["quotes"] and not ws["uploads"] and not ws["submits"]


def test_style_anchors_must_be_trusted_typed_uploads(media_case):
    chat, args = media_case
    for forbidden in ([SHAPES["primary"], "shape:unattached"], [SHAPES["primary"], SHAPES["video"]]):
        with pytest.raises(reference_video.ReferenceVideoRefused):
            reference_video.prepare({**args, "reference_images": forbidden}, MODEL_CATALOG, chat)
