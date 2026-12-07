"""Local region paste can match paper lighting without weakening the mask."""

import sys
from unittest.mock import AsyncMock

import numpy as np
import pytest

from ComfyArt.api import paste_harmonize, wavespeed


def example_paste():
    height, width = 22, 24
    gradient = np.repeat(np.arange(130, 154, dtype=np.uint8)[None, :], height, axis=0)
    clean = np.stack((gradient + 20, gradient + 10, gradient), axis=2)
    source = clean.copy()
    source[9:13, 10:14] = [20, 35, 80]  # Unwanted old print, wholly inside the selection.
    desired = clean.copy()
    desired[7:9, 7:9] += 2  # Detail in the returned patch, independent of its illumination.
    supplier = desired + [25, 20, 15]
    weights = np.zeros((height, width), dtype=np.float32)
    weights[5:18, 5:20] = 1
    weights[5, 5] = .5
    return source, supplier.astype(np.uint8), desired, weights


def test_paste_harmonization_matches_original_light_and_keeps_edit_detail():
    pytest.importorskip("scipy.sparse.linalg", reason="ComfyUI supplies SciPy for this optional paste mode")
    source, supplier, desired, weights = example_paste()
    box = {"x": 0, "y": 0, "w": source.shape[1], "h": source.shape[0]}
    source_png, supplier_png, mask = wavespeed._png(source), wavespeed._png(supplier), wavespeed.mask_png(weights)

    normal = wavespeed.paste_result(source_png, mask, box, supplier_png)
    assert normal == wavespeed.paste_result(source_png, mask, box, supplier_png, harmonization_report=None)
    np.testing.assert_array_equal(wavespeed._rgb(normal)[weights == 1], supplier[weights == 1])

    report = {}
    outcome = wavespeed._rgb(wavespeed.paste_result(source_png, mask, box, supplier_png,
                                                     harmonization_report=report))
    assert report == {"status": "applied"}
    np.testing.assert_array_equal(outcome[weights > 0], desired[weights > 0])
    np.testing.assert_array_equal(outcome[weights == 0], source[weights == 0])


@pytest.mark.parametrize("skip_reason", ["scipy_unavailable", "crop_too_large", "selection_too_large", "touches_crop_edge"])
def test_ineligible_harmonization_uses_the_regular_paste(monkeypatch, skip_reason):
    source, supplier, _, weights = example_paste()
    if skip_reason == "scipy_unavailable":
        monkeypatch.setitem(sys.modules, "scipy.sparse", None)
    elif skip_reason == "crop_too_large":
        monkeypatch.setattr(paste_harmonize, "MAX_CROP_PIXELS", 1)
    elif skip_reason == "selection_too_large":
        monkeypatch.setattr(paste_harmonize, "MAX_SELECTED_PIXELS", 1)
    else:
        weights[0, 0] = 1
    box = {"x": 0, "y": 0, "w": source.shape[1], "h": source.shape[0]}
    source_png, supplier_png, mask = wavespeed._png(source), wavespeed._png(supplier), wavespeed.mask_png(weights)
    expected = wavespeed.paste_result(source_png, mask, box, supplier_png)
    report = {}
    assert wavespeed.paste_result(source_png, mask, box, supplier_png, harmonization_report=report) == expected
    assert report == {"status": skip_reason}


@pytest.mark.parametrize("option, enabled", [(True, True), (False, False), (None, False), ("true", False)])
async def test_masked_edit_request_keeps_paste_option_local(monkeypatch, tmp_path, option, enabled):
    source, supplier, _, weights = example_paste()
    source_png, supplier_png, mask = wavespeed._png(source), wavespeed._png(supplier), wavespeed.mask_png(weights)
    box = {"x": 0, "y": 0, "w": source.shape[1], "h": source.shape[0]}
    inputs = {"image": "original", "mask": "selected", "paste": box, "feature": "image_edit", "model": "vendor/edit"}
    if option is not None:
        inputs["harmonize_paste"] = option

    async def source_bytes(name):
        return {"original": source_png, "selected": mask}[name]

    supplier_submit = AsyncMock(return_value="accepted")
    monkeypatch.setattr(wavespeed, "_source_bytes", source_bytes)
    monkeypatch.setattr(wavespeed, "submit", supplier_submit)
    monkeypatch.setattr(wavespeed, "_save_input", lambda data, prefix: "paid-crop")
    monkeypatch.setattr(wavespeed, "_jobs", {})
    priced = wavespeed.region_inputs(inputs, box)
    assert not {"harmonize_paste", "mask", "paste"}.intersection(priced)

    group = await wavespeed._submit_paste(inputs)
    supplier_submit.assert_awaited_once_with({**priced, "image": "paid-crop"})
    job = wavespeed._jobs[group]
    assert bool(job.get("harmonize_paste")) is enabled

    supplier_poll = AsyncMock(return_value={"ws:accepted": {
        "status": {"completed": True}, "outputs": {"ws": {"images": [{"filename": "reply.png"}]}}
    }})
    paste = []

    def paste_result(*args, harmonization_report):
        if harmonization_report is not None:
            harmonization_report["status"] = "applied"
        paste.append((args, harmonization_report))
        return b"result"

    monkeypatch.setattr(wavespeed, "poll", supplier_poll)
    monkeypatch.setattr(wavespeed, "_read", lambda _: supplier_png)
    monkeypatch.setattr(wavespeed, "_ref_path", lambda ref: str(tmp_path / ref["filename"]))
    monkeypatch.setattr(wavespeed, "paste_result", paste_result)

    result = await wavespeed._poll_wrapped(group, job)
    entry = result[f"ws:{group}"]
    expected_report = {"status": "applied"} if enabled else None
    assert entry["status"]["completed"]
    assert entry.get("paste_harmonization") == expected_report
    assert paste == [((source_png, job["mask"], box, supplier_png), expected_report)]
    supplier_poll.assert_awaited_once_with("accepted")
