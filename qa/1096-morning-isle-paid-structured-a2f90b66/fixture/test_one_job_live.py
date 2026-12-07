"""Guarded live execution entry. The dry runner does not collect this file."""

from decimal import Decimal
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from xml.etree import ElementTree

from PIL import Image
from playwright.async_api import Locator

from board_prompt_overlay import checked_board_prompt
import case_fixture
import test_banner_replay as replay
from one_image_fence import read_official_quote
from one_image_live_fence import OneImageLiveFence
from test_banner_replay import app_url, local_agent, mock_ws, ws_forward  # noqa: F401
from ComfyArt.api import gen_ledger
from ComfyArt.api.providers import ensure_run_store


def read_delayed_proof(directory, scenario):
    receipt = json.loads((directory / "one-image-receipt.json").read_text())
    trace = json.loads((directory / "delayed-observation.json").read_text())
    [suite] = ElementTree.parse(directory / "browser.xml").getroot().findall("testsuite")
    assert suite.get("tests") == "1" and all(suite.get(k) == "0" for k in ("failures", "errors", "skipped"))
    assert receipt["mode"] == "loopback_only" and receipt["pins"] == scenario["pins"]
    assert receipt["tier"] == scenario["tier"] and receipt["model"] == scenario["model"]
    assert receipt["real_spend_usd"] == 0 and receipt["supplier_uploads"] == 0
    assert receipt["supplier_posts"] == 1 and receipt["native_start_status"] == 202 and not receipt["second_quote"]
    assert receipt["direction"] == {"ids": scenario["direction_ids"], "selected": []}
    assert receipt["canvas_sha256"] == receipt["supplier_original"]["sha256"] == trace["supplier_original"]["sha256"]
    [completed] = [row for row in trace["audit"] if row["event"] == "result_wait_completed"]
    ttl = trace["lease_ttl_seconds"]
    assert completed["seconds_waited"] > max(100, ttl)
    assert any(row["event"] == "lease_renewal" and row["held"] and row["seconds_since_result_wait"] >= ttl
               for row in trace["audit"])


def sanitized_screenshots(source, output):
    for name in ("01-intake-selected.png", "02-quote-1.png", "03-direction-card.png",
                 "03-board-direction-pending.png", "diagnostic.png"):
        path = source / name
        if path.is_file():
            with Image.open(path) as image:
                if image.size == (1440, 900):
                    image = image.crop((0, 44, image.width, image.height))
                image.save(output / name, optimize=True)


async def test_live_one_job_stops_at_unselected_direction(app_url, mock_ws, local_agent, ws_forward, monkeypatch):
    assert os.environ["BOARD_LIVE_APPROVED"] == "yes" and os.environ["BANNER_MODE"] == "frozen"
    out = Path(os.environ["BOARD_LIVE_OUT"])
    private = Path(os.environ["BANNER_ARTIFACTS"])
    scenario_file = Path(os.environ["IMAGE_DRY_SCENARIO"])
    scenario = json.loads(scenario_file.read_text())
    pins = subprocess.check_output(["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()
    assert dict(zip(("head", "tree", "dist"), pins, strict=True)) == scenario["pins"]
    read_delayed_proof(Path(os.environ["BOARD_LIVE_DELAYED_PROOF"]), scenario)
    prompt = checked_board_prompt(scenario_file, os.environ.get("BOARD_PROMPT_PLAN"),
                                  os.environ["BOARD_LIVE_ATTEMPT"], case_fixture.BOARD)
    monkeypatch.setitem(case_fixture.BOARD, "prompt", prompt)
    official = read_official_quote(os.environ["BOARD_OFFICIAL_QUOTE_RECEIPT"], scenario)
    fence = OneImageLiveFence(monkeypatch, out, scenario, official, mock_ws,
                              auth_file=os.environ["BOARD_AUTH_FILE"], marker=os.environ["BOARD_LIVE_ATTEMPT"],
                              maximum=Decimal(os.environ["BOARD_LIVE_MAX_USD"]), proxy=os.environ.get("HTTPS_PROXY") or None)
    fence.opening = await fence.balance()
    assert fence.opening >= fence.amount

    native_click, native_wait_for = Locator.click, Locator.wait_for

    async def click(locator, **kwargs):
        if "chat-inline-confirm-ok" in str(locator):
            assert not fence.release
            await fence.wait_for_release()
        return await native_click(locator, **kwargs)

    async def wait_for(locator, *, timeout=None, **kwargs):
        return await native_wait_for(locator, timeout=165_000 if timeout == 30_000 else timeout, **kwargs)

    monkeypatch.setattr(Locator, "click", click)
    monkeypatch.setattr(Locator, "wait_for", wait_for)
    try:
        await replay.test_frozen_morning_isle(app_url, mock_ws, local_agent, ws_forward, monkeypatch)
    finally:
        sanitized_screenshots(private, out)

    evidence = json.loads((private / "evidence.json").read_text())
    assert evidence["exact_send"]["refs"] == []
    assert sha256(evidence["exact_send"]["text"].encode()).hexdigest() == scenario["brief_sha256"]
    assert evidence["intake_answers"]["answers"] == scenario["intake_answers"]
    assert len(evidence["confirmations"]) == len(evidence["provider"]["submits"]) == 1
    assert evidence["provider"]["uploads"] == {} and fence.price_count == 2
    [start] = evidence["starts"]
    assert start["status"] == 202 and start["path"].endswith(f"/{fence.confirmation}/answer")
    assert evidence["stopped_at"] == "direction" and evidence["direction"]["preselected"] == []
    direction_ids = [label.split()[0] for label in evidence["direction"]["labels"]]
    assert direction_ids == scenario["direction_ids"]
    [board] = evidence["native_artifacts"]
    assert board["sha256"] == fence.original["sha256"] and board["pixels"] == fence.original["pixels"]
    ledger = gen_ledger.run(fence.task)
    usages = ensure_run_store().list_usage_events(run_id=f"ws:{fence.task}")
    [usage] = [row for row in usages if row["kind"] == "paid_call"]
    assert ledger["status"] == "completed" and Decimal(str(ledger["quoted_usd"])) == fence.amount
    assert usage["status"] == "done" and Decimal(str(usage["amount_usd"])) == fence.amount
    delta = fence.opening - await fence.balance()
    assert abs(delta - fence.amount) <= Decimal("0.0001")
    receipt = {"verified": True, "pins": scenario["pins"], "role": scenario["role"], "model": scenario["model"],
               "tier": scenario["tier"], "task": fence.task, "approved_ask": fence.confirmation,
               "native_start_http": 202, "supplier_submits": 1, "supplier_uploads": 0,
               "source_count": 0, "raw_url_input_count": 0, "literal_hash_input_count": 0,
               "official_quote_sha256": official["sha256"], "prompt_sha256": scenario["prompt_sha256"],
               "price_checks": fence.price_count, "payable_amount_usd": str(fence.amount),
               "usage_usd": str(usage["amount_usd"]), "wallet_delta_usd": str(delta),
               "original": fence.original, "canvas_sha256": board["sha256"],
               "direction_ids": direction_ids, "selected_direction_ids": [], "second_quote": False}
    (out / "live-receipt.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")
