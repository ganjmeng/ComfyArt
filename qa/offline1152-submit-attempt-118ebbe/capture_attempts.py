"""Capture real loopback HTTP and demonstrate that the candidate rejects a duplicate POST."""
import argparse
import json
import os
import subprocess
import sys
import traceback
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, "tests")
import aiohttp
import pytest

parser = argparse.ArgumentParser()
parser.add_argument("--repeat", action="store_true")
args = parser.parse_args()
PROBE = args.repeat


class CaptureAttempts:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        records = []
        real_request = aiohttp.ClientSession._request
        patch = item.funcargs["monkeypatch"]
        base = urlsplit(os.environ["WAVESPEED_BASE_URL"])
        assert base.hostname == "127.0.0.1"
        target = "/api/v3/alibaba/qwen-image-3.0/text-to-image"
        preflight = item.name.startswith("test_confirmation_route")
        should_fail = PROBE and not preflight

        async def capture(response, route, body):
            records.append({"target": route, "method": "POST", "path": response.url.path,
                            "json": body, "status": response.status, "response": await response.json()})

        async def record_http(session, method, url, **kwargs):
            response = await real_request(session, method, url, **kwargs)
            parts = urlsplit(str(url))
            assert parts.hostname in ("127.0.0.1", "localhost", "::1")
            if method != "POST" or "json" not in kwargs:
                return response
            upstream = parts.netloc == base.netloc
            await capture(response, "mock-provider" if upstream else "app", kwargs["json"])
            if should_fail and upstream and parts.path == target:
                assert response.status == 500
                response.release()
                response = await real_request(session, method, url, **kwargs)
                await capture(response, "mock-provider", kwargs["json"])
            return response

        patch.setattr(aiohttp.ClientSession, "_request", record_http)
        outcome = yield
        if should_fail:
            assert outcome.excinfo is not None
            assert any('ws["submit_attempts"]' in frame.line
                       for frame in traceback.extract_tb(outcome.excinfo[2]) if frame.line)
        elif outcome.excinfo:
            return
        ws = item.funcargs["ws"]
        attempts = ws["submit_attempts"]
        provider_posts = [entry for entry in records if entry["path"] == target]
        assert len(provider_posts) == len(attempts) == (0 if preflight else 2 if should_fail else 1)
        assert all(entry["status"] == 500 for entry in provider_posts)
        assert not ws["submits"]
        app_posts = [entry for entry in records if entry["target"] == "app"]
        assert len(app_posts) == 1 and app_posts[0]["status"] == (409 if preflight else 502)
        name = "candidate-preflight-409" if preflight else "candidate-duplicate-500" if should_fail else "candidate-single-500"
        artifact = {
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "test_assertion": "failed as expected on extra model POST" if should_fail else "passed",
            "server_received_model_post_attempts": attempts,
            "accepted_mock_jobs": ws["submits"],
            "mock_uploads_received": ws["uploads"],
            "actual_loopback_http_exchange": records,
        }
        (Path(__file__).parent / f"{name}.json").write_text(json.dumps(artifact, indent=2) + "\n")
        print(name, "provider attempts", len(attempts), "app status", app_posts[0]["status"])


tests = ["tests/test_wavespeed.py::test_submit_error_kind_reaches_route"]
if not PROBE:
    tests.append("tests/test_wavespeed.py::test_confirmation_route_answers_409_with_price")
raise SystemExit(pytest.main(["-q", "-s", *tests, "-k", "Internal or confirmation_route"],
                             plugins=[CaptureAttempts()]))
