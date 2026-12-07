"""Run the qualified native flow with four immutable historical paid pictures."""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest
import replay as baseline
from replay import imported_replay, local_app, mock_ws, scripted_llm, ws_forward

from paid_media import ROLES, validate

ARCHIVE = Path(os.environ["KUROBREW_ARCHIVED_PAID_DIR"])
PIN = json.loads(Path(__file__).with_name("PAID-PIN.json").read_text())


def test_archived_role_swap_refused():
    wrong = deepcopy(PIN)
    wrong["rows"]["4:5"]["task"], wrong["rows"]["1:1"]["task"] = (
        wrong["rows"]["1:1"]["task"], wrong["rows"]["4:5"]["task"],
    )
    with pytest.raises(AssertionError, match="Paid files or their accepted task/role receipts changed"):
        validate(ARCHIVE, wrong)


async def test_kurobrew_original_four_images(imported_replay, local_app, mock_ws, scripted_llm, ws_forward, monkeypatch):
    assert not baseline.LIVE and not baseline.PRICE_ONLY and not baseline.CANCEL_QUOTE
    assets = validate(ARCHIVE, PIN)
    served = {}

    def mount_original(task, ratio, index):
        assert ratio == tuple(ROLES)[index] and task not in served
        assert ratio not in {row["ratio"] for row in served.values()}
        served[task] = {"ratio": ratio, "original": PIN["rows"][ratio]}
        return assets[ratio]

    monkeypatch.setattr(baseline.prior, "mount_image", mount_original)
    for ratio in ROLES:
        monkeypatch.setitem(baseline.prior.SIZES, ratio, tuple(PIN["rows"][ratio]["pixels"]))

    await baseline.test_imported_kurobrew_four_extensions(local_app, mock_ws, scripted_llm, ws_forward, monkeypatch)

    evidence = json.loads((baseline.OUT / "evidence.json").read_text())
    assert evidence["verified"] and evidence["wallet_delta_usd"] == 0
    assert set(evidence["tasks"].values()) == set(served) == set(evidence["outputs"])
    for task, replayed in served.items():
        local = evidence["outputs"][task]
        historic = replayed["original"]
        assert local["ratio"] == replayed["ratio"]
        assert (local["sha256"], local["pixels"], local["bytes"]) == (
            historic["sha256"], historic["pixels"], historic["bytes"],
        )
        assert task != historic["task"]
    baseline.prior.save("paid-pixels-parity.json", {"source_evidence_sha256": PIN["source_evidence_sha256"],
                                                     "shell": "loopback", "new_spend_usd": 0,
                                                     "mock_task_to_archived_role": served, "verified": True})
