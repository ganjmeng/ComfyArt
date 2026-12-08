"""Verify and compare the archived Loomi role pairs at their actual delivery stages."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


FONTS = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
PALETTE = {"page": "#f4efea", "ink": "#26202b", "subtle": "#635851", "line": "#dbcbbe"}
LEFT = {
    "product": ("product-input.png", "fc5b929f447fd698f7496913d63a37ce614589888d50186fd3d410bfcc181165", (960, 970), "RGB"),
    "master": ("result-02.png", "1a6e6ecab7ee07d53c3e9cf668d0f9c0d9e45546c9b06e63e64ac4dc82241c15", (1080, 1920), "RGB"),
    "background": ("result-03.png", "28bab383ce7bd3a1d60824585fba1680c46c71f13c851439cd31a861f9dd3edb", (1080, 1920), "RGB"),
    "top": ("result-04.png", "c270f3241f69347f6bc9e875f7d4e6993111ac15850e724c3ed64a7d4dff25df", (2048, 688), "RGBA"),
    "side": ("result-06.png", "69fe37487934fb7e29b372b8187d2d430e2f2be5fa36645e6206749b1aac8207", (1024, 2048), "RGBA"),
    "bottom": ("result-05.png", "43d5c096491d2638b904e05de4dabafdbea2d779fa68a542be7bca6f5f09431f", (2048, 688), "RGBA"),
    "terminal": ("result-page.png", "3a01064dc8d2d9bf67506562b74af98304a75fe6e62c4b75653bb38062dd56f7", (1920, 1072), "RGB"),
}
RIGHT = {
    "master": ("paid-master-original.png", "5b6fe39a9f317c10fe46a30446397f0583d84569d075fb0074ce7e635664cf64", (1440, 2560), "RGB"),
    "background": ("supplier-original.png", "056c5e2e249019582376a204dd17ab486431a308daf64284417341229c30fbb2", (1536, 2752), "RGB"),
    "top": ("top-native-sticker.png", "7abbd83fa0b428114a6e8d9bd887551bec6240983bbde1dd3f521a4e6eaa5c3d", (1920, 640), "RGBA"),
    "side": ("side-native-sticker.png", "4fe4fe746af7746f6f0f996c1056a9ba24b42abee936819048ebb05bf1952017", (1024, 2048), "RGBA"),
    "bottom": ("bottom-native-sticker.png", "ce57b1608c54e6bc8ddbc7be3ea6a1f142ff6b7dd0c29e3f54d267c5a25194a7", (1920, 640), "RGBA"),
    "native": ("loomi-mobile-reflow-1x.png", "118b05170b904ddcfc72895d3b05892df099b358fde035ff1fd3922d9f9ebfe7", (1152, 2048), "RGBA"),
}
SIDE_ROI = {"Lovart": (195, 1180, 888, 1354), "ComfyArt": (90, 1194, 936, 1378)}
COPY = {
    "top": ["Loomi", "双11直播大促", "宝蓝印花T恤·直播专属价"],
    "side": ["双11", "到手价", "进直播间看"],
    "bottom": ["七天无理由退换"],
}
ACTUAL_RIGHT_SIDE_SLOT = (884, 1248, 234, 468)
CTA_COMPARISON_WIDTH = 79


def verify(path, spec):
    filename, expected, size, mode = spec
    assert sha256(path.read_bytes()).hexdigest() == expected, (filename, path)
    with Image.open(path) as image:
        assert image.size == size and image.mode == mode and image.format == "PNG", path
        meta = {"archive_filename": filename, "sha256": expected, "pixels": size, "png_mode": mode}
        if mode == "RGBA":
            alpha = image.getchannel("A")
            levels = alpha.histogram()
            total = image.width * image.height
            meta["alpha"] = {
                "zero": levels[0], "partial": total - levels[0] - levels[255], "opaque": levels[255],
                "extrema": alpha.getextrema(), "nonzero_bbox_xyxy": alpha.getbbox(),
                "visible_128_plus_bbox_xyxy": alpha.point(lambda value: 255 if value >= 128 else 0).getbbox(),
            }
        return image.copy(), meta


def cta_marks(original, roi, width):
    scale = width / original.width
    preview = original.resize((width, round(original.height * scale)), Image.Resampling.LANCZOS)
    x0, y0, x1, y1 = (round(value * scale) for value in roi)
    sub = np.asarray(preview.crop((x0, y0, x1, y1)))
    r, g, b, a = np.moveaxis(sub, -1, 0)
    yy, xx = np.nonzero((r >= 226) & (g >= 178) & (b >= 90) & (a >= 180))
    assert len(yy) > 20
    return preview, {
        "source_manual_roi_xyxy": roi,
        "preview_canvas_pixels": preview.size,
        "preview_roi_xyxy": (x0, y0, x1, y1),
        "warm_light_ink_bbox_xyxy": (int(x0 + xx.min()), int(y0 + yy.min()), int(x0 + xx.max() + 1), int(y0 + yy.max() + 1)),
        "warm_light_ink_height_px": int(yy.max() - yy.min() + 1),
        "warm_light_ink_pixels": int(len(yy)),
    }


def paste_fit(sheet, source, box, matte=None):
    x, y, w, h = box
    image = source.copy()
    scale = min(w / image.width, h / image.height)
    image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    if matte:
        ImageDraw.Draw(sheet).rectangle((x, y, x + w - 1, y + h - 1), fill=matte)
    pos = (x + (w - image.width) // 2, y + (h - image.height) // 2)
    sheet.paste(image, pos, image.getchannel("A") if image.mode == "RGBA" else None)


def text(draw, pos, value, size=17, color=None):
    draw.text(pos, value, font=ImageFont.truetype(FONTS, size, index=2), fill=color or PALETTE["ink"])


def comparison_stickers(left, right, out):
    sheet = Image.new("RGB", (910, 844), PALETTE["page"])
    draw = ImageDraw.Draw(sheet)
    text(draw, (22, 12), "Loomi 直播贴片 · 同阶段原件与现用贴片", 25)
    text(draw, (22, 54), "Lovart 历史实付 PNG", 19)
    text(draw, (468, 54), "ComfyArt 原生 PNG · 同一现用侧贴", 19)
    for y, h, role, heading in [(91, 128, "top", "顶贴 · 品牌、大促和商品"), (250, 429, "side", "侧贴 · 双11 / 到手价 / 进直播间看"),
                                (709, 101, "bottom", "底贴 · 七天无理由退换")]:
        if role != "top":
            text(draw, (22, y - 28), heading, 15, PALETTE["subtle"])
        for x, original in ((22, left[role]), (468, right[role])):
            paste_fit(sheet, original, (x, y, 420, h), "#e3d6cc")
        if role == "side":
            for x, source in ((346, left[role]), (792, right[role])):
                small = source.resize((CTA_COMPARISON_WIDTH, CTA_COMPARISON_WIDTH * 2), Image.Resampling.LANCZOS)
                ImageDraw.Draw(sheet).rectangle((x - 4, y + 137, x + 82, y + 308), fill="#33292c")
                sheet.paste(small, (x, y + 143), small.getchannel("A"))
                text(draw, (x + 2, y + 313), "79 px 槽位", 12, PALETTE["subtle"])
    text(draw, (23, 820), "灰米色和深底仅用于透明贴片审图。同列各 PNG 单独交付。", 14, PALETTE["subtle"])
    sheet.save(out, quality=92, optimize=True)


def composition_stages(left, right, out):
    sheet = Image.new("RGB", (1030, 942), PALETTE["page"])
    draw = ImageDraw.Draw(sheet)
    text(draw, (20, 13), "Loomi 商品与交付阶段 · Product and stage comparison", 26)
    text(draw, (20, 62), "① 历史合成母版 · 可直接对照", 19)
    text(draw, (529, 62), "② 历史无字背景 · 可直接对照", 19)
    for x, asset, label in [
        (20, left["master"], "Lovart · 1080×1920"), (273, right["master"], "ComfyArt · 1440×2560"),
        (529, left["background"], "Lovart · 1080×1920"), (782, right["background"], "ComfyArt · 1536×2752"),
    ]:
        text(draw, (x, 96), label, 14, PALETTE["subtle"])
        paste_fit(sheet, asset, (x, 120, 227, 395))
    draw.line((20, 541, 1009, 541), fill=PALETTE["line"], width=2)
    text(draw, (20, 563), "③ 后续保留的证据 · 交付范围不同", 19)
    text(draw, (20, 599), "Lovart 末页 · 画布上的三张独立贴片", 15)
    text(draw, (621, 599), "ComfyArt · 当前重排", 14)
    terminal = left["terminal"].crop((405, 40, 1840, 705))
    paste_fit(sheet, terminal, (20, 626, 581, 269))
    paste_fit(sheet, right["native"], (621, 626, 150, 267))
    text(draw, (797, 599), "冻结商品图", 14)
    paste_fit(sheet, left["product"], (789, 626, 214, 211))
    text(draw, (20, 910), "主商品是宝蓝圆领 T 恤。胸前矩形印花可辨为左眼与右侧剪影；两侧背景没有促销文字。", 15, PALETTE["subtle"])
    sheet.save(out, quality=92, optimize=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("left_archive", "right_stickers", "right_master", "right_background", "right_native", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=False)
    left_meta, right_meta = {}, {}
    left, right = {}, {}
    for role, spec in LEFT.items():
        left[role], left_meta[role] = verify(args.left_archive / spec[0], spec)
    for role, spec in RIGHT.items():
        path = args.right_stickers / spec[0] if role in COPY else getattr(args, f"right_{role}")
        right[role], right_meta[role] = verify(path, spec)
    assert right_meta["native"]["alpha"]["opaque"] == 1152 * 2048
    assert all(left_meta[role]["alpha"]["zero"] and right_meta[role]["alpha"]["zero"] for role in COPY)
    compare = {}
    for label, image in (("Lovart", left["side"]), ("ComfyArt", right["side"])):
        compare[label] = {str(width): cta_marks(image, SIDE_ROI[label], width)[1] for width in (1024, CTA_COMPARISON_WIDTH)}
    comparison_stickers(left, right, args.output / "loomi-stickers-direct.jpg")
    composition_stages(left, right, args.output / "loomi-product-stage-comparison.jpg")
    receipt = {
        "scope": {
            "paired_historical_paid": ["master", "text-free background"],
            "paired_component_stage": ["top sticker", "side sticker", "bottom sticker"],
            "left_component_is_paid_original": True,
            "right_component_is_native_source_sticker": True,
            "left_first_direction_board_has_no_same_stage_right_asset_in_paired_receipts": True,
            "left_post_component_combined_master_found": False,
            "right_only_later_assembled_native_placement": ACTUAL_RIGHT_SIDE_SLOT,
            "paid_right_background_exact_size_hold": True,
            "actual_douyin_player_placement_observed": False,
        },
        "reference_product": "royal-blue crew-neck T-shirt, rectangular chest print, left-side eye and walking figures",
        "verified_manual_copy_on_both_independent_sets": COPY,
        "cta_light_ink_probe": {
            "notes": "position and measurements describe the standalone alpha assets at equal width",
            "definition": "RGB channels R >= 226, G >= 178, B >= 90 and alpha >= 180 in fixed transcribed CTA region",
            "measurements": compare,
        },
        "left": left_meta,
        "right": right_meta,
        "new_supplier_calls": 0,
        "new_spend_usd": "0",
    }
    (args.output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
