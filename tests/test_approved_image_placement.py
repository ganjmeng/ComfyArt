"""Join approved submissions and placements over the actual private command relay."""

import asyncio
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
from urllib.parse import urlencode

import pytest
from server import PromptServer

from conftest import SENT
from ComfyArt.api import bot_turns, chat_store, mcp, mcp_commands, paid_guard, wavespeed
from ComfyArt.api._common import view_path
from ComfyArt.api.mcp_tools._context import APPROVED_IMAGE_ADMISSION
from ComfyArt.bot.providers import TurnHandle
from test_mcp import _open, _rpc
from test_wavespeed import EDIT, T2I, ws  # noqa: F401


@pytest.mark.parametrize("name", ["generate_image", "wait_generation"])
@pytest.mark.parametrize("protected", [True, False], ids=["protected", "ordinary"])
async def test_late_command_guard_accounting_stays_with_its_turn(bot_client, monkeypatch, name, protected):
    project, holder = "p", "shape:late-job"
    chat = chat_store.create_chat(user="default", project=project, provider="local-llm")["id"]
    old_turn = bot_turns._TurnState(TurnHandle(), chat, "original-message")
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat, old_turn)
    submitted = {"ids": [holder], "submitted": True}

    def begin_guard():
        guard = paid_guard.begin_turn(chat, text="Draw one square", provider_text="", lang="en")
        if name == "wait_generation":
            paid_guard.after_call(chat, "generate_image", {"count": 1}, submitted, True)
        return guard

    begin_guard()
    arguments = {"count": 1} if name == "generate_image" else {"ids": [holder]}
    if protected and name == "generate_image":
        arguments["_approved_image"] = mcp_commands.issue_image_admission(chat, project, T2I, 0.04, active=lambda: True)
    if protected and name == "wait_generation":
        arguments["_approved_receipt"] = True
    result = submitted if name == "generate_image" else {"results": [{"id": holder, "status": "failed", "refunded": True}]}
    entered, release = asyncio.Event(), asyncio.Event()

    async def late_reply(_args):
        entered.set()
        await release.wait()
        return result

    monkeypatch.setitem(mcp.TOOLS, name, {**mcp.TOOLS[name], "handler": late_reply})
    request = asyncio.create_task(bot_client.post(
        f"/comfyart/mcp?bot_chat={chat}", json=_rpc("tools/call", {"name": name, "arguments": arguments}),
        headers={mcp.INTERNAL_HEADER: mcp.INTERNAL_TOKEN}))
    try:
        await asyncio.wait_for(entered.wait(), 2)
        old_turn.handle.stop_requested = True
        bot_turns.ACTIVE_TURNS[chat] = bot_turns._TurnState(TurnHandle(), chat, "replacement-message")
        guard = begin_guard()
        original_done = guard.done.copy()
        original_used = sum(guard.used.values())
        release.set()
        response = await asyncio.wait_for(request, 2)
        envelope = (await response.json())["result"]
        assert not envelope["isError"] and json.loads(envelope["content"][0]["text"]) == result
        assert (guard.done == original_done) is protected
        assert sum(guard.used.values()) == (original_used if protected else 1 - original_used)
        assert guard.voided == ({holder} if not protected and name == "wait_generation" else set())
    finally:
        if not request.done():
            request.cancel()
            await asyncio.gather(request, return_exceptions=True)
        paid_guard.end_turn(chat)


@pytest.mark.parametrize("lifecycle", ["current", "stopped", "replaced", "expired", "multiple-outputs"])
async def test_approved_placement_is_bound_to_the_accepted_task_and_turn(bot_client, ws, monkeypatch, lifecycle):
    project, holder = "p", "shape:fixture-job"
    chat = chat_store.create_chat(user="default", project=project, provider="local-llm")["id"]
    turn = bot_turns._TurnState(TurnHandle(), chat, "message-fixture")
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat, turn)
    monkeypatch.setattr(mcp, "mcp_enabled", lambda: True)
    paid_guard.begin_turn(chat, text="Draw one square", provider_text="", lang="en")
    ws["prices"][T2I] = 0.04
    await _open(bot_client, project, "tab-owner")
    monkeypatch.setitem(PromptServer.instance.sockets, "tab-other-owner", object())
    registration = await bot_client.post("/comfyart/mcp_page", json={"client_id": "tab-other-owner", "project": project},
                                         headers={"Comfy-User": "alice"})
    assert registration.status == 200

    rejected_late_wait = False

    async def call_tool(name, arguments, *, private=True, expect_error=False):
        response = await bot_client.post(f"/comfyart/mcp?bot_chat={chat}", json=_rpc("tools/call", {
            "name": name, "arguments": arguments,
        }), headers={mcp.INTERNAL_HEADER: mcp.INTERNAL_TOKEN} if private else {})
        assert response.status == 200
        envelope = (await response.json())["result"]
        assert envelope["isError"] is (expect_error or (name == "wait_generation" and rejected_late_wait)), envelope
        if envelope["isError"]:
            return envelope["content"][0]["text"]
        return json.loads(envelope["content"][0]["text"])

    async def start_command(name, coroutine):
        call = asyncio.create_task(coroutine)
        for _ in range(100):
            commands = [msg for event, msg in SENT if event == mcp_commands.COMMAND_EVENT]
            if commands:
                SENT.clear()
                [command] = commands
                assert command["action"] == name
                return call, command
            if call.done():
                call.result()
                pytest.fail("the tool finished without sending a command")
            await asyncio.sleep(0.01)
        call.cancel()
        await asyncio.gather(call, return_exceptions=True)
        pytest.fail("the tool did not send a browser command")

    async def start_tool(name, arguments, *, private=True):
        return await start_command(name, call_tool(name, arguments, private=private))

    async def reply(command, result, *, user="default", status=200, client=None):
        response = await bot_client.post("/comfyart/mcp_command_result", json={
            "command_id": command["id"], "ok": True, "result": result,
            "client_id": client or command["_sid"], "project": project, "action": command["action"],
        }, headers={"Comfy-User": user})
        assert response.status == status and (await response.json())["ok"] is (status == 200)

    async def start_wait(*, protected=True, wait_holder=holder):
        args = {"ids": [wait_holder], "timeout_s": 1}
        if protected:
            args["_approved_receipt"] = True
        return await start_tool("wait_generation", args, private=protected)

    def receipt():
        return mcp_commands.placed_image_receipt(chat, project, holder, user="default")

    calls = []
    lease_active = True
    try:
        ticket = mcp_commands.issue_image_admission(chat, project, T2I, 0.04, active=lambda: lease_active)
        generation, command = await start_tool("generate_image", {
            "prompt": "Square", "ratio": "1:1", "model": T2I,
            "_approved_image": ticket,
        })
        calls.append(generation)
        assert command["_sid"] == "tab-owner"
        request = {
            "image_command_id": command["id"], "image_holder_id": holder, "inputs": {
                "feature": "text_to_image", "model": T2I, "prompt": "Square", "ratio": "1:1",
            },
        }
        denied = await bot_client.post("/comfyart/wavespeed/run", json=request, headers={"Comfy-User": "alice"})
        assert denied.status == 409 and not ws["submits"]
        response = await bot_client.post("/comfyart/wavespeed/run", json=request)
        assert response.status == 200
        task_id = (await response.json())["prompt_id"]
        accepted = {"ids": [holder], "task_id": task_id, "submitted": True}
        await reply(command, accepted, user="alice", status=403)
        assert not generation.done()
        await reply(command, accepted)
        generated = await generation
        assert generated["ids"] == [holder] and "task_id" not in generated
        accepted_receipt = mcp_commands.accepted_image_receipt(chat, project, holder, user="default")
        assert accepted_receipt.task_id == task_id and accepted_receipt.placement is None
        assert mcp_commands.take_image_admission(chat, project, ticket) is None
        assert receipt() is None

        if lifecycle == "multiple-outputs":
            url = os.environ["WAVESPEED_BASE_URL"] + "/cdn/out.png"
            ws["outputs"] = [url, url]
        history = await bot_client.get(f"/comfyart/wavespeed/history/{task_id[3:]}")
        refs = (await history.json())[task_id]["outputs"]["ws"]["images"]
        assert len(refs) == (2 if lifecycle == "multiple-outputs" else 1)
        ref = refs[0]
        src = "/api/view?" + urlencode({field: ref[field] for field in ("filename", "subfolder", "type")})
        placed = {"shape_id": "shape:placed", "asset_id": "asset:placed", "kind": "image", "src": src}
        result = {"id": holder, "status": "done", "placed": True, "generation_succeeded": True, "delivered": 1,
                  "shapes": [placed["shape_id"]], "urls": [src], "placed_output": placed, "placed_task_id": task_id}

        async def wait_and_report(row, *, protected=True, target=None):
            waiting, ready = await start_wait(protected=protected)
            calls.append(waiting)
            if target:
                assert ready["_sid"] == target
            await reply(ready, {"status": "done", "results": [row]})
            outcome = (await waiting)["results"][0]
            if protected:
                assert outcome["placement_verified"] is False
                assert outcome["shapes"] == outcome["urls"] == []
                assert outcome["placed"] is False and outcome["delivered"] == 0
                assert "placed_output" not in outcome
            else:
                assert outcome["placed_output"] == row["placed_output"]
            assert "placed_task_id" not in outcome

        if lifecycle == "current":
            public = {key: value for key, value in result.items() if key != "placed_task_id"}
            await wait_and_report(public, protected=False)
            await wait_and_report({**result, "placed_task_id": "ws:unrelated-task"})
            await wait_and_report({**result, "delivered": 2})
            other_src = src.replace(ref["filename"], "another-image.png")
            await wait_and_report({**result, "urls": [other_src], "placed_output": {**placed, "src": other_src}})
            await _open(bot_client, project, "other-tab-in-project")
            await wait_and_report(public, protected=False, target="other-tab-in-project")
            assert receipt() is None
            peer = "shape:peer-holder"
            turn.approved_image_receipts[(project, peer)] = mcp_commands.ApprovedImageReceipt(
                "other-tab-in-project", "ws:peer-task")
            for ids in ([holder, "shape:missing"], [holder, peer]):
                error = await call_tool("wait_generation", {"ids": ids, "_approved_receipt": True}, expect_error=True)
                assert "requires the original open browser page" in error
                assert not [msg for event, msg in SENT if event == mcp_commands.COMMAND_EVENT]

        waiting, ready = await start_wait()
        calls.append(waiting)
        assert ready["_sid"] == "tab-owner"
        await reply(ready, {"status": "done", "results": [result]}, user="alice", status=403)
        if lifecycle == "current":
            await reply(ready, {"status": "done", "results": [result]}, client="other-tab-in-project", status=403)
        assert not waiting.done()
        if lifecycle == "stopped":
            turn.handle.stop_requested = True
        elif lifecycle == "replaced":
            bot_turns.ACTIVE_TURNS[chat] = bot_turns._TurnState(TurnHandle(), chat, "new-message")
        elif lifecycle == "expired":
            lease_active = False
        if lifecycle in ("stopped", "replaced", "expired"):
            rejected_late_wait = True
            await reply(ready, {"status": "done", "results": [result]}, status=409)
            assert "no longer active" in await waiting
            assert turn.approved_image_receipts[(project, holder)].placement is None
            assert len(ws["submits"]) == 1
            return
        await reply(ready, {"status": "done", "results": [result]})
        public = (await waiting)["results"][0]
        assert "placed_task_id" not in public
        if lifecycle == "current":
            assert public["placed_output"] == placed and public["placed"] is True
            verified = receipt()
            assert verified.task_id == task_id and verified.placement == mcp_commands.ImagePlacement(
                placed["shape_id"], placed["asset_id"], src, hashlib.sha256(b"PNGDATA").hexdigest())
            alias = {**placed, "shape_id": "shape:later-copy", "asset_id": "asset:later-copy"}
            await wait_and_report({**result, "shapes": [alias["shape_id"]], "placed_output": alias})
            assert receipt() == verified
            assert mcp_commands.placed_image_receipt(chat, "other-project", holder, user="default") is None
            assert mcp_commands.placed_image_receipt(chat, project, holder, user="alice") is None
        else:
            assert public["placement_verified"] is False and public["placed"] is False and not public["shapes"]
            assert receipt() is None and turn.approved_image_receipts[(project, holder)].placement is None
        assert len(ws["submits"]) == 1
        if lifecycle != "current":
            return

        verification, verification_command = await start_command(
            "verify_approved_image_source", mcp_commands.verify_image_placement(
                chat, project, verified.placement, user="default", active=lambda: True))
        calls.append(verification)
        assert verification_command["args"] == {key: placed[key] for key in ("shape_id", "asset_id", "src")}
        await reply(verification_command, {"current": True})
        assert await verification

        upload_bodies = {}
        upload_original = wavespeed._upload

        async def capture_upload(session, path, data=None, name=None):
            url = await upload_original(session, path, data=data, name=name)
            upload_bodies[url] = data
            return url

        monkeypatch.setattr(wavespeed, "_upload", capture_upload)

        async def edit_with_approved_source():
            edit_ticket = mcp_commands.issue_image_admission(
                chat, project, EDIT, 0.04, active=lambda: True,
                placement=replace(verified.placement, client="tab-owner"))
            admission = mcp_commands.take_image_admission(chat, project, edit_ticket)
            token = APPROVED_IMAGE_ADMISSION.set(admission)
            try:
                return await mcp_commands.submit_command("generate_image", {"approved_model": EDIT}, project, chat=chat)
            finally:
                APPROVED_IMAGE_ADMISSION.reset(token)

        async def edit():
            editing, command = await start_command("generate_image", edit_with_approved_source())
            calls.append(editing)
            response = await bot_client.post("/comfyart/wavespeed/run", json={
                "image_command_id": command["id"], "image_holder_id": "shape:edit-holder", "inputs": {
                    "feature": "image_edit", "model": EDIT, "prompt": "Blue square", "images": [src],
                },
            })
            return editing, command, response

        ws["prices"][EDIT] = 0.04
        editing, edit_command, edited = await edit()
        assert edited.status == 200, await edited.json()
        assert edit_command["_sid"] == "tab-owner"
        edited_task = (await edited.json())["prompt_id"]
        await reply(edit_command, {"ids": ["shape:edit-holder"], "task_id": edited_task, "submitted": True})
        assert (await editing)["submitted"]
        consumer_wait, waiting_edit = await start_wait(wait_holder="shape:edit-holder")
        calls.append(consumer_wait)
        assert waiting_edit["_sid"] == "tab-owner"
        running_edit = {"status": "running", "results": [{"id": "shape:edit-holder", "status": "running"}]}
        await reply(waiting_edit, running_edit)
        observed_edit = await consumer_wait
        assert observed_edit["status"] == "running"
        [edit_holder] = observed_edit["results"]
        assert (edit_holder["id"], edit_holder["status"]) == ("shape:edit-holder", "running")
        [uploaded] = ws["submits"][-1][1]["images"]
        assert upload_bodies[uploaded] == b"PNGDATA"

        path = Path(view_path(src))
        path.write_bytes(b"Different image bytes")
        assert not await mcp_commands.verify_image_placement(
            chat, project, verified.placement, user="default", active=lambda: True)
        editing, edit_command, refused = await edit()
        assert refused.status == 409 and (await refused.json())["error"]["kind"] == "approved_source_changed"
        await reply(edit_command, {})
        refusal = await editing
        assert refusal["kind"] == "approved_source_changed" and refusal["submitted"] is False
        assert len(ws["submits"]) == 2 and ws["uploads"] == len(upload_bodies) == 1
        monkeypatch.delitem(PromptServer.instance.sockets, "tab-owner")
        expired_wait = await call_tool("wait_generation", {"ids": ["shape:edit-holder"], "_approved_receipt": True},
                                       expect_error=True)
        assert "requires the original open browser page" in expired_wait
        assert not [msg for event, msg in SENT if event == mcp_commands.COMMAND_EVENT]
    finally:
        for call in calls:
            if not call.done():
                call.cancel()
        await asyncio.gather(*calls, return_exceptions=True)
        paid_guard.end_turn(chat)


@pytest.mark.parametrize("case", ["current", "image-replaced", "missing-url", "ambiguous-url", "different-type",
                                  "empty", "unknown", "mixed", "gone", "stopped", "replaced",
                                  "lost-lease", "changed-receipt", "malformed"])
async def test_internal_canvas_audit_reads_only_the_proven_live_page(bot_client, monkeypatch, case):
    project, original, newer = "audit-project", "audit-original", "audit-newer"
    chat = chat_store.create_chat(user="default", project=project, provider="local-llm")["id"]
    turn = bot_turns._TurnState(TurnHandle(), chat, "audit-message")
    monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat, turn)
    await _open(bot_client, project, original)
    await _open(bot_client, project, newer)
    active = True
    receipts = turn.approved_image_receipts
    primary, other = "shape:verified-image", "shape:peer-image"
    first_holder = (project, "shape:first-holder")

    def receipt(client, shape):
        return mcp_commands.ApprovedImageReceipt(client, f"ws:{shape}", mcp_commands.ImagePlacement(
            shape, f"asset:{shape}", f"/api/view?filename={shape}.png&type=output&subfolder=", "fixture-digest"))

    receipts[first_holder] = receipt(original, primary)
    receipts[(project, "shape:second-holder")] = receipt(newer, other)
    wanted = {primary}
    if case == "unknown":
        wanted = {"shape:ordinary-output"}
    elif case == "mixed":
        wanted.add(other)
    elif case == "gone":
        monkeypatch.delitem(PromptServer.instance.sockets, original)
    waiting = asyncio.create_task(mcp_commands.audit_placed_images(chat, project, receipts, wanted, active=lambda: active))
    try:
        if case in ("unknown", "mixed", "gone"):
            assert await asyncio.wait_for(waiting, 1) == (case != "unknown", None)
            assert not [msg for event, msg in SENT if event == mcp_commands.COMMAND_EVENT]
            return

        for _ in range(100):
            commands = [msg for event, msg in SENT if event == mcp_commands.COMMAND_EVENT]
            if commands:
                break
            await asyncio.sleep(0.01)
        [command] = commands
        assert command["action"] == "get_canvas" and command["args"] == {}
        assert command["_sid"] == original and command["chat"] == chat

        async def reply(client, result, *, user="default"):
            return await bot_client.post("/comfyart/mcp_command_result", json={
                "command_id": command["id"], "action": "get_canvas", "project": project,
                "ok": True, "client_id": client, "result": result,
            }, headers={"Comfy-User": user})

        current = {"id": primary, "type": "image", "url": f"/api/view?type=output&subfolder=&filename={primary}.png"}
        unrelated = {"id": "shape:other-content"}
        shaped = {"shapes": [current, unrelated]}
        assert (await reply(newer, {"shapes": []})).status == 403
        assert (await reply(original, {"shapes": []}, user="alice")).status == 403
        assert not waiting.done()
        if case == "stopped":
            turn.handle.stop_requested = True
        elif case == "replaced":
            monkeypatch.setitem(bot_turns.ACTIVE_TURNS, chat, bot_turns._TurnState(TurnHandle(), chat, "new-message"))
        elif case == "lost-lease":
            active = False
        elif case == "changed-receipt":
            receipts[first_holder] = replace(receipts[first_holder], task_id="ws:other-task")
        elif case == "image-replaced":
            current["url"] = "/api/view?type=input&subfolder=&filename=replacement.png"
        elif case == "missing-url":
            current.pop("url")
        elif case == "ambiguous-url":
            current["url"] += "&filename=replacement.png"
        elif case == "different-type":
            current["type"] = "video"
        elif case == "empty":
            shaped = {"shapes": []}
        elif case == "malformed":
            shaped = {"shapes": [current, {"type": "image"}]}
        mismatches = {"image-replaced", "missing-url", "ambiguous-url", "different-type"}
        accepted = case in {"current", "empty", "malformed"} | mismatches
        response = await reply(original, shaped)
        assert response.status == (200 if accepted else 409)
        expected = None
        if case == "current":
            expected = {primary, unrelated["id"]}
        elif case == "empty":
            expected = set()
        elif case in mismatches:
            expected = {unrelated["id"]}
        assert await asyncio.wait_for(waiting, 1) == (True, expected)
    finally:
        if not waiting.done():
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)
