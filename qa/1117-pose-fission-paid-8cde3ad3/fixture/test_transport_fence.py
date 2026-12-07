"""Exercise the production WaveSpeed adapter against a no-socket transport replay."""

from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
from PIL import Image
import pytest

from ComfyArt.api import wavespeed
from live_transport import LiveTransport, MODEL, TransportRefused


API = "https://api.wavespeed.ai/api/v3"
FAKE_MEDIA = "https://mock-cdn.example.com"
PROMPTS = ["frontal in pockets", "turned with crossed hands", "one step forward", "looking back"]
CENTS = 0.126


class Response:
    status = 200

    def __init__(self, payload=None, raw=b""):
        self.payload, self.raw = payload, raw
        self.content_length = len(raw)
        self.headers = {"Content-Type": "image/png"} if raw else {}

    async def json(self, **_kwargs):
        return self.payload

    async def read(self):
        return self.raw

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        self.release()

    def release(self):
        pass

    async def wait_for_close(self):
        pass


def png(color):
    with BytesIO() as output:
        Image.new("RGB", (12, 16), color).save(output, "PNG")
        return output.getvalue()


@pytest.mark.parametrize("bypass_upload_cache", [False, True])
async def test_four_shot_contract(monkeypatch, tmp_path, bypass_upload_cache):
    import folder_paths

    monkeypatch.setitem(folder_paths.STATE, "base", tmp_path)
    monkeypatch.setenv("WAVESPEED_API_KEY", "synthetic-fixture-value")
    monkeypatch.setenv("WAVESPEED_BASE_URL", API.removesuffix("/api/v3"))
    monkeypatch.setattr(wavespeed, "_quotes", {})
    monkeypatch.setattr(wavespeed, "_uploaded", {})
    files = json.loads((Path(wavespeed.__file__).parents[1] /
                        "tests/fixtures/wavespeed_catalog_subset.json").read_text())
    model = files[MODEL]

    async def catalog(*_args, **_kwargs):
        return {MODEL: model}

    monkeypatch.setattr(wavespeed, "catalog", catalog)
    source = tmp_path / "source.png"
    source_data = png("yellow")
    source.write_bytes(source_data)
    source_sha = sha256(source_data).hexdigest()
    outputs = [png(color) for color in ["red", "green", "blue", "purple"]]
    price_requests, requests, uploads = [], [], []
    offered_price = CENTS

    async def transport(_session, verb, url, *_args, **kwargs):
        path = urlsplit(str(url)).path
        assert kwargs["allow_redirects"] is False
        if path == "/api/v3/model/price":
            price_requests.append(kwargs["json"])
            return Response({"code": 200, "data": {"discounted_price": offered_price, "currency": "USD"}})
        if path == "/api/v3/media/upload/binary":
            uploads.append(path)
            suffix = len(uploads)
            return Response({"code": 200, "data": {"download_url": f"{FAKE_MEDIA}/source-{suffix}.png?token=fake"}})
        if path == f"/api/v3/{MODEL}" and verb == "POST":
            requests.append(kwargs["json"])
            return Response({"code": 200, "data": {"id": f"task-{len(requests)}", "status": "created"}})
        if path.startswith("/api/v3/predictions/"):
            task = path.split("/")[-2]
            return Response({"code": 200, "data": {"id": task, "status": "completed",
                              "outputs": [f"{FAKE_MEDIA}/{task}.png?token=fake"]}})
        if path.startswith("/task-"):
            index = int(path.removeprefix("/task-").removesuffix(".png")) - 1
            return Response(raw=outputs[index])
        raise AssertionError("unexpected call reached the no-socket transport")

    monkeypatch.setattr(aiohttp.ClientSession, "_request", transport)
    audit = LiveTransport(monkeypatch, tmp_path / "audit", budget_usd=0.51)
    args = {"width": 1536, "height": 2048, "ratio": "3:4", "resolution": "2k",
            "images": ["ref-1"], "output_format": "png"}
    assert await wavespeed.quote(MODEL, args) == (CENTS, "quote")
    [observed] = price_requests
    assert observed["input"] == {"aspect_ratio": "3:4", "resolution": "2k",
                                  "output_format": "png", "images": ["ref-1"]}
    started = False
    rows = [{"slot": n, "prompt": prompt, "model": MODEL, "price": CENTS, "units": 1}
            for n, prompt in enumerate(PROMPTS)]
    with pytest.raises(TransportRefused, match="distinct"):
        audit.authorize([rows[0], *rows[:3]], source_sha, lambda: started)
    approved = audit.authorize(rows, source_sha, lambda: started)
    assert len(approved) == 4
    async with aiohttp.ClientSession() as session:
        with pytest.raises(TransportRefused, match="browser"):
            await wavespeed._upload(session, str(source))
        assert not requests and not uploads
        started = True
        with pytest.raises(TransportRefused, match="differs"):
            await wavespeed._upload(session, str(source), png("black"))
        with pytest.raises(TransportRefused, match="accepted shot"):
            await session.get(f"{API}/predictions/other/result")
        with pytest.raises(TransportRefused, match="Destination"):
            await session.get(f"{FAKE_MEDIA}/task-1.png?token=fake")
        for index, prompt in enumerate(PROMPTS):
            url = await wavespeed._upload(session, str(source), source_data if bypass_upload_cache else None)
            body = await wavespeed.build_payload(session, wavespeed._schema(model),
                                                {**args, "images": [url], "prompt": prompt}, MODEL)
            if index == 0:
                with pytest.raises(TransportRefused, match="confirmed static shot"):
                    await session.post(f"{API}/{MODEL}", json={**body, "prompt": "changed"})
                with pytest.raises(TransportRefused, match="single uploaded original"):
                    await session.post(f"{API}/{MODEL}", json={**body, "images": [url, url]})
                offered_price = CENTS * 2
                await session.post(f"{API}/model/price", json=observed)
                with pytest.raises(TransportRefused, match="official price changed"):
                    await session.post(f"{API}/{MODEL}", json=body)
                assert not requests
                offered_price = CENTS
                await session.post(f"{API}/model/price", json=observed)
            await session.post(f"{API}/{MODEL}", json=body)
            task = f"task-{index + 1}"
            await session.get(f"{API}/predictions/{task}/result")
            await wavespeed._download(session, task, 0, f"{FAKE_MEDIA}/{task}.png?token=fake")
            assert audit.verify_placed(index, outputs[index]) == sha256(outputs[index]).hexdigest()
            with pytest.raises(TransportRefused, match="already exists"):
                await session.post(f"{API}/{MODEL}", json=body)
        if bypass_upload_cache:
            with pytest.raises(TransportRefused, match="at most four"):
                await wavespeed._upload(session, str(source), source_data)

    assert len(uploads) == len(audit.uploads) == (4 if bypass_upload_cache else 1)
    assert len(requests) == len(audit.submits) == 4
    assert len({row["task_id"] for row in audit.submits}) == 4
    assert {row["sha256"] for row in audit.uploads} == {source_sha}
    assert set(audit.originals) == {0, 1, 2, 3}
    for record in audit.originals.values():
        assert record["canvas_sha256"] == record["sha256"] == record["placed_sha256"]
    stored_events = (audit.out / "wavespeed-events.jsonl").read_text()
    assert all(value not in stored_events for value in [FAKE_MEDIA, "token=fake", *PROMPTS])
