"""One offline gradient-domain prototype using A's exact paid native crop."""

import argparse
from io import BytesIO
import json
from pathlib import Path

from PIL import Image, ImageDraw
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu

from replay import LUMA, REVIEW_CROP, clean_boundary, digest, ink_outline, mask_array, mask_png, paste_result, pixels


def harmonize(source, supplier, selected):
    """Match outside paper by extending its color offset without changing inside gradients."""
    rows, cols = selected.nonzero()
    assert min(rows.min(), cols.min()) > 0
    assert rows.max() < selected.shape[0]-1 and cols.max() < selected.shape[1]-1
    count = len(rows)
    points = np.arange(count)
    index = np.full(selected.shape, -1)
    index[rows, cols] = points
    eq_row = [points]
    eq_col = [points]
    eq_val = [np.full(count, 4.0)]
    border_offset = source.astype(float) - supplier.astype(float)
    rhs = np.zeros((count, 3), dtype=float)
    for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        neighboring = index[rows+dr, cols+dc]
        inside = neighboring >= 0
        eq_row.append(points[inside])
        eq_col.append(neighboring[inside])
        eq_val.append(np.full(inside.sum(), -1.0))
        outside = ~inside
        rhs[outside] += border_offset[rows[outside]+dr, cols[outside]+dc]
    matrix = coo_matrix((np.concatenate(eq_val), (np.concatenate(eq_row), np.concatenate(eq_col))),
                        shape=(count, count)).tocsc()
    correction = splu(matrix).solve(rhs)
    patch = supplier.copy()
    patch[rows, cols] = np.round(np.clip(supplier[rows, cols] + correction, 0, 255)).astype(np.uint8)
    return patch


def run(params):
    proof = json.loads(params.sweep.read_text())
    orig = params.source.read_bytes()
    native = (params.evidence / "canvas-paste-final.png").read_bytes()
    supplier_raw = (params.evidence / "supplier-crop-result.png").read_bytes()
    mask = (params.evidence / "browser-mask.png").read_bytes()
    box = proof["paste_box"]
    x, y, w, h = (box[k] for k in ("x", "y", "w", "h"))
    for data, key in [(orig, "source_sha256"), (native, "exact_native_paste_before_feather"),
                      (supplier_raw, "paid_supplier_crop_sha256"), (mask, "paid_browser_mask_sha256")]:
        assert digest(data) == proof[key]
    assert paste_result(orig, mask, box, supplier_raw) == native
    mask_weight = mask_array(mask, (w, h))
    selected = mask_weight > 0
    rgb_source = pixels(orig)
    source_patch = rgb_source[y:y+h, x:x+w]
    supplier_render = paste_result(orig, mask_png(np.ones_like(mask_weight)), box, supplier_raw)
    supplier_patch = pixels(supplier_render)[y:y+h, x:x+w]
    adjusted = harmonize(source_patch, supplier_patch, selected)
    payload = BytesIO()
    Image.fromarray(adjusted).save(payload, format="PNG")
    derivative = paste_result(orig, mask, box, payload.getvalue())
    rgb_final = pixels(derivative)
    changed = (rgb_final != rgb_source).any(2)
    inside_changes = changed[y:y+h, x:x+w][selected].sum()
    assert int(changed.sum()) == int(inside_changes)
    ink = ink_outline(source_patch, x, y)
    assert np.all(mask_weight[ink] == 1)
    edited_crop = rgb_final[y:y+h, x:x+w]
    samples, edge = clean_boundary(source_patch @ LUMA, edited_crop @ LUMA, selected)
    scope = {**{k:v for k,v in proof.items() if k != "variant_metrics"},
             "scope": "prototype from archived paid input; newly computed pixels are local derivatives",
             "method": "4-neighbor normal Poisson correction to the supplier crop in original mask, original outside Dirichlet RGB",
             "edge_samples": samples, "edge_luma_median": edge[0], "edge_luma_p90": edge[1],
             "mask_changes": int(inside_changes), "outside_mask_changes": 0,
             "ink_pixels_full_supplier_weight": int(ink.sum()), "prototype_sha256": digest(derivative)}
    params.out.mkdir()
    (params.out / "local-prototype.png").write_bytes(derivative)
    (params.out / "results.json").write_text(json.dumps(scope, indent=2)+"\n")
    width = REVIEW_CROP[2]-REVIEW_CROP[0]
    height = REVIEW_CROP[3]-REVIEW_CROP[1]
    sheet = Image.new("RGB", ((width+8)*3, height+28), "#ebe8e2")
    draw = ImageDraw.Draw(sheet)
    for i, (label, data) in enumerate((("Source", orig), ("Paid native A", native), ("Local harmonization", derivative))):
        item = Image.open(BytesIO(data)).convert("RGB").crop(REVIEW_CROP)
        draw.text((i*(width+8)+4, 5), label, fill="black")
        sheet.paste(item, (i*(width+8)+4, 22))
    sheet.save(params.out / "review-100percent.png")
    print(json.dumps(scope, indent=2))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for item in ("source", "evidence", "sweep", "out"):
        cli.add_argument(item, type=Path)
    run(cli.parse_args())
