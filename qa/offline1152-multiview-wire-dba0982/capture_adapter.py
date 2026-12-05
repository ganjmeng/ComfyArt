import hashlib
import json
import socket
import subprocess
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


class Capture:
    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_call(self, item):
        outcome = yield
        if outcome.excinfo:
            return
        from ComfyArt.api import wavespeed
        from test_wavespeed import MULTIVIEW_3D, VIEW_NAMES, _png

        ws = item.funcargs["ws"]
        case = "duplicated-back" if item.funcargs["duplicate_view"] else "distinct-views"
        digests = {name: hashlib.sha256(_png(width, 8)).hexdigest()
                   for name, width in zip(VIEW_NAMES, (8, 9, 10, 11), strict=True)}
        uploads = {url: hashlib.sha256(data).hexdigest() for url, data in ws["upload_bodies"].items()}
        role_by_digest = {digest: role for role, digest in digests.items()}
        evidence = {
            "revision": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            "case": case,
            "actual_mock_provider_posts": [
                {"path": f"/api/v3/{model}", "body": body} for model, body in ws["submits"]
            ],
            "expected_sha256_by_view": digests,
            "uploaded_sha256_by_url": uploads,
            "actual_view_roles": [role_by_digest[uploads[url]] for url in ws["submits"][1][1]["images"]],
            "multiview_completed": {name: job.get("done") for name, job in wavespeed._jobs.items()
                                 if job.get("model") == MULTIVIEW_3D},
        }
        root = Path(__file__).parent / "exact"
        root.mkdir(exist_ok=True)
        (root / f"{case}-adapter.json").write_text(json.dumps(evidence, indent=2) + "\n")
        print(case, evidence["actual_view_roles"])


raise SystemExit(pytest.main(
    ["-q", "-s", "tests/test_wavespeed.py::test_3d_single_and_multiview"],
    plugins=[Capture()],
))
