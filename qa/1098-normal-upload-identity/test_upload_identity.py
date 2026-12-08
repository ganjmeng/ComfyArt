"""Use the actual host upload receipts in the shared quote authorization tests."""

import hashlib
import json
import os
from pathlib import Path
import shutil

import folder_paths
import pytest

from ComfyArt.api import chat_store, reference_video, wavespeed
from ComfyArt.api.bot_turns import ACTIVE_TURNS, _TurnState
from ComfyArt.bot.plan_quote import canon_key
from ComfyArt.bot.providers import TurnHandle
from test_reference_video_1098 import MODEL_CATALOG, WAN, video_catalog, ws  # noqa: F401


@pytest.fixture
def real_upload_bindings(fresh_user_dir, monkeypatch):
    assert os.environ["GATE"] == "1"
    manifest = json.loads(Path(os.environ["UPLOAD_RECEIPT"]).read_text())
    incoming = Path(os.environ["HOST_UPLOAD_DIR"])
    bindings = {key: entry for key, entry in manifest["records"].items() if key != "same-content-repeat"}
    for entry in bindings.values():
        asset = entry["asset"]
        path = Path(asset["subfolder"]) / asset["name"]
        original = incoming / path
        assert hashlib.sha256(original.read_bytes()).hexdigest() == entry["content_sha256"]
        staged = Path(folder_paths.get_input_directory()) / path
        staged.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, staged)

    chat = chat_store.create_chat(user="default", project="ordinary-media-reimport", provider="local-llm")
    chat_store.create_message(chat_id=chat["id"], role="user", blocks=[
        {"type": entry["type"], "url": entry["view"], "shape": "shape:" + key}
        for key, entry in bindings.items()
    ])
    monkeypatch.setitem(ACTIVE_TURNS, chat["id"], _TurnState(TurnHandle(), chat["id"], "upload-identity-audit"))
    return chat["id"], bindings


def _arguments(*, video="frozen-original", styles=()):
    return {"skill": "anim-2d", "model": WAN, "reference_videos": ["shape:" + video],
            "reference_images": ["shape:" + ref for ref in styles], "generate_audio": False,
            "ratio": "1:1", "duration": 5, "resolution": "720p", "prompt": "Use the fixed references."}


def _locator(binding):
    asset = binding["asset"]
    return f"{asset['subfolder']}/{asset['name']} [{asset['type']}]"


def _browser_request(plan, video, styles):
    return {"feature": reference_video.FEATURE, "model": WAN, "ratio": "1:1", "duration": 5,
            "resolution": "720p", "confirmed": True, "params": {"generate_audio": False},
            "reference_videos": [_locator(video)], "reference_images": [_locator(image) for image in styles],
            "prompt": "Use the fixed references.", "_reference_video_holder": "shape:probe",
            reference_video.CONTRACT: plan}


async def test_same_name_reimport_requires_a_new_canonical_approval(real_upload_bindings, ws, video_catalog):
    chat, refs = real_upload_bindings
    first = reference_video.prepare(_arguments(), MODEL_CATALOG, chat)
    changed = reference_video.prepare(_arguments(video="same-name-alternate"), MODEL_CATALOG, chat)
    assert canon_key("generate_video", first, plan=True) != canon_key("generate_video", changed, plan=True)
    pinned = reference_video.sealed(first[reference_video.CONTRACT], chat)
    original = _browser_request(pinned, refs["frozen-original"], [])
    # Validate the original permitted binding without preparing any provider media.
    reference_video.validate_provider_inputs(original, wavespeed._schema(MODEL_CATALOG[WAN]), WAN)
    new_path = _browser_request(pinned, refs["same-name-alternate"], [])
    with pytest.raises(wavespeed.WaveSpeedError, match="Nothing was submitted or charged"):
        await wavespeed.submit(new_path)
    assert not ws["uploads"] and not ws["quotes"] and not ws["submits"]


async def test_two_same_name_images_are_distinct_and_mixed_stays_disabled(real_upload_bindings, ws, video_catalog):
    chat, refs = real_upload_bindings
    roles = ("primary", "corroborating")
    first = reference_video.prepare(_arguments(styles=roles), MODEL_CATALOG, chat)
    changed = reference_video.prepare(_arguments(styles=tuple(reversed(roles))), MODEL_CATALOG, chat)
    assert canon_key("generate_video", first, plan=True) != canon_key("generate_video", changed, plan=True)
    plan = first[reference_video.CONTRACT]
    assert plan["sources"]["reference_images"] == [refs[role]["view"] for role in roles]
    assert plan["price_cap_usd"] is None
    assert await wavespeed.quote_detail(WAN, {reference_video.CONTRACT: plan}) == (None, "unpriced", "")
    pinned = reference_video.sealed(plan, chat)
    with pytest.raises(wavespeed.WaveSpeedError, match="Nothing was submitted or charged"):
        await wavespeed.submit(_browser_request(pinned, refs["frozen-original"], [refs[role] for role in roles]))
    assert not ws["uploads"] and not ws["quotes"] and not ws["submits"]
