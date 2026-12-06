"""Local portrait source and crop intake. Run from the exact ComfyArt checkout."""
import asyncio
import json
import runpy
import socket
import subprocess
from pathlib import Path
from unittest.mock import patch


def deny_network(*_args, **_kwargs):
    raise AssertionError("portrait source intake forbids sockets")


socket.socket.connect = socket.socket.connect_ex = socket.getaddrinfo = deny_network
runpy.run_path("tests/conftest.py")
from ComfyArt.api import chat_store, mcp, paid_guard, portrait_studio as portrait, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import BOT_CHAT_ID, GUARD_CHAT_ID, PROJECT
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.providers import TurnRequest

PROJECT_ID = "portrait-project"
BRIEF = "帮我用这张照片做一张半身专业形象照。"
REFS = {
    "shape:source-person": "/api/view?filename=source-person.png&type=input",
    "shape:other-existing-person": "/api/view?filename=other-person.png&type=input",
}
FIXTURE = json.loads(Path("tests/fixtures/wavespeed_catalog_subset.json").read_text())


async def catalog(*_args, **_options):
    return FIXTURE


async def inspect(body):
    chat = chat_store.create_chat(user="default", project=PROJECT_ID, provider="local-llm")
    chat_id = chat["id"]
    chat_store.create_message(chat_id=chat_id, role="user", blocks=[
        {"type": "skill", "name": portrait.SKILL},
        {"type": "image", "shape": "shape:source-person", "url": REFS["shape:source-person"]},
        {"type": "text", "text": BRIEF},
    ])
    chat_store.create_message(chat_id=chat_id, role="assistant", blocks=[
        {"type": "ask", "status": "answered", "ask_id": "portrait-scope",
         "questions": portrait.card_spec("zh")["questions"], "answers": {
             portrait.PS_SHOTS: {"selected": ["C"]},
             portrait.PS_OUTFIT: {"selected": ["A"]},
             portrait.PS_SCENE: {"selected": ["A"]},
         }},
    ])
    paid_guard.begin_turn(chat_id, text=BRIEF, provider_text="")
    browser_relays = []
    prices = []

    async def submit(action, args, project, timeout, chat=""):
        assert (action, project, chat) == ("generate_image", PROJECT_ID, chat_id)
        assert all(ref in REFS for ref in args["refs"]), "browser fixture only accepts the two existing image shapes"
        browser_relays.append({
            "refs": args["refs"],
            "crop": next(line for line in args["prompt"].splitlines() if line.startswith("Shot size:")),
            "model": args.get("edit_model"),
        })
        return {"ids": ["shape:mock-holder"], "submitted": True, "model": args.get("edit_model")}

    async def approve(_label):
        return None

    async def price(model, inputs):
        prices.append({"model": model, "image_refs": len(inputs.get("images") or [])})
        return 0.05, "quote", "local fixture"

    args = {"skill": portrait.SKILL, "prompt": "Portrait for the same person", "count": 1, **body}
    try:
        # Quote preparation and pricing on the regular Local path have no ambient MCP turn scope.
        assert BOT_CHAT_ID.get() == GUARD_CHAT_ID.get() == ""
        provider = LocalLlmProvider(base_url=lambda: "http://127.0.0.1/v1")
        turn = TurnRequest(chat_id=chat_id, user_text=BRIEF, lang="zh", model="fixture")
        steps = provider._prepared_plan_steps([{"tool": "generate_image", "arguments": args}], turn, None)
        with patch.object(provider, "_price_one", price), patch.object(wavespeed, "cached_models", lambda: FIXTURE):
            local_quote = await provider._quote_steps(steps, "zh", active_skill=portrait.SKILL)

        # Request-scoped side: actual Canvas quote route, actual MCP tool, actual relay transformations.
        bot, guard, project = BOT_CHAT_ID.set(chat_id), GUARD_CHAT_ID.set(chat_id), PROJECT.set(PROJECT_ID)
        try:
            with patch.object(wavespeed, "catalog", catalog), patch.object(canvas, "maybe_ask_run_approval", approve), patch.object(canvas, "submit_command", submit):
                quote_model, quote = canvas.quote_route("generate_image", args, catalog=FIXTURE)
                answer = await mcp._tools_call({"name": "generate_image", "arguments": args})
                payload = json.loads(answer["content"][0]["text"])
        finally:
            PROJECT.reset(project)
            GUARD_CHAT_ID.reset(guard)
            BOT_CHAT_ID.reset(bot)
        return {
            "local_price_requests": prices,
            "local_has_quote_card": bool(local_quote and local_quote.ask),
            "chat_bound_quote_model": quote_model,
            "chat_bound_quote_refusal": (quote.get("param_blocked") or {}).get("kind"),
            "tool_refusal": payload.get("kind"),
            "browser_relays": browser_relays,
        }
    finally:
        paid_guard.TURNS.pop(chat_id, None)
        portrait._LOCKS.pop(chat_id, None)


async def main():
    cases = [
        ("right", {"refs": ["shape:source-person"], "ref_modes": ["content"], "shot": "half"}),
        ("wrong_existing_shape", {"refs": ["shape:other-existing-person"], "ref_modes": ["content"], "shot": "half"}),
        ("missing_ref", {"shot": "half"}),
        ("crop_outside_answered_half_only", {"refs": ["shape:source-person"], "ref_modes": ["content"], "shot": "full"}),
    ]
    results = {label: await inspect(args) for label, args in cases}
    assert results["right"]["browser_relays"][0]["refs"] == ["shape:source-person"], results
    assert results["wrong_existing_shape"]["browser_relays"][0]["refs"] == ["shape:other-existing-person"], results
    assert results["missing_ref"]["tool_refusal"] == "missingSkillParams" and not results["missing_ref"]["browser_relays"], results
    assert "full body" in results["crop_outside_answered_half_only"]["browser_relays"][0]["crop"], results
    pins = dict(zip(("source", "tree", "dist"), subprocess.check_output(
        ["git", "rev-parse", "HEAD", "HEAD^{tree}", "HEAD:dist"], text=True).splitlines()))
    assert pins["source"] == "e469dd63d826d86c780f192f4fca0a41c4071f64", pins
    print(json.dumps({"pins": pins, "fixture": "existing role C (half only), two valid synthetic canvas IDs",
                      "network": "denied", "supplier_spend": 0, "cases": results}, ensure_ascii=False, indent=2))


asyncio.run(main())
