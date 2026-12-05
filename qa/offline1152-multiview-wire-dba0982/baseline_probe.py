import hashlib
import json
import socket
import sys
from pathlib import Path

sys.path.insert(0, "tests")
connect = socket.socket.connect


def loopback_connect(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6) and address[0] not in ("127.0.0.1", "::1"):
        raise OSError("Fixture network permits loopback only")
    return connect(sock, address)


socket.socket.connect = loopback_connect
import pytest


class Baseline:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        from ComfyArt.api import wavespeed

        original = wavespeed.build_payload
        patch = item.funcargs["monkeypatch"]

        async def duplicate_view(session, schema, inputs, model):
            payload = await original(session, schema, inputs, model)
            if model == "tripo3d/h3.1/multiview-to-3d":
                assert len(set(payload["images"])) == 2
                payload["images"][-1] = payload["images"][0]
            return payload

        patch.setattr(wavespeed, "build_payload", duplicate_view)
        outcome = yield
        if outcome.excinfo:
            return
        ws = item.funcargs["ws"]
        actual = ws["submits"]
        model, body = actual[-1]
        assert model == "tripo3d/h3.1/multiview-to-3d" and len(body["images"]) == 2
        assert len(set(body["images"])) == 1
        evidence = {
            "revision": "260b298ebb8dd4d6321b041a7ba77d62aa784e29",
            "existing_test": "passed",
            "mock_provider_posts": [
                {"path": f"/api/v3/{path}", "body": body} for path, body in actual
            ],
            "uploaded_sha256_by_url": {
                url: hashlib.sha256(data).hexdigest() for url, data in ws["upload_bodies"].items()
            },
        }
        (Path(__file__).parent / "baseline-duplicated-view.json").write_text(
            json.dumps(evidence, indent=2) + "\n"
        )
        print(model, body)


raise SystemExit(pytest.main(
    ["-q", "-s", "tests/test_wavespeed.py::test_3d_single_and_multiview"],
    plugins=[Baseline()],
))
