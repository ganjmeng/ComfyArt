"""Validate already-published inputs and build compact #911 evidence, without copying originals."""
from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import quote

from PIL import Image, ImageChops, ImageDraw


LOVART = "911/lovart-ai/20261116-multi-angle"
LOVART_REV = "44b6ab3756a96f82ec85e31525a31c07728d690d"
FAILED = "911/wavespeed/20261117-0f0e9328-scripted-failure"
FAILED_REV = "73918e6f1e60390c7e7e10a78887c9ed12c2bca8"
PREVIEW = "911/wavespeed/20261117-5cf1a349-preview-hold"
PREVIEW_REV = "ffc403b0d47530f2d42f6bfd845c7e9890bca8ae"
FINALS = "911/wavespeed/20261118-660c4026-finals"
FINALS_REV = "118f63d9d23ca7afeaffa4b9e8d736a43e1bf104"
PAIRS = "911/wavespeed/20261120-660c4026-lovart-ours-lr"
PAIRS_REV = "0bc1d395f2f6a7e3e9b88534835f5bde5f148a3a"
QA = "https://github.com/ganjmeng/ComfyArt/pull/1003#issuecomment-"
REPO = "https://github.com/ganjmeng/ComfyArt"
REPLAY_REV = "e60bace1d98b3b44596eca9816aa862d45a9fbd3"
REPLAY = "qa/offline1002-main-browser-9db9275"
PREVIEW_SHA = "bbfb2c13705ea811eee65d15e6cf9b64bb23bef731a471891c36d15cadac9115"
VERSION = {"failed": "0f0e9328934e3d35e95f5993c6cfc91b08815e0f",
           "preview": "5cf1a349df79a1c2cbefcfdd9d170c4cabd1e234",
           "finals": "660c402678626972e5214119da0b0d0bfda6edeb"}
LABELS = ("front", "three-quarter", "side")
FAILED_FILES = ("preview-9x16-lineart.png", "final-1-front.png",
                "final-2-three-quarter.png", "final-3-side.png")
PINNED_TITLES = {
    "description": "商品详情页，纯白无缝背景",
    "reference_source": "single_front",
    "source_answer": "B 只上传 1 张正面主图",
    "aspect_answer": "A 1:1 方图（推荐）",
    "final_ratio": "1:1",
    "selected_cells": [1, 2, 3],
}
ASSETS = []


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


def data_url(revision, path, *, view=False):
    path = quote(path, safe="/")
    return f"{REPO}/blob/{revision}/{path}" if view else f"https://raw.githubusercontent.com/ganjmeng/ComfyArt/{revision}/{path}"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def load_media(root, path, revision, sha, pixels, kind, *, size=None):
    raw = (root / path).read_bytes()
    assert digest(raw) == sha, path
    if size is not None:
        assert len(raw) == size, path
    with Image.open(BytesIO(raw)) as image:
        assert image.format == "PNG" and list(image.size) == list(pixels), path
        rgb = image.convert("RGB")
    asset = {"path": path, "archive_commit": revision, "archive_url": data_url(revision, path),
             "sha256": sha, "pixels": list(pixels), "bytes": len(raw), "kind": kind}
    ASSETS.append(asset)
    return asset, rgb


def contact(path, columns, rows):
    tile = 332
    gutter = 15
    stride = tile+gutter
    row_h = max(row[1] for row in rows)
    sheet = Image.new("RGB", (len(columns)*stride+gutter, 49+len(rows)*(row_h+gutter)), "#F2EFE9")
    draw = ImageDraw.Draw(sheet)
    for i, label in enumerate(columns):
        draw.text((gutter+i*stride, 16), label, fill="#192328", font_size=18)
    for index, (images, max_height) in enumerate(rows):
        y = 49+index*(row_h+gutter)
        for i, image in enumerate(images):
            resized = image.copy()
            resized.thumbnail((tile, max_height), Image.Resampling.LANCZOS)
            sheet.paste(resized, (gutter+i*stride+(tile-resized.width)//2, y))
    sheet.save(path, quality=88, optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    root, out = args.archive, args.out
    old_left = {row["file"]: row for row in read_json(root/LOVART/"files-sha256.json")}
    old_failure = {row["path"]: row for row in read_json(root/FAILED/"MANIFEST.json")}
    selected = read_json(root/PAIRS/"MANIFEST.json")
    historic_finals = read_json(root/FINALS/"verdict.json")
    historic_preview = read_json(root/PREVIEW/"verdict.json")
    assert selected["full_2048_finals_found"] is False
    assert historic_preview["sha"] == VERSION["preview"]
    assert historic_finals["sha"] == VERSION["finals"]
    assert historic_finals["preview_task"] == historic_preview["task"]
    assert len(historic_finals["cells"]) == len(selected["cells"]) == 3

    def left(name, kind):
        record = old_left[name]
        return load_media(root, f"{LOVART}/{name}", LOVART_REV, record["sha256"],
                          (record["width"],record["height"]), kind, size=record["bytes"])

    source = left("ma_subject_691.png", "frozen_reference_png")[0]
    left_preview, left_preview_rgb = left("耳机多角度构图线稿九宫格.png", "lovart_preview_original")
    failed, failed_rgb = [], []
    for index, name in enumerate(FAILED_FILES):
        record = old_failure[f"downloads/{name}"]
        assert record["archived_sha256"] == record["source_sha256"] and not record["sanitized_json"]
        media, rgb = load_media(root, f"{FAILED}/downloads/{name}", FAILED_REV,
                                record["source_sha256"], (1440,2560) if index==0 else (2048,2048),
                                "wavespeed_provider_original_failed_case", size=record["bytes"])
        failed.append(media)
        failed_rgb.append(rgb)

    true_preview, true_preview_rgb = load_media(root, f"{PREVIEW}/preview-9x16.png", PREVIEW_REV,
                                               PREVIEW_SHA, (1440,2560), "wavespeed_provider_original_preview",
                                               size=2375268)
    pairs = []
    final_overview_rows = []
    for i, role in enumerate(LABELS, start=1):
        archived = selected["cells"][str(i)]
        old = historic_finals["cells"][str(i)]
        l, r, b = archived["lovart"], archived["ours_extract"], archived["ours_source_board"]
        left_asset, left_image = left(Path(l["path"]).name, "lovart_final_original")
        assert left_asset["sha256"] == l["sha256"]
        right_asset, right_image = load_media(root, r["path"], PAIRS_REV, r["sha256"], r["dimensions"],
                                               "review_board_extract_not_provider_original", size=r["bytes"])
        review_board, board_image = load_media(root, b["path"], b["commit"], b["sha256"], b["dimensions"],
                                               "archived_preview_crop_vs_paid_final_board", size=b["bytes"])
        rectangle = b["extracted_box_pil_exclusive_end"]
        assert ImageChops.difference(right_image, board_image.crop(tuple(rectangle))).getbbox() is None
        assert r["full_2048_paid_final_present"] is False and r["dimensions"] == [1024,1024]
        assert r["archived_final_sha256_from_verdict_json_file_not_in_tree"] == old["final_sha256"]
        assert r["provider_task"] == old["task"]
        pairs.append({
            "cell": i, "role": role,
            "lovart_original": left_asset, "right_extract": right_asset,
            "exact_source_panel": review_board, "source_panel_crop_xyxy_exclusive_end": rectangle,
            "right_extract_pixel_equal_to_archived_board": True,
            "provider_original_available": False, "provider_original_reported_sha256": old["final_sha256"],
            "provider_original_reported_pixels": [2048,2048], "historical_provider_task": old["task"],
            "historical_selected_cell_input_sha256": old["crop_sha256"],
            "historical_final_prompt_sha256": old["prompt_sha256"],
        })
        final_overview_rows.append(([left_image, failed_rgb[i], right_image], 260))

    receipt = {
        "schema": 1, "skill": "universal-multi-angle-grid", "rank": 1, "issue": 1002, "pr": 1003,
        "frozen_brief": PINNED_TITLES,
        "lovart": {"project": "2w49x952qnls", "same_reference_reply": "这是同一张产品正面参考图，请沿用已选的1:1默认流程继续。",
                   "source": source, "preview": left_preview, "preview_past_credits": 17,
                   "finals_past_credits": 57, "total_past_credits": 74,
                   "manifest": data_url(LOVART_REV, f"{LOVART}/manifest.md", view=True)},
        "stages": {
            "scripted_failure": {
                "code": VERSION["failed"], "history": "HOLD", "route": "scripted application toolchain",
                "live_llm_calls": 0, "historical_accepted_image_tasks": 4, "historical_usd": "0.2763",
                "original_count": len(failed), "originals": failed,
                "findings": ["Rendered/shaded instead of lineart", "Cell 7 repeats front instead of top-down",
                             "Final 2 reverses its delivered panel direction", "Observed yoke, cup, and finish differences"],
                "report": data_url(FAILED_REV, f"{FAILED}/PAID.md", view=True), "historical_design": QA+"6935486159",
            },
            "qualified_preview": {
                "code": VERSION["preview"], "historical_product": "PASS_PREVIEW_ONLY",
                "historical_qa": "HOLD_AGAINST_PLAN_CELL_2_HANDEDNESS",
                "route": "scripted toolchain", "live_llm_calls": 0, "historical_accepted_image_tasks": 1,
                "historical_usd": "0.1035", "provider_task": historic_preview["task"], "original": true_preview,
                "criteria": {"numbered_3x3": True, "thin_lineart": True, "top_down_cell_7": True},
                "remaining": ["Cell 2 deviates from planned orientation", "Cells 2/6/9 read similarly"],
                "historical_product_comment": QA+"6951304159", "historical_qa_comment": QA+"6950492878",
                "verdict": data_url(PREVIEW_REV, f"{PREVIEW}/verdict.json", view=True),
            },
            "qualified_finals": {
                "code": VERSION["finals"], "historical_product": "PASS_HISTORICAL_SCRIPTED_FINAL_EFFECTS_ONLY",
                "historical_qa": "HOLD_RETAINED", "route": "scripted toolchain, harness-supplied panel_content",
                "live_llm_calls": 0, "historical_accepted_image_tasks": 3, "historical_usd": "0.1728",
                "accepted_preview_sha256": PREVIEW_SHA, "available_extract_count": len(pairs),
                "available_provider_final_original_count": 0, "pairs": pairs,
                "all_three_follow_own_selected_preview_direction": True,
                "cell_2_matches_lovart_facing": False,
                "qa_remaining": ["Cell 1/2 tight framing and off-white background",
                                 "Cell 2 tonal depth is darker than source", "Cell 3 flat headband stub"],
                "historical_product_comment": QA+"6954371860", "historical_qa_comment": QA+"6953675002",
                "paired_assets_manifest": data_url(PAIRS_REV, f"{PAIRS}/MANIFEST.json", view=True),
                "historical_verdict": data_url(FINALS_REV, f"{FINALS}/verdict.json", view=True),
            },
        },
        "merged_scope": {"head": "1fe5844cf38f20f8da00ff10440ffe4292dfa070",
                         "merged_commit": "872fecaf3b610d27fe5ca2626fca907578fb2aaa",
                         "verification": "default Chinese workflow through first unconfirmed preview quote",
                         "official_new_image_acceptance": False,
                         "historical_signed_qa": QA+"7073103752"},
        "prior_offline_replay": {"head": "9db927553255a86a232e4efd698da977db7cac9e",
                                 "verified_real_preview_sha256": PREVIEW_SHA,
                                 "mock_finals": 3, "verified_crop_digests": [p["historical_selected_cell_input_sha256"] for p in pairs],
                                 "full_wire": data_url(REPLAY_REV, f"{REPLAY}/full-wire.json", view=True)},
        "new_scope": {"paid_generation_requests": 0, "new_spend_usd": "0",
                      "default_agent_visual_signoff_added": False, "technical_replay_rerun": False,
                      "historical_acceptance_count_increment": 0},
    }
    write_json(out/"receipt.json", receipt)

    file_pins = [{ "path": "../../"+asset["path"], "sha256": asset["sha256"],
                   "pngPixels": asset["pixels"], "evidenceKind": asset["kind"]}
                 for asset in ASSETS]
    checks = {
        "frozen_brief.selected_cells": [1,2,3],
        "lovart.source.sha256": source["sha256"],
        "lovart.total_past_credits": 74,
        "stages.scripted_failure.history": "HOLD",
        "stages.scripted_failure.original_count": 4,
        "stages.scripted_failure.historical_usd": "0.2763",
        "stages.qualified_preview.historical_product": "PASS_PREVIEW_ONLY",
        "stages.qualified_preview.original.sha256": PREVIEW_SHA,
        "stages.qualified_preview.historical_usd": "0.1035",
        "stages.qualified_finals.historical_product": "PASS_HISTORICAL_SCRIPTED_FINAL_EFFECTS_ONLY",
        "stages.qualified_finals.historical_qa": "HOLD_RETAINED",
        "stages.qualified_finals.available_extract_count": 3,
        "stages.qualified_finals.available_provider_final_original_count": 0,
        "stages.qualified_finals.historical_usd": "0.1728",
        "stages.qualified_finals.cell_2_matches_lovart_facing": False,
        "merged_scope.official_new_image_acceptance": False,
        "new_scope.paid_generation_requests": 0,
        "new_scope.new_spend_usd": "0",
        "new_scope.historical_acceptance_count_increment": 0,
    }
    for i in range(3):
        base = f"stages.qualified_finals.pairs.{i}"
        checks[base+".right_extract_pixel_equal_to_archived_board"] = True
        checks[base+".provider_original_available"] = False
    write_json(out/"evidence-fragment.json", {"files": file_pins, "receipts": [
        {"path": "../1003-multi-angle-historical-stages/receipt.json", "checks": checks}
    ]})

    contact(out/"preview-compare.jpg", ("Lovart original", "0f0e9328 / paid HOLD", "5cf1a349 / paid lineart"),
            [([left_preview_rgb, failed_rgb[0], true_preview_rgb], 460)])
    contact(out/"finals-compare.jpg", ("Lovart / originals 1-3", "0f0e9328 / paid HOLD 1-3",
            "660c4026 / 1024 px board extracts"), final_overview_rows)
    print(f"Verified {len(ASSETS)} existing PNGs and three pixel-exact board extracts; wrote only small previews and JSON.")


if __name__ == "__main__":
    main()
