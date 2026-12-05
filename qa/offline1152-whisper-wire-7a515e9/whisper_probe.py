"""Run existing Whisper HTTP tests with independently controlled synthetic media."""
import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import wave

import aiohttp
import pytest

sys.path.insert(0, str(Path.cwd()))

parser = argparse.ArgumentParser()
parser.add_argument("--baseline", action="store_true")
parser.add_argument("--substitute", action="store_true")
args = parser.parse_args()
ROOT = Path(__file__).parent
LABEL = f"{'baseline' if args.baseline else 'candidate'}-{'alternate' if args.substitute else 'selected'}"
WHISPER = "wavespeed-ai/openai-whisper-turbo"
RATE = 8000
SECONDS = 4


def fixture_wav(half_period):
    data = BytesIO()
    with wave.open(data, "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        cycle = b"\x00\x10" * half_period + b"\x00\xf0" * half_period
        out.writeframes(cycle * (SECONDS * RATE // (2 * half_period)))
    return data.getvalue()


def fixture_info(data):
    with wave.open(BytesIO(data), "rb") as source:
        return {"sha256": hashlib.sha256(data).hexdigest(),
                "frames": source.getnframes(), "rate_hz": source.getframerate(),
                "duration_s": source.getnframes() / source.getframerate()}


class WhisperProbe:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        from ComfyArt.api import wavespeed

        patch = item.funcargs["monkeypatch"]
        ws = item.funcargs["ws"]
        media_input = item.funcargs["fresh_user_dir"] / "input"
        selected_file = media_input / "selected.wav"
        alternate_file = media_input / "alternate.wav"
        if args.baseline:
            patch.setattr(item.module, "AUDIO", "/api/view?filename=selected.wav&subfolder=&type=input")
            selected_file.write_bytes(fixture_wav(20))
        actual_selected = selected_file.read_bytes()
        alternate = fixture_wav(10)
        alternate_file.write_bytes(alternate)
        assert actual_selected != alternate
        fixtures = {"selected": fixture_info(actual_selected), "alternate": fixture_info(alternate)}
        assert fixtures["selected"]["duration_s"] == fixtures["alternate"]["duration_s"] == SECONDS

        if args.substitute:
            production_build = wavespeed.build_payload

            async def substitute(session, schema, inputs, model):
                payload = await production_build(session, schema, inputs, model)
                if model == WHISPER:
                    assert payload["audio"] in ws["upload_bodies"]
                    payload["audio"] = await wavespeed._upload(session, str(alternate_file))
                return payload

            patch.setattr(wavespeed, "build_payload", substitute)

        app_roundtrip = []
        transport = aiohttp.ClientSession._request

        async def record(session, method, url, **kwargs):
            response = await transport(session, method, url, **kwargs)
            if method == "POST" and response.url.path == "/comfyart/wavespeed/transcribe":
                app_roundtrip.append({"path": response.url.path,
                                      "request": kwargs["json"],
                                      "status": response.status,
                                      "response": await response.json()})
            return response

        patch.setattr(aiohttp.ClientSession, "_request", record)
        outcome = yield
        failure = outcome.excinfo is not None
        if failure:
            assert not args.baseline and args.substitute
            assert "Whisper POST did not use the selected recording" in str(outcome.excinfo[1])
        assert len(ws["submit_attempts"]) == 1
        model, payload = ws["submit_attempts"][0]
        assert model == WHISPER
        digest = fixture_info(ws["upload_bodies"][payload["audio"]])["sha256"]
        case_key = "alternate" if args.substitute else "selected"
        assert digest == fixtures[case_key]["sha256"]
        assert len(app_roundtrip) == 1
        assert app_roundtrip[0]["status"] == 200 and app_roundtrip[0]["response"] == {"text": "hi"}
        duration = app_roundtrip[0]["request"].get("duration")
        tag = "supplied-length" if duration is not None else "missing-length"
        result = {
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "case": f"{LABEL}-{tag}",
            "test": item.nodeid,
            "test_outcome": "failed at selected recording bytes" if failure else "passed",
            "application_http": app_roundtrip[0],
            "mock_price_posts": ws["quotes"],
            "mock_model_posts": [{"path": f"/api/v3/{model}", "request": payload}],
            "upload_sha256_by_url": {url: hashlib.sha256(raw).hexdigest()
                                     for url, raw in ws["upload_bodies"].items()},
            "selected_upload_used": digest == fixtures["selected"]["sha256"],
            "synthetic_files": fixtures,
        }
        (ROOT / f"{LABEL}-{tag}.json").write_text(json.dumps(result, indent=2) + "\n")
        print(result["case"], "HTTP", app_roundtrip[0]["status"], "selected bytes",
              result["selected_upload_used"], "model POSTs", len(ws["submit_attempts"]))


test = "tests/test_transcribe_caption_quote.py::test_transcribe_route_request_shape_and_quote"
raise SystemExit(pytest.main(["-q", "-s", test], plugins=[WhisperProbe()]))
