"""Prove that both shared backend paths replay the archived paid source offline."""

import asyncio
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import conftest
import numpy as np
from PIL import Image

from ComfyArt.api import wavespeed


WORKSPACE = Path("/workspace/scratch")
PAID = WORKSPACE / "comfyart-1096-a-label-visible-ink/live-01"
SOURCE = WORKSPACE / "comfyart-911-frozen-evidence/qa/1096-morning-isle-paid-structured-a2f90b66/paid/supplier-original.png"
PROTOTYPE = "011a3ebe276a88d8abbdb1100567c9ee00ec9f08d3fec57873ca27eff8640083"


def digest(data):
    return sha256(data).hexdigest()


async def replay():
    receipt = json.loads((PAID / "live-inpaint-receipt.json").read_text())
    source = SOURCE.read_bytes()
    raw = (PAID / receipt["provider_crop"]["file"]).read_bytes()
    mask = (PAID / "browser-mask.png").read_bytes()
    box = receipt["request_crop"]
    archived_canvas = (PAID / "canvas-paste-final.png").read_bytes()
    assert digest(source) == receipt["source_sha256"]
    assert digest(raw) == receipt["provider_crop"]["sha256"]
    assert digest(mask) == receipt["mask"]["sha256"]
    assert digest(archived_canvas) == receipt["canvas_paste_sha256"]

    async def read_input(name):
        return {"source": source, "browser-mask": mask}[name]

    request = {"feature": "image_edit", "custom": "inpaint", "model": "vendor/edit",
               "image": "source", "mask": "browser-mask", "paste": box}
    response = {"status": {"completed": True}, "outputs": {"ws": {"images": [{"filename": "same-paid-crop.png"}]}}}
    recorded_crop = json.loads((PAID / "release.json").read_text())["upload_crop_sha256"]
    crops = []
    submit = AsyncMock(side_effect=["regression-default", "regression-opt-in"])
    poll = AsyncMock(side_effect=[{"ws:regression-default": response}, {"ws:regression-opt-in": response}])
    results = {}

    def save_crop(data, _prefix):
        crops.append(data)
        return "native-crop"

    with TemporaryDirectory() as folder, patch.multiple(
        wavespeed, _jobs={}, _source_bytes=read_input, _save_input=save_crop, submit=submit,
        poll=poll, _read=lambda _: raw, _ref_path=lambda ref: str(Path(folder) / ref["filename"]),
    ):
        for case, exact in (("default", digest(archived_canvas)), ("opt_in", PROTOTYPE)):
            inputs = request | ({"harmonize_paste": True} if case == "opt_in" else {})
            group = await wavespeed._submit_paste(inputs)
            result = await wavespeed._poll_wrapped(group, wavespeed._jobs[group])
            entry = result[f"ws:{group}"]
            assert entry["status"]["completed"]
            status = entry.get("paste_harmonization")
            assert status == ({"status": "applied"} if case == "opt_in" else None)
            artifact = (Path(folder) / entry["outputs"]["ws"]["images"][0]["filename"]).read_bytes()
            assert digest(artifact) == exact
            with Image.open(BytesIO(artifact)) as image:
                x, y, w, h = (box[k] for k in ("x", "y", "w", "h"))
                selected = wavespeed.mask_array(mask) > 0
                changed = (wavespeed._rgb(source) != np.asarray(image.convert("RGB"))).any(2)
                assert changed.sum() == changed[y:y+h, x:x+w][selected].sum()
                results[case] = {"sha256": exact, "pixels": image.size, "changed_pixels": int(changed.sum()),
                                 "changed_outside_mask": 0, "paste_harmonization": status}

    assert len(crops) == 2 and all(digest(data) == recorded_crop for data in crops)
    supplier_inputs = {**wavespeed.region_inputs(request, box), "image": "native-crop"}
    assert [call.args[0] for call in submit.await_args_list] == [supplier_inputs, supplier_inputs]
    assert not {"mask", "paste", "harmonize_paste"}.intersection(supplier_inputs)
    return {"scope": "mocked supplier, product backend route", "provider_calls": 0, "new_supplier_fees_usd": 0,
            "source_sha256": digest(source), "paid_raw_sha256": digest(raw), "supplier_request_crop_sha256": recorded_crop,
            "same_payload_for_default_and_opt_in": True, "simulated_submits": submit.await_count,
            "outputs": results}


if __name__ == "__main__":
    print(json.dumps(asyncio.run(replay()), indent=2))
