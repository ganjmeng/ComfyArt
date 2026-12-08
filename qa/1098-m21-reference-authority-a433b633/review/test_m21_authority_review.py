"""Credential-free evidence for M21 authority edge cases on the exact branch."""
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
import asyncio
import json

import pytest

from ComfyArt.api import chat_store, gen_ledger, reference_video, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot.plan_quote import canon_key
from test_reference_video_1098 import (
    ARGUMENTS, MODEL_CATALOG, WAN, billing_clip, browser_inputs, local_billing_video,
    mixed_style_inputs, video_catalog, ws,
)


def add_loose(chat, status, paths):
    chat_store.create_message(chat_id=chat, role="user", status=status, blocks=[
        {"type": "image", "url": f"/api/view?filename={filename}&type=input", "shape": f"loose:{index}"}
        for index, filename in enumerate(paths)
    ])


def test_queued_alias_replaces_authority_before_planner_delivery(mixed_style_inputs):
    chat, _, _ = mixed_style_inputs
    add_loose(chat, "done", ["secondary.png", "primary.png"])
    request = {**ARGUMENTS, "reference_images": ["loose:1", "loose:0"]}
    before = reference_video.prepare(request, MODEL_CATALOG, chat)
    add_loose(chat, "queued", ["primary.png", "secondary.png"])
    after = reference_video.prepare(request, MODEL_CATALOG, chat)
    a = before[reference_video.CONTRACT]
    b = after[reference_video.CONTRACT]
    assert a["references"]["reference_images"] == b["references"]["reference_images"] == ["loose:1", "loose:0"]
    assert a["sources"]["reference_images"] == list(reversed(b["sources"]["reference_images"]))
    assert canon_key("generate_video", before, plan=True) != canon_key("generate_video", after, plan=True)
    print(json.dumps({"queued_alias_order_flipped": True, "price_cap": b["price_cap_usd"],
                      "delivered": a["sources"]["reference_images"], "queued_used": b["sources"]["reference_images"]}))


async def test_same_path_different_valid_png_matches_old_authority_and_reaches_loopback(ws, mixed_style_inputs, browser_inputs, monkeypatch):
    import folder_paths
    from PIL import Image

    chat, ids, media = mixed_style_inputs
    request = {**ARGUMENTS, "reference_images": ids}
    approved = reference_video.prepare(request, MODEL_CATALOG, chat)
    path = Path(folder_paths.get_input_directory()) / "primary.png"
    before = sha256(path.read_bytes()).hexdigest()
    Image.new("RGB", (256, 256), "#db4542").save(path)
    replaced = sha256(path.read_bytes()).hexdigest()
    assert before != replaced
    current = reference_video.prepare(request, MODEL_CATALOG, chat)
    assert canon_key("generate_video", approved, plan=True) == canon_key("generate_video", current, plan=True)
    actual_uploads = []
    async def observe_upload(session, path, *args, **kwargs):
        actual_uploads.append(sha256(Path(path).read_bytes()).hexdigest())
        return await upload(session, path, *args, **kwargs)

    upload = wavespeed._upload
    monkeypatch.setattr(wavespeed, "_upload", observe_upload)
    contract = reference_video.sealed(approved[reference_video.CONTRACT], chat)
    ws["prices"][WAN] = .99
    inputs = {**browser_inputs, "reference_images": media, reference_video.CONTRACT: contract}
    assert await wavespeed.submit(inputs) == "task1"
    assert actual_uploads[0] == replaced and len(actual_uploads) == 3
    assert len(ws["quotes"]) == len(ws["submits"]) == 1
    print(json.dumps({"same_key": True, "approved_png_sha256": before, "uploaded_png_sha256": replaced,
                      "loopback_only": True, "provider_calls_outside_loopback": 0}))


@pytest.mark.parametrize(("currency", "expected"), [("EUR", None), ("USD", .99), ("", .99), (False, .99), (None, .99)])
async def test_exact_reprice_currency_boundary(monkeypatch, currency, expected):
    class Reply:
        async def __aenter__(self):
            return SimpleNamespace(status=200)
        async def __aexit__(self, *_):
            return False
    async def document(_):
        return {"code": 200, "data": {"discounted_price": .99, "currency": currency}}

    monkeypatch.setattr(wavespeed, "_json", document)
    session = SimpleNamespace(post=lambda *args, **kwargs: Reply())
    amount = await wavespeed._reprice_reference_video(session, WAN, {"duration": 5})
    assert amount == expected
    print(json.dumps({"declared_currency": currency, "accepted_as_usd": amount}))


async def test_provider_task_exists_but_browser_ack_timeout_loses_reconciliation_pointer(ws, browser_inputs, monkeypatch):
    plan = browser_inputs[reference_video.CONTRACT]
    ws["prices"][WAN] = .99
    async def submit_then_lose_ack(*args, **kwargs):
        assert await wavespeed.submit(browser_inputs) == "task1"
        raise asyncio.TimeoutError("simulated browser reply timeout after provider task id")

    monkeypatch.setattr(canvas, "submit_command", submit_then_lose_ack)
    result = await canvas._relay_reference_video("generate_video", {}, 0, plan)
    assert gen_ledger.run("task1")
    assert result["status"] == "unknown" and result["possibly_billed"] and result["fallback_blocked"]
    assert "task_id" not in result and "ids" not in result
    assert len(ws["submits"]) == 1
    print(json.dumps({"durable_provider_task_exists": True, "relay_reconciliation_id": None, "loopback_only": True}))


async def test_d90_lease_loss_during_final_price_does_not_fence_96_provider_post(ws, browser_inputs, monkeypatch):
    import ast
    import logging
    import subprocess

    shared_root = "/workspace/scratch/comfyart-1098-reference-triage/smoke/ComfyArt"
    revision = "d90f0c18a08a6420b9e55803b7e687b6de010cdd"
    shared = subprocess.check_output(
        ["git", "-C", shared_root, "show", f"{revision}:bot/agent_loop.py"], text=True
    )
    class_def = next(node for node in ast.parse(shared).body
                     if isinstance(node, ast.ClassDef) and node.name == "lease_heartbeat")
    surface = ast.Module(body=[*ast.parse("from __future__ import annotations").body, class_def], type_ignores=[])
    scope = {"asyncio": asyncio, "_log": logging.getLogger("authority-probe")}
    exec(compile(ast.fix_missing_locations(surface), f"{revision}:bot/agent_loop.py", "exec"), scope)

    seen_loss = asyncio.Event()
    def failed_renewal(*_args):
        seen_loss.set()
        return False
    context = SimpleNamespace(policy={"lease_s": 1}, store=SimpleNamespace(renew_lease=failed_renewal),
                              heartbeat_s=lambda: .01, run_id="offline-test", lease_owner="lost")
    ws["prices"][WAN] = .99
    reprice = wavespeed._reprice_reference_video
    async def wait_for_loss(*args):
        await asyncio.wait_for(seen_loss.wait(), 2)
        assert ws["submits"] == []
        return await reprice(*args)

    monkeypatch.setattr(wavespeed, "_reprice_reference_video", wait_for_loss)
    async with scope["lease_heartbeat"](context) as heartbeat:
        assert await wavespeed.submit(browser_inputs) == "task1"
        assert heartbeat.lost
    assert gen_ledger.run("task1") and len(ws["submits"]) == 1
    print(json.dumps({"shared_lease_is_lost_before_actual_post": True, "loopback_provider_posts": 1,
                      "shared_heartbeat": revision, "native_checkout": "96f4db4"}))
