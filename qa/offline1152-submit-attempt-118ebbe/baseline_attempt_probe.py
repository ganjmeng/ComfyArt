"""Repeat only the exact loopback submit after HTTP 500 and run the old audit."""
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, "tests")
import aiohttp
import pytest


class BaselineAttemptProbe:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        records = []
        request = aiohttp.ClientSession._request
        patch = item.funcargs["monkeypatch"]
        base = urlsplit(os.environ["WAVESPEED_BASE_URL"])
        assert base.hostname == "127.0.0.1"
        target = "/api/v3/alibaba/qwen-image-3.0/text-to-image"

        async def duplicate_500(session, method, url, **kwargs):
            response = await request(session, method, url, **kwargs)
            parts = urlsplit(str(url))
            if method == "POST" and parts.netloc == base.netloc and parts.path == target:
                assert response.status == 500
                records.append({"method": method, "path": parts.path, "json": kwargs["json"],
                                "status": response.status, "response": await response.json()})
                response.release()
                response = await request(session, method, url, **kwargs)
                records.append({"method": method, "path": parts.path, "json": kwargs["json"],
                                "status": response.status, "response": await response.json()})
            return response

        patch.setattr(aiohttp.ClientSession, "_request", duplicate_500)
        outcome = yield
        if outcome.excinfo:
            return
        accepted = item.funcargs["ws"]["submits"]
        assert not accepted
        assert len(records) == 2 and records[0] == records[1] and records[1]["status"] == 500
        artifact = {
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "original_test": "passed",
            "accepted_mock_jobs": accepted,
            "actual_loopback_http_exchange": records,
        }
        (Path(__file__).parent / "baseline-duplicate-post.json").write_text(
            json.dumps(artifact, indent=2) + "\n"
        )
        print("accepted mock jobs", len(accepted), "actual loopback POSTs", len(records))


raise SystemExit(pytest.main(
    ["-q", "-s", "tests/test_wavespeed.py::test_submit_error_kind_reaches_route", "-k", "Internal"],
    plugins=[BaselineAttemptProbe()],
))
