"""Keep a selected and verified board in its browser through approved submission."""

import asyncio
import folder_paths
from hashlib import sha256
from pathlib import Path

import pytest

from conftest import SENT
from ComfyArt.api import mcp_commands
from ComfyArt.api.mcp_tools._context import APPROVED_IMAGE_ADMISSION
from ComfyArt.bot import generated_choice
from ComfyArt.bot.local_llm import LocalLlmProvider
from test_generated_choice_1100 import _offer, _placement, _rows, _run
from test_mcp import _open
from test_wavespeed import EDIT, ws  # noqa: F401


@pytest.mark.parametrize("case", ["stored", "producer-row", "legacy-fallback", "lost-after-verification",
                                  "moved-after-admission", "moved-before-price"])
async def test_verified_board_dispatch_stays_in_the_verified_page(bot_client, ws, monkeypatch, case):
    project, producer, later = "chosen-project", "producer-page", "later-page"
    run, turn, handle, _ = await _run(bot_client, monkeypatch, project=project)
    chat = turn.chat_id
    assert generated_choice.configure(run, "fixture-approval", _rows("a"))
    source = {**_placement("A"), "digest": sha256(b"PNGDATA").hexdigest()}
    image = Path(folder_paths.get_output_directory()) / "fixture" / "A.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"PNGDATA")
    if case not in ("producer-row", "legacy-fallback"):
        source["client_id"] = producer
    assert generated_choice.record_placement(run, "fixture-approval", "a", **source)
    wait, _ask, endpoint = await _offer(run, turn, handle)
    selected = await bot_client.post(endpoint, json={"selected": ["A"]})
    assert selected.status == 202
    answer = await wait
    assert "client_id" not in answer["source"]
    if case == "producer-row":
        run.confirmed_image_rows = [{"choice_role": "producer", "choice_holder": source["holder_id"],
                                     "choice_task": source["task_id"], "choice_client": producer}]
    else:
        run.confirmed_image_rows = [{"choice_role": "consumer"}]
    assert generated_choice.restore(run.store.get_run(run.run_id)["state"]["generated_choice"]) == run.generated_choice

    await _open(bot_client, project, producer)
    await _open(bot_client, project, later)
    destination = later if case == "legacy-fallback" else producer

    async def command(action, call):
        for _ in range(100):
            for i, (event, payload) in enumerate(SENT):
                if event == mcp_commands.COMMAND_EVENT and payload["action"] == action:
                    SENT.pop(i)
                    return payload
            if call.done():
                pytest.fail(f"No {action} command: {call.result()}")
            await asyncio.sleep(0.01)
        pytest.fail(f"No {action} command")

    async def reply(sent, result):
        response = await bot_client.post("/comfyart/mcp_command_result", json={
            "command_id": sent["id"], "client_id": sent["_sid"], "project": project,
            "action": sent["action"], "ok": True, "result": result,
        })
        assert response.status == 200 and (await response.json())["ok"]

    provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1:1")
    verifying = asyncio.create_task(provider._verify_chosen_image(run, turn, handle))
    try:
        verification = await command("verify_approved_image_source", verifying)
        assert verification["_sid"] == destination
        assert verification["args"] == {key: source[key] for key in ("shape_id", "asset_id", "src")}
        await reply(verification, {"current": True})
        placement = await verifying
        assert placement and placement.client == destination
    finally:
        if not verifying.done():
            verifying.cancel()
            await asyncio.gather(verifying, return_exceptions=True)

    # A third valid owner page opening after verification must not become the approved destination.
    await _open(bot_client, project, "newest-page")
    if case == "lost-after-verification":
        await _open(bot_client, "other-project", destination)
        with pytest.raises(ValueError):
            mcp_commands.issue_image_admission(chat, project, EDIT, 0.04, active=run.owns_lease, placement=placement)
        assert not ws["quotes"] and not ws["submits"]
        assert not any(event == mcp_commands.COMMAND_EVENT for event, _ in SENT)
        return

    ticket = mcp_commands.issue_image_admission(chat, project, EDIT, 0.04, active=run.owns_lease, placement=placement)
    admission = mcp_commands.take_image_admission(chat, project, ticket)
    assert admission is not None

    async def generate():
        token = APPROVED_IMAGE_ADMISSION.set(admission)
        try:
            return await mcp_commands.submit_command("generate_image", {"approved_model": EDIT}, project, chat=chat)
        finally:
            APPROVED_IMAGE_ADMISSION.reset(token)

    if case == "moved-after-admission":
        await _open(bot_client, "other-project", destination)
        result = await generate()
        assert result["kind"] == "approved_source_changed" and result["submitted"] is False
        assert not ws["quotes"] and not ws["submits"]
        assert not any(event == mcp_commands.COMMAND_EVENT for event, _ in SENT)
        return

    ws["prices"][EDIT] = 0.04
    generating = asyncio.create_task(generate())
    try:
        dispatched = await command("generate_image", generating)
        assert dispatched["_sid"] == destination
        if case == "moved-before-price":
            await _open(bot_client, "other-project", destination)
        response = await bot_client.post("/comfyart/wavespeed/run", json={
            "image_command_id": dispatched["id"], "image_holder_id": "shape:final-holder", "inputs": {
                "feature": "image_edit", "model": EDIT, "images": [source["src"]], "prompt": "Fixture final",
            },
        })
        if case == "moved-before-price":
            assert response.status == 409 and not ws["quotes"] and not ws["submits"]
            return
        assert response.status == 200, await response.text()
        task = (await response.json())["prompt_id"]
        await reply(dispatched, {"ids": ["shape:final-holder"], "submitted": True, "task_id": task})
        assert (await generating)["submitted"] is True
        assert len(ws["submits"]) == ws["uploads"] == 1
    finally:
        if not generating.done():
            generating.cancel()
            await asyncio.gather(generating, return_exceptions=True)
