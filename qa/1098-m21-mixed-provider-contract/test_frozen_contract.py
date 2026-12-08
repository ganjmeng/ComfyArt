"""Offline contract checks. These probes build payloads and never submit them."""
from decimal import Decimal, ROUND_CEILING
import json
from pathlib import Path

import pytest

from ComfyArt.api import reference_video, wavespeed
from ComfyArt.bot.plan_quote import canon_key

HERE = Path(__file__).resolve().parent
CASE = json.loads((HERE / "CONTRACT.json").read_text())
CATALOG = json.loads((Path(wavespeed.__file__).resolve().parents[1] / "tests" / "fixtures" / "wavespeed_catalog_subset.json").read_text())
WAN = CASE["primary_route"]["id"]
SEEDANCE = "bytedance/seedance-2.5/reference-to-video"
KLING = "kwaivgi/kling-video-o3-std/reference-to-video"
H3 = "wavespeed-ai/minimax-h3/reference-to-video"
VEO = "google/veo3.1-fast/reference-to-video"
MIXED_ARGS = {
    "reference_videos": ["shape:base"], "reference_images": ["shape:primary", "shape:corroborating"],
    "generate_audio": False, "duration": 5, "ratio": "1:1", "resolution": "720p",
}


def test_documented_prices_do_not_mint_mixed_price_authority():
    wan = CASE["primary_route"]
    whole_input = Decimal(CASE["source"]["container_seconds"]).to_integral_value(rounding=ROUND_CEILING)
    billable = whole_input + CASE["scope"]["output_seconds"]
    assert (whole_input, billable) == (6, 11)
    published = wan["published_formula_values"]
    assert Decimal(published["list_usd"]) == billable * Decimal(wan["published_list_rate_usd_per_second"])
    assert Decimal(published["display_usd"]) == billable * Decimal(wan["published_display_rate_usd_per_second"])
    assert wan["authenticated_mixed_price_usd"] is None and wan["operational_mixed_price_cap_usd"] is None
    assert wan["active_mixed_generation_enabled"] is False
    single = CASE["verified_source_only_account_scope"]
    assert (single["reference_video_count"], single["reference_image_count"], single["supplier_upload_count"]) == (1, 0, 1)
    assert single["preflight_public_source_short_price_usd"] == single["actual_final_payload_price_usd"] == single["one_task_billed_usd"] == "0.99"


def test_only_wan_passes_current_reference_schema_then_mixed_price_fails_closed():
    registered = [model["id"] for model in wavespeed.load_config()["features"]["reference_to_video"]["models"]]
    assert WAN in registered and KLING in registered and H3 in registered and VEO in registered
    assert SEEDANCE not in registered
    plan = reference_video.select(MIXED_ARGS, CATALOG)
    assert plan["model"] == WAN and plan["references"]["reference_images"] == MIXED_ARGS["reference_images"]
    assert plan["generate_audio"] is False
    assert reference_video.published_cap(plan, reference_video.pricing_profile(WAN)) is None
    for alternate in (SEEDANCE, KLING, H3, VEO):
        with pytest.raises(reference_video.ReferenceVideoRefused):
            reference_video.select({**MIXED_ARGS, "model": alternate}, CATALOG)
    swapped = {**MIXED_ARGS, "reference_images": list(reversed(MIXED_ARGS["reference_images"]))}
    assert canon_key("generate_video", MIXED_ARGS, plan=True) != canon_key("generate_video", swapped, plan=True)


async def test_kling_documented_fields_map_without_enabling_kling_native_video(monkeypatch):
    calls = []

    async def media(_session, descriptor):
        calls.append(descriptor)
        return f"https://fixture.invalid/{descriptor}"

    monkeypatch.setattr(wavespeed, "_media", media)
    prompt = "Use <<<video_1>>> for motion, <<<image_1>>> for the primary style and <<<image_2>>> as corroboration."
    payload = await wavespeed.build_payload(None, wavespeed._schema(CATALOG[KLING]), {
        "video": "M21.mp4", "images": ["style-1.png", "style-2.png"], "ratio": "1:1", "duration": 5,
        "params": {"sound": False, "keep_original_sound": False}, "prompt": prompt,
    }, KLING)
    assert calls == ["style-1.png", "style-2.png", "M21.mp4"]
    assert payload["images"] == ["https://fixture.invalid/style-1.png", "https://fixture.invalid/style-2.png"]
    assert payload["video"] == "https://fixture.invalid/M21.mp4" and payload["prompt"] == prompt
    assert payload["duration"] == 5 and payload["aspect_ratio"] == "1:1"
    assert payload["sound"] is False and payload["keep_original_sound"] is False
    assert "resolution" not in payload
    profile = next(item for item in CASE["alternatives"] if item["id"] == KLING)
    assert Decimal(profile["published_usd_per_output_second"]) * payload["duration"] == Decimal("0.63")
    assert profile["existing_typed_adapter_eligible"] is False
