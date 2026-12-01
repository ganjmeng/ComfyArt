"""#1049: Auto text_to_image routing for packaging/label renders with explicit or CJK copy.

Offline unit tests ($0). Verifies that packaging renders carrying printed copy or CJK
brand/spec text route to poster_text (openai/gpt-image-2.6-flare/text-to-image) instead of
being hijacked into anime_art (Midjourney) by decorative illustration cues or into logo
(Recraft V3) by secondary wordmark/seal cues, while pure logos, pure illustrations, and
textless packaging keep their existing routing.
"""
from __future__ import annotations

import pytest

from ComfyArt.api import auto_models, wavespeed

FLARE_T2I = "openai/gpt-image-2.6-flare/text-to-image"
MIDJOURNEY = "midjourney/text-to-image"
RECRAFT = "recraft-ai/recraft-v3"

# Real frozen prompts captured on ports 8983 / 8982 / 8981 (issue #1049).
PROMPT_8983 = '--- step[0]: 阶段一：栖木咖啡 QIMU 自立拉链袋主视觉包装效果图（3:4） ---\ntool: generate_image\naspect_ratio: 3:4\ncount: 1\nskill: packaging-design-director\nmodel: None\nprompt:\nProfessional packaging design render of a stand-up coffee pouch with a resealable zipper, 250g medium roast whole bean coffee for a brand called "栖木咖啡 QIMU COFFEE". Warm, natural, handmade character aimed at urban office workers aged 25-35. Matte kraft-paper-look flexible pouch with a subtle natural fiber texture, soft rounded corners, a matte dark olive-green label panel across the upper third, and a small warm terracotta accent band. Front of pack: a simple hand-drawn line illustration of a coffee branch with leaves and cherries, printed in warm terracotta and cream ink, centered in the lower two thirds. Brand lockup at the top: Chinese characters "栖木咖啡" in a warm humanist serif, with "QIMU COFFEE" in small spaced uppercase letters beneath it. Small text lines on the front: "中度烘焙 MEDIUM ROAST" and "250g 咖啡豆 WHOLE BEAN". Clean studio product photography, soft diffused daylight from the upper left, gentle shadow on a warm off-white plaster background, straight-on eye-level view, slight three-quarter turn so the side gusset and the zipper top are visible, crisp print detail, no extra logos, no clutter, no watermark.'
PROMPT_8982 = '--- step[0]: 阶段一：自立拉链袋正面主视觉（3:4） ---\ntool: generate_image\naspect_ratio: 3:4\ncount: 1\nskill: packaging-design-director\nmodel: None\nprompt:\nPackaging design, front of a stand-up zipper pouch for specialty coffee beans. Brand: 栖木咖啡 QIMU COFFEE. Product: 250g medium roast whole bean coffee. Warm, natural, handmade character for urban office workers aged 25-35. Matte kraft-paper-look pouch with a real zipper top and a bottom gusset, photographed straight on, centered, soft daylight, plain warm off-white studio background, subtle soft shadow. Front layout: a hand-drawn ink illustration of a small tree with roots and a perched bird, printed in a warm earthy tone; above it the Chinese brand name 栖木咖啡 in a warm serif typeface, below it QIMU COFFEE in small spaced capitals; a thin hand-drawn rule; then the product line 中度烘焙 咖啡豆 and the weight 250g in small clean type; a small round hand-stamped seal mark with the character 栖. Generous negative space, calm editorial composition, tactile uncoated paper texture, letterpress feel, no extra text, no clutter.'
PROMPT_8981 = '{\n  "steps": [\n    {\n      "text": "阶段一：栖木咖啡 250g 自立拉链袋正面主视觉（3:4）",\n      "tool": "generate_image",\n      "arguments": {\n        "prompt": "Packaging design render, front view of a 250g stand-up coffee pouch with a resealable zipper top and a matte kraft-paper-look finish, standing upright on a plain warm off-white studio background with soft natural daylight and a gentle shadow. Warm, natural, handmade brand mood for urban office workers aged 25-35. Front panel layout: a small hand-drawn line illustration of a bird perched on a coffee branch at the upper center, below it the brand name in Chinese characters \\"栖木咖啡\\" in a warm hand-lettered serif style, and under it the English wordmark \\"QIMU COFFEE\\" in small spaced capitals. A thin hand-drawn horizontal rule separates the wordmark from a lower block reading \\"中度烘焙\\" and \\"MEDIUM ROAST\\" in small clean type, plus \\"净含量 250g\\" in the bottom corner. Restrained earthy palette of warm cream, soft clay brown and deep coffee brown, with a subtle debossed texture and a small round seal-like badge. Clean, premium, artisanal, photorealistic product photography, sharp focus, no extra text, no clutter.",\n        "skill": "packaging-design-director",\n        "count": 1,\n        "ratio": "3:4"\n      }\n    }\n  ]\n}'


@pytest.mark.parametrize(
    "label,prompt",
    [
        ("8983_hand_drawn_pouch_cjk", PROMPT_8983),
        ("8982_hand_drawn_seal_pouch_cjk", PROMPT_8982),
        ("8981_wordmark_seal_pouch_cjk", PROMPT_8981),
        (
            "en_bottle_label_hand_drawn_copy",
            'Product label design for an amber honey jar with a hand-drawn bee line illustration and text "WILDFLOWERS HONEY 350g"',
        ),
        (
            "en_packaging_cjk_without_copy_kw",
            "Packaging design render of a matte kraft stand-up pouch, hand-drawn leaf illustration, 栖木咖啡 中度烘焙 250g",
        ),
        (
            "zh_packaging_with_copy_and_illustration",
            "咖啡豆包装袋设计，手绘线条插画风格，正面印着「栖木咖啡」和「中度烘焙 净含量 250g」",
        ),
        (
            "zh_gift_box_with_brand_mark_and_copy",
            "茶叶礼盒包装设计，含圆形印章徽标，主标题「山雾乌龙」，副标题「明前特级 150g」",
        ),
    ],
)
def test_packaging_with_copy_routes_to_poster_text_flare(label, prompt):
    cfg = wavespeed.load_config()
    choice = auto_models.choose("text_to_image", prompt, None, cfg)
    assert choice["auto"] is True, label
    assert choice["category"] == "poster_text", (label, choice)
    assert choice["model"] == FLARE_T2I, (label, choice)


@pytest.mark.parametrize(
    "prompt",
    [
        "Minimal logo for a tea brand",
        "a wordmark for a cafe, flat",
        "flat brand mark of a fox",
        "a monogram emblem, vector",
        "圆形徽标设计",
        "品牌商标，扁平，单色",
        "字标设计，咖啡店",
    ],
)
def test_pure_logos_still_route_to_recraft(prompt):
    cfg = wavespeed.load_config()
    choice = auto_models.choose("text_to_image", prompt, None, cfg)
    assert choice["category"] == "logo", (prompt, choice)
    assert choice["model"] == RECRAFT, (prompt, choice)


@pytest.mark.parametrize(
    "prompt",
    [
        "hand-drawn line illustration of a coffee branch on cream paper",
        "hand drawn ink illustration of a small bird on a tree branch",
        "手绘绘本风格的小狐狸，水彩插画",
        "anime girl under cherry blossoms",
    ],
)
def test_pure_illustrations_still_route_to_midjourney(prompt):
    cfg = wavespeed.load_config()
    choice = auto_models.choose("text_to_image", prompt, None, cfg)
    assert choice["category"] == "anime_art", (prompt, choice)
    assert choice["model"] == MIDJOURNEY, (prompt, choice)


@pytest.mark.parametrize(
    "prompt,expected_category",
    [
        ("Packaging design render of a blank matte coffee pouch, no text, studio photography", "default"),
        ("Stand-up zipper pouch mockup, unlabelled kraft paper, photorealistic studio shot", "default"),
        ("一个极简磨砂牛皮纸咖啡包装袋，棚拍，写实摄影", "photoreal"),
        ("一个牛皮纸咖啡包装袋，无文字，写实摄影", "default"),
    ],
)
def test_textless_packaging_is_not_forced_to_poster_text(prompt, expected_category):
    cfg = wavespeed.load_config()
    choice = auto_models.choose("text_to_image", prompt, None, cfg)
    assert choice["category"] == expected_category, (prompt, choice)


def test_user_named_model_still_overrides_packaging_text():
    cfg = wavespeed.load_config()
    choice = auto_models.choose("text_to_image", PROMPT_8983, MIDJOURNEY, cfg)
    assert choice["auto"] is False
    assert choice["category"] == "user"
    assert choice["model"] == MIDJOURNEY
