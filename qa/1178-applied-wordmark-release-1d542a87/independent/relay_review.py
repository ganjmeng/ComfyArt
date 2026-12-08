"""Check an exact checkout's quote and actual browser relay payload, without sockets."""
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import socket
import subprocess
import sys

def no_connection(*args, **kwargs):
    raise AssertionError("network disabled")

socket.socket.connect = socket.socket.connect_ex = no_connection
root = Path.cwd()
sys.path.insert(0, str(root / "tests"))
import conftest
from ComfyArt.api import paid_guard, wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.api.mcp_tools._context import GUARD_CHAT_ID

fixture_path = Path(__file__).resolve().parents[1] / "planner-prompt.json"
fixture = json.loads(fixture_path.read_text())
catalog = json.loads((root / "tests/fixtures/wavespeed_catalog_subset.json").read_text())
wavespeed._catalog["models"] = catalog
recraft = "recraft-ai/recraft-v3"
flare = "openai/gpt-image-2.6-flare/text-to-image"
locked = {"size_lock": True, "width": 2048, "height": 1366, "ratio": "3:2"}
frozen = fixture["prompt"]
logo = 'Design a standalone wordmark "KuroBrew" in small clean sans-serif letters on a plain white background.'
wordmark = 'A standalone wordmark "N" is engraved in small clean sans-serif letters'
cases = [
    ("frozen", frozen, {}, flare),
    ("frozen_locked_3_2", frozen, locked, flare),
    ("frozen_wrapped_host", frozen.replace("letters on the kettle body", "letters\non the kettle body"), {}, flare),
    ("standalone_logo", logo, {}, recraft),
    ("standalone_logo_explicit_auto", logo, {"model": "auto"}, recraft),
    ("white_background_under_soft_light", wordmark + " on a white background under soft light.", {}, recraft),
    ("white_background_beneath_spotlight", wordmark + " on a white background beneath a spotlight.", {}, recraft),
    ("white_background_with_border", wordmark + " on a white background bordered by a fine black line.", {}, recraft),
    ("white_background_with_soft_light", wordmark + " on a white background with soft light.", {}, recraft),
    ("applied_enamel_badge", wordmark.replace("standalone ", "") + " on a curved enamel badge.", {}, flare),
    ("manual_recraft", frozen, {"model": recraft}, recraft),
]

async def frozen_catalog(*args, **kwargs):
    return catalog

wavespeed.catalog = frozen_catalog

async def run():
    rows = []
    for case, prompt, extras, expected in cases:
        outgoing = []
        async def browser_capture(action, args, project, timeout, chat=""):
            assert action == "generate_image"
            outgoing.append(dict(args))
            # Capture dispatch only. No browser-side or supplier task is represented.
            return {}
        canvas.submit_command = browser_capture
        inputs = {"prompt": prompt, "count": 1, **extras}
        chat = paid_guard.noturn_key(f"independent-1178-{case}")
        token = GUARD_CHAT_ID.set(chat)
        try:
            quote_model, quote = canvas.quote_route("generate_image", inputs, user_text="")
            await canvas.TOOLS["generate_image"]["handler"](inputs)
        finally:
            GUARD_CHAT_ID.reset(token)
            paid_guard.TURNS.pop(chat, None)
        assert len(outgoing) == 1
        relay = outgoing[0]
        assert relay["prompt"] == prompt
        row = {
            "case":case,
            "expected":expected,
            "prompt":prompt,
            "quote_model":quote_model,
            "quote_category":quote["_model_choice"]["category"],
            "quote_reason":quote["_model_choice"]["reason"]["en"],
            "quote_pixels":[quote.get("width"),quote.get("height")],
            "quote_ratio":quote.get("ratio"),
            "quote_resolution":quote.get("resolution"),
            "relay_choice":relay["model_choice"]["model"],
            "relay_choice_category":relay["model_choice"]["category"],
            "relay_reason":relay["model_choice"]["reason"]["en"],
            "relay_model_argument":relay.get("model"),
            "relay_auto_model":relay.get("auto_model"),
            "relay_pixels":[relay.get("width"),relay.get("height")],
            "relay_ratio":relay.get("ratio"),
        }
        rows.append(row)
    print(json.dumps({
        "head":subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip(),
        "tree":subprocess.check_output(["git","rev-parse","HEAD^{tree}"], text=True).strip(),
        "fixture_sha256":sha256(fixture_path.read_bytes()).hexdigest(),
        "driver":"real quote_route and generate_image relay handler with frozen catalogue, mocked browser dispatch",
        "supplier_calls":0,
        "cases":rows,
    }, ensure_ascii=False, indent=2))

asyncio.run(run())
