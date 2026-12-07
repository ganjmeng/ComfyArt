#!/usr/bin/env python3
"""Replay genuine label-edit replies through the existing native paste compositor."""

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import subprocess

import numpy as np
from PIL import Image

import conftest  # Load this pinned checkout with the repository ComfyUI test runtime.
from ComfyArt.api.wavespeed import paste_result


def sha(data):
    return hashlib.sha256(data).hexdigest()


def png_rgb(data):
    with Image.open(BytesIO(data)) as img:
        if img.format != "PNG":
            raise ValueError("Expected pinned PNG input")
        return img.convert("RGB")


def crop_data(data, box):
    x, y, w, h = (box[k] for k in ("x", "y", "w", "h"))
    out = BytesIO()
    png_rgb(data).crop((x, y, x+w, y+h)).save(out, "PNG")
    return out.getvalue()


def whole_mask(data, box, size):
    x, y, w, h = (box[k] for k in ("x", "y", "w", "h"))
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x+w > size[0] or y+h > size[1]:
        raise ValueError("Paste box was not inside the original board")
    with Image.open(BytesIO(data)) as mask:
        if mask.format != "PNG" or mask.mode != "RGBA" or mask.size != (w,h):
            raise ValueError("Browser mask did not match paste box")
        alpha = np.asarray(mask.getchannel("A"))
    result = np.zeros((size[1],size[0]), dtype=bool)
    result[y:y+h,x:x+w] = alpha != 255
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("repo", "source", "manifest", "out"):
        parser.add_argument(key,type=Path)
    params=parser.parse_args()
    records=json.loads(params.manifest.read_text())
    pinned=records["pins"]
    gitpins=subprocess.check_output(["git","-C",str(params.repo),"rev-parse","HEAD","HEAD^{tree}","HEAD:dist"],text=True).splitlines()
    if gitpins != [pinned[key] for key in ("head","tree","dist")]:
        raise ValueError("Only the pinned inpaint engine may replay this evidence")
    source=params.source.read_bytes()
    if sha(source) != records["source_sha256"]:
        raise ValueError("The original board hash does not match")
    image=png_rgb(source)
    size=image.size
    original=np.asarray(image)
    canvas=source
    occupied=np.zeros((size[1],size[0]),dtype=bool)
    regions=[]
    names=[entry["role"] for entry in records["edits"]]
    if not names or not set(names) <= {"A","B","C"} or len(set(names))!=len(names):
        raise ValueError("Replay needs a unique role for every verified edit")
    for entry in records["edits"]:
        folder=params.manifest.parent/entry["evidence_dir"]
        receipt=json.loads((folder/"live-inpaint-receipt.json").read_text())
        release=json.loads((folder/"release.json").read_text())
        if not receipt["verified"] or receipt["pins"]!=pinned or receipt["source_sha256"]!=sha(source):
            raise ValueError("Each real receipt must prove the pinned source and engine")
        if receipt["supplier_submits"] != 1 or receipt["supplier_uploads"]!=1:
            raise ValueError("Each region must originate in one real inpaint job")
        box=receipt["request_crop"]
        mask=(folder/"browser-mask.png").read_bytes()
        raw=(folder/receipt["provider_crop"]["file"]).read_bytes()
        if sha(mask)!=receipt["mask"]["sha256"] or sha(raw)!=receipt["provider_crop"]["sha256"]:
            raise ValueError("Browser mask or paid provider bytes changed")
        if sha(crop_data(source,box))!=release["upload_crop_sha256"] or sha(crop_data(canvas,box))!=release["upload_crop_sha256"]:
            raise ValueError("The verified provider input crop was not identical before replay")
        selected=whole_mask(mask, box, size)
        if not np.any(selected) or np.any(selected & occupied):
            raise ValueError("Paid paste regions must be nonempty and disjoint")
        standalone=paste_result(source,mask,box,raw)
        if sha(standalone)!=receipt["canvas_paste_sha256"]:
            raise ValueError("Isolated compositor output did not reproduce the paid canvas")
        canvas=paste_result(canvas,mask,box,raw)
        pixels=np.asarray(png_rgb(canvas))
        if not np.array_equal(pixels[selected],np.asarray(png_rgb(standalone))[selected]):
            raise ValueError("Replayed patch differs from the true isolated canvas within its role")
        occupied|=selected
        regions.append({"role":entry["role"],"paid_provider_sha256":sha(raw),
                        "exact_isolated_canvas_sha256":sha(standalone),"browser_mask_sha256":sha(mask),
                        "box":box,"supplier_task":receipt["task"],"supplier_priced_usd":receipt["usage_usd"]})
    changed=np.any(np.asarray(png_rgb(canvas))!=original,axis=2)
    if np.any(changed & ~occupied):
        raise ValueError("Replay changed at least one pixel outside the union of native masks")
    params.out.mkdir(exist_ok=False,parents=True)
    (params.out/"native-paste-merged.png").write_bytes(canvas)
    proof={"pins":pinned,"source_sha256":sha(source),"merged_sha256":sha(canvas),"pixels":list(size),
           "roles":regions,"scope_complete":set(names)=={"A","B","C"},
           "changed_pixels_outside_union":0,"new_supplier_calls":0,"new_supplier_fees_usd":"0"}
    (params.out/"replay-receipt.json").write_text(json.dumps(proof,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(proof,ensure_ascii=False))


if __name__=="__main__":
    main()
