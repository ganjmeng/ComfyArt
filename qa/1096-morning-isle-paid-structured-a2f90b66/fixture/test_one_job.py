"""Add a strict supplier fence to the existing frozen native board replay."""

from hashlib import sha256
import json
import os
from pathlib import Path

import pytest
from PIL import Image
from playwright.async_api import Locator

import test_banner_replay as replay
import case_fixture
from board_prompt_overlay import checked_board_prompt
from one_image_fence import OneImageFence, read_official_quote
from test_banner_replay import app_url, local_agent, mock_ws as frozen_mock_ws, ws_forward  # noqa: F401


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    scenario = json.loads(Path(os.environ["IMAGE_DRY_SCENARIO"]).read_text())
    original_path = os.environ.get("BOARD_ORIGINAL_FILE")
    assert bool(original_path) == ("original_sha256" in scenario)
    if original_path:
        source = Path(original_path)
        original = source.read_bytes()
        assert sha256(original).hexdigest() == scenario["original_sha256"]
        with Image.open(source) as checked:
            assert checked.format == "PNG" and list(checked.size) == scenario["pixels"]
            checked.verify()
        monkeypatch.setattr(replay, "BOARD_PIXELS", tuple(scenario["pixels"]))
        synthetic_output = replay.output_image

        def archived_board(size, index):
            if index == 0:
                assert list(size) == scenario["pixels"]
                return original
            return synthetic_output(size, index)

        monkeypatch.setattr(replay, "output_image", archived_board)
    async for state in frozen_mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        yield state


async def test_one_job_stops_at_unselected_direction(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    out = Path(os.environ["BANNER_ARTIFACTS"])
    scenario_file = Path(os.environ["IMAGE_DRY_SCENARIO"])
    scenario = json.loads(scenario_file.read_text())
    assert os.environ["BANNER_MODE"] == "frozen"
    plan = os.environ.get("BOARD_PROMPT_PLAN")
    marker = out / f"{scenario['scenario']}.{scenario['prompt_sha256']}.json" if plan else None
    prompt = checked_board_prompt(scenario_file, plan, marker, case_fixture.BOARD)
    monkeypatch.setitem(case_fixture.BOARD, "prompt", prompt)
    delay = int(os.environ.get("BOARD_RESULT_DELAY_SECONDS", "0"))
    assert delay == 0 or 100 < delay < 145
    official_path = os.environ.get("BOARD_OFFICIAL_QUOTE_RECEIPT")
    official_quote = read_official_quote(official_path, scenario) if official_path else None
    if official_quote:
        mock_ws["price"][scenario["model"]] = float(official_quote["amount_usd"])
    fence = OneImageFence(monkeypatch, out, scenario, official_quote, delay_seconds=delay, marker_path=marker)
    if delay:
        native_wait_for = Locator.wait_for

        async def wait_for(locator, *, timeout=None, **kwargs):
            if timeout == 30_000:
                timeout = (delay + 22) * 1000
            return await native_wait_for(locator, timeout=timeout, **kwargs)

        monkeypatch.setattr(Locator, "wait_for", wait_for)
    try:
        await replay.test_frozen_morning_isle(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
    finally:
        if delay:
            trace = {"delay_seconds": delay, "lease_ttl_seconds": 60, "audit": fence.audit,
                     "supplier_posts": len(mock_ws["submits"]), "supplier_uploads": len(mock_ws["uploads"]),
                     "supplier_original": fence.original}
            (out / "delayed-observation.json").write_text(json.dumps(trace, indent=2, ensure_ascii=False) + "\n")
    evidence = json.loads((out / "evidence.json").read_text())
    [head, tree, dist] = evidence["pins"]
    assert {"head": head, "tree": tree, "dist": dist} == scenario["pins"]
    assert evidence["exact_send"]["refs"] == []
    assert sha256(evidence["exact_send"]["text"].encode()).hexdigest() == scenario["brief_sha256"]
    assert evidence["intake_answers"]["answers"] == scenario["intake_answers"]
    assert evidence["provider"]["uploads"] == {} and len(evidence["provider"]["submits"]) == 1
    [native_start] = evidence["starts"]
    assert native_start["status"] == 202 and native_start["path"].endswith(f"/{fence.confirmation}/answer")
    assert len(evidence["confirmations"]) == 1 and len(evidence["provider"]["quotes"]) == 1
    assert evidence["stopped_at"] == "direction" and evidence["direction"]["preselected"] == []
    direction_ids = [label.split()[0] for label in evidence["direction"]["labels"]]
    assert direction_ids == scenario["direction_ids"]
    [board] = evidence["native_artifacts"]
    assert board["sha256"] == fence.original["sha256"] and board["pixels"] == fence.original["pixels"]
    if "original_sha256" in scenario:
        assert board["sha256"] == scenario["original_sha256"]
    if delay:
        [completed] = [row for row in fence.audit if row["event"] == "result_wait_completed"]
        assert completed["seconds_waited"] >= delay
        assert any(row["event"] == "lease_renewal" and row["held"] and row["seconds_since_result_wait"] >= 60
                   for row in fence.audit), "No successful lease renewal after the original 60 second TTL"

    # Reopening a previously dispatched attempt cannot dispatch another task.
    marker_bytes = fence.marker.read_bytes()
    with pytest.raises(FileExistsError):
        fence.reserve()
    assert fence.marker.read_bytes() == marker_bytes and len(mock_ws["submits"]) == 1
    receipt = {"mode": "loopback_only", "scenario": scenario["scenario"], "pins": scenario["pins"],
               "model": scenario["model"], "tier": scenario["tier"], "native_start_status": 202,
               "supplier_posts": 1, "supplier_uploads": 0, "price_requests": 1, "payable_amount_usd": None,
               "official_quote": official_quote, "fresh_official_quote_required_for_live": True, "real_spend_usd": 0,
               "direction": {"ids": direction_ids, "selected": []}, "second_quote": False,
               "supplier_original": fence.original, "canvas_sha256": board["sha256"],
               "artifact_origin": "archived_paid_original" if "original_sha256" in scenario else "synthetic_fixture",
               "source_count": 0, "raw_url_input_count": 0, "literal_hash_input_count": 0,
               "marker_sha256": sha256(marker_bytes).hexdigest(), "duplicate_reservation_blocked": True,
               "audit": fence.audit}
    (out / "one-image-receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")
