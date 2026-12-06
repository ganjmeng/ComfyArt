"""Exercise the actual command bus handlers in memory, without HTTP sockets."""
import asyncio
import json
import socket
from types import SimpleNamespace


def deny_network(*_args, **_kwargs):
    raise AssertionError("Network is disabled for this probe.")


socket.socket.connect = deny_network
socket.socket.connect_ex = deny_network

import conftest
from server import PromptServer
from ComfyArt.api import mcp_commands as bus
from ComfyArt.api.mcp_tools._context import APPROVED_IMAGE_MAX_USD, APPROVED_IMAGE_MODEL


async def main():
    sent = asyncio.Queue()
    client, project = "fixture-client", "fixture-project"
    PromptServer.instance.sockets = {client: object()}
    PromptServer.instance.send_sync = lambda _event, payload, cid: sent.put_nowait((payload, cid))
    bus._pages[client] = project

    async def reply(command, result, **overrides):
        async def body():
            return {"command_id": command["id"], "client_id": client, "project": project,
                    "action": command["action"], "ok": True, "result": result, **overrides}

        response = await bus.post_command_result(SimpleNamespace(json=body))
        return response.status, json.loads(response.body)["ok"]

    holder = "shape:fixture-holder"
    model_token = APPROVED_IMAGE_MODEL.set("fixture/image")
    cap_token = APPROVED_IMAGE_MAX_USD.set(0.0)
    try:
        pending = asyncio.create_task(bus.submit_command("generate_image", {}, project, timeout=0.1))
        command, recipient = await sent.get()
        assert recipient == client
        approval = bus.claim_image_submission(command["id"], holder)
        assert approval is not None and approval.max_usd == 0
        assert bus.claim_image_submission(command["id"], "shape:parallel") is None
        bus._pages[client] = "different-project"
        assert bus.handoff_image_submission(approval) is False
        stale_receipt = await reply(command, {"ids": [holder], "task_id": "ws:example", "submitted": True})
        assert stale_receipt == (403, False)
        stopped = await pending
        assert stopped["submitted"] is stopped["charged"] is False
        assert command["id"] not in bus._pending and command["id"] not in bus._receipt_origins
        print(json.dumps({"image": "changed project before handoff", "receipt": stale_receipt,
                          "submitted": stopped["submitted"], "charged": stopped["charged"]}))
    finally:
        APPROVED_IMAGE_MODEL.reset(model_token)
        APPROVED_IMAGE_MAX_USD.reset(cap_token)

    bus._pages[client] = project
    pending = asyncio.create_task(bus.submit_command("wait_generation", {
        "_approved_receipt": True, "ids": [holder]}, project, timeout=0.25))
    command, _ = await sent.get()
    assert command["id"] not in bus._image_submissions
    wrong_holder = await reply(command, {"results": [{"id": "shape:other", "billing_status": "refunded"}]})
    assert wrong_holder == (403, False) and not pending.done()
    correct_holder = await reply(command, {"results": [{"id": holder, "billing_status": "refunded"}]})
    assert correct_holder == (200, True)
    assert (await pending)["results"] == [{"id": holder, "billing_status": "refunded"}]
    duplicate = await reply(command, {"results": [{"id": holder, "billing_status": "refunded"}]})
    assert duplicate == (200, False)
    print(json.dumps({"wait": "only exact requested holder accepted", "wrong": wrong_holder,
                      "correct": correct_holder, "duplicate": duplicate}))

    pending = asyncio.create_task(bus.submit_command("animate_image", {
        "_approved_source": {"shape_id": holder}}, project, timeout=0.25))
    command, _ = await sent.get()
    assert command["id"] not in bus._image_submissions
    wrong = await reply(command, {"ids": ["shape:animation"]}, action="generate_image")
    right = await reply(command, {"ids": ["shape:animation"]})
    assert wrong == (403, False) and right == (200, True)
    assert (await pending)["ids"] == ["shape:animation"]
    print(json.dumps({"animation": "protected without an image submission", "wrong": wrong, "correct": right}))


asyncio.run(main())
