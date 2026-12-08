"""Loopback-only WaveSpeed adapter for the staged external Chromium proof."""

from hashlib import sha256
from io import BytesIO
import json
import re

from aiohttp import web
from PIL import Image, ImageDraw
import pytest

import test_e2e_comment_edit as host
from test_e2e_comment_edit import app_url


MODEL = "openai/gpt-image-2.6-flare/text-to-image"
EDIT = "openai/gpt-image-2.6-flare/edit"
SKILL = "meta-ads-creative-director"
NAMES = ["first-content-sample.png", "second-content-sample.png"]


def png(size, label, color):
    image = Image.new("RGB", size, color)
    ImageDraw.Draw(image).text((16, 16), label, fill="white")
    data = BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


REFS = [png((288, 320), "Offline reference 1", "#20405e"),
        png((320, 264), "Offline reference 2", "#c3684a")]
REF_SHAS = [sha256(ref).hexdigest() for ref in REFS]
assert len(set(REF_SHAS)) == 2


@pytest.fixture
async def mock_ws(monkeypatch, fresh_user_dir):
    models = {item["model_id"]: item for item in host.MODELS}
    models.update({model: host.FIXTURE[model] for model in (MODEL, EDIT)})
    monkeypatch.setattr(host, "MODELS", list(models.values()))
    monkeypatch.setattr(host, "RESULT", png((1638, 2048), "OFFLINE TRANSPORT FIXTURE / Feed 4:5", "#244867"))
    real_handle = web.Application._handle
    state = None
    quote_lines, uploads, actions, timeline, polls, answered_quotes = [], [], [], [], [], []

    async def observe(server, request):
        path = request.path
        if request.method == "GET" and path.startswith("/api/v3/predictions/"):
            polls.append(True)
        elif request.method == "POST" and path == "/api/v3/model/price":
            body = await request.json()
            model = body["model_id"]
            usd = state["price"].get(model)
            quote_lines.append({"model": model, "input": body.get("input"), "usd": usd})
            timeline.append(["price", usd])
        elif request.method == "POST" and path.endswith("/answer"):
            body = await request.json()
            selected = body.get("selected") or [item["selected"] for item in body.get("answers", {}).values()]
            actions.append(selected)
            timeline.append(["answer", selected])
            match = re.search(r"/chats/([^/]+)/asks/([^/]+)/answer$", path)
            if match and selected in (["start"], ["cancel"]):
                answered_quotes.append((*match.groups(), selected[0]))
        elif request.method == "POST" and path == "/api/v3/media/upload/binary":
            parts = [(part.filename, bytes(await part.read())) async for part in await request.multipart() if part.filename]
            (filename, data), = parts
            url = str(request.url.with_path(f"/cdn/content-ref-{len(uploads) + 1}.png").with_query(None))
            uploads.append({"name": filename, "sha256": sha256(data).hexdigest(), "url": url})
            timeline.append(["upload", uploads[-1]["sha256"]])
            return web.json_response({"code": 200, "data": {"download_url": url}})
        elif request.method == "POST" and path in {f"/api/v3/{MODEL}", f"/api/v3/{EDIT}"}:
            timeline.append(["post", path.removeprefix("/api/v3/")])
            if state.get("provider_503"):
                state["submits"].append((path.removeprefix("/api/v3/"), await request.json()))
                return web.json_response({"code": 503, "data": {}}, status=503)
        return await real_handle(server, request)

    monkeypatch.setattr(web.Application, "_handle", observe)
    async for state in host.mock_ws.__wrapped__(monkeypatch, fresh_user_dir):
        state["price"].update({MODEL: .75, EDIT: .75})
        state.update(quote_lines=quote_lines, uploads=uploads, actions=actions, timeline=timeline, polls=polls,
                     answered_quotes=answered_quotes)
        yield state


