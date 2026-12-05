"""#707: declared canvas size for skills whose deliverable is not 1024x1024.

The agent is told the size in the skill text. This module also fills generate_image
when a skill run omits it, and skips the list_models / expand / extra-frame detour
on a single-image skill. It does not choose a model and does not change the #706
identical-call guard.

#982: a skill run with no declared canvas used to submit no size at all, so the
provider's schema default decided the pixels (the $0 audit saw 512x512). Every
unpinned skill now gets the documented 1024x1024 floor below, with the size audit
on; product-specific defaults still belong in OUTPUTS (logo/character are pinned
here) and are listed as open questions in the #982 PR.
"""
from __future__ import annotations

import re

# images: how many separate generate_image calls the skill is built for.
# A single-image skill is exactly one call. pose-fission is one call per shot.
#
# #979: the deliverable is now per TEMPLATE (#911 comment 6872615903), not per skill.
# A row may carry `stages` (ordered delivery stages, each with its own images/size)
# and `presets` (one plan per template id; ids come from src/skills.ts → applyRaw748).
# Flat width/height/ratio/images stay on every row: they are the default template
# and keep #707/#974/#905 consumers working unchanged. `images` is the total across
# stages (brand = 3 + 1), so a staged skill is never a single-image skill.
BRAND_STAGES_979: tuple[dict, ...] = (
    # Stage 1: three different logo direction proposals, 1:1.
    {"width": 1024, "height": 1024, "ratio": "1:1", "images": 3,
     "label": "3 logo direction proposals"},
    # Stage 2: only after the user picks one direction (or says "you decide"):
    # one 16:9 guideline board. Never a landscape single board instead of the set.
    {"width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
     "label": "1 guideline board for the chosen direction", "pause_before": True},
)
PACKAGING_PLAYFUL_STAGES_979: tuple[dict, ...] = (
    {"width": 1536, "height": 2048, "ratio": "3:4", "images": 3,
     "label": "3 single-SKU pack images"},
    {"width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
     "label": "1 range shot"},
)
# #979: product ruling — the template ids below are the ids applyRaw748 keeps from
# the built-in presets (index order of data/skills-748.json). Brand's six templates
# all share the same staged plan; packaging's five templates do not.
BRAND_PRESETS_979: dict[str, dict] = {
    "geometric": {"name": "餐饮服务 / Food Service"},
    "handmade": {"name": "Fashion & Accessories / 服装配饰"},
    "tech": {"name": "Beauty & Personal Care / 美妆个护"},
    "beauty": {"name": "Food & Beverage / 食品饮料"},
    "foodbev": {"name": "Pet Supplies / 宠物用品"},
    "pet": {"name": "Home & Lifestyle / 家居生活"},
}
PACKAGING_PRESETS_979: dict[str, dict] = {
    "eco": {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 1,
        "name": "主款包装设计 / Master Packaging Design",
    },
    "gold": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 3,
        "name": "包装视觉方向 / Packaging Visual Direction",
    },
    "playful": {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 4,
        "stages": PACKAGING_PLAYFUL_STAGES_979,
        "name": "多 SKU 包装系列 / Multi-SKU Packaging Series",
    },
    "panels": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "name": "包装面板与结构示意 / Packaging Panels & Structural Diagram",
    },
    "shelf": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "name": "包装货架展示 / Packaging Shelf Display",
    },
}
# #982: every character template delivers ONE sheet at the ratio the template
# itself declares (src/data/skills-748.json media[]): 1:1 for turnaround /
# outfit / prop, 3:4 for editorial, 16:9 for expression / modeling / basic /
# technical. Design review 6874380577 raised 1:1 from 1024 square; QA HOLD
# 6874585151 aligns it to the provider's real 2K square (2048x2048), while
# 16:9 stays 2048x1152 and editorial is 1536x2048 (2K 3:4).
CHARACTER_PRESETS_982: dict[str, dict] = {
    "turnaround": {"width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
                   "name": "Character Turnaround Sheet"},
    "expression": {"width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
                   "name": "Expression & Pose Sheet"},
    "modeling": {"width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
                 "name": "Modeling Detail Reference Sheet"},
    "outfit": {"width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
               "name": "Outfit / Form Variation Sheet"},
    "prop": {"width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
             "name": "Prop Interaction Sheet"},
    "basic": {"width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
              "name": "Basic Character Sheet"},
    "technical": {"width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
                  "name": "Complete Technical Character Sheet"},
    # Design review 6874380577: 1024 square made the face ~80 px; 1:1 stays for
    # turnaround/outfit/prop at 1536 square, editorial is 3:4 at 2K.
    "editorial": {"width": 1536, "height": 2048, "ratio": "3:4", "images": 1,
                  "name": "Editorial Fashion Sheet"},
}
# #996 / #982: Lovart-measured 1254². ONE switch: set to 1024 for the 1k tier
# (tier-only models: 1254 -> 2k, 1024 -> 1k; see api/wavespeed._resolution).
# flare/edit cannot hit exact pixels, so the row is ratio-locked. Mirror in src/skills.ts.
LOGO_MATERIAL_SIZE_982 = 1254
LOGO_MATERIALS_982: tuple[str, ...] = (
    "brushed metal", "clear glass", "woven fabric / embroidered emblem", "glazed ceramic",
)
RATIO_LOCK = "ratio"


def _out(width: int, height: int, ratio: str, images: int, names: tuple[str, ...],
         *, refs: str = "", calls: list[dict] | None = None, media: str = "",
         images_min: int | None = None, images_max: int | None = None) -> dict:
    row: dict = {"width": width, "height": height, "ratio": ratio, "images": images, "names": names}
    if refs:
        row["refs"] = refs
    if calls:
        row["calls"] = calls
    if media:
        row["media"] = media
    if images_min is not None:
        row["images_min"] = images_min
    if images_max is not None:
        row["images_max"] = images_max
    return row


def _call(width: int, height: int, ratio: str, label: str) -> dict:
    return {"width": width, "height": height, "ratio": ratio, "images": 1, "label": label}


# #982 product ruling (HOLD comment 6874283882): 33 unpinned skills get a typed
# default, not one square. Accepted 1:1 (8), wide 16:9 (7), portrait 3:4 (3),
# multi-ratio packs (3), 9:21 phone (1), 4:3 (1), video stills (6), follow-ref (2),
# multi-asset (3 calls) (2). Typed pixels use the provider's real 2K output
# (QA HOLD 6874585151): 16:9 = 2048x1152, 3:4 = 1536x2048, 4:5 = 1638x2048,
# 9:16 = 1152x2048, 4:3 = 2048x1536, 1:1 = 2048x2048 for character. The design
# table's 1824x1024 was the old 1024-short-side convention.
# Provider 2K canvases an agent-planned row may pick from, one per ratio.
AGENT_PLAN_RATIO_PIXELS: dict[str, tuple[int, int]] = {
    "1:1": (2048, 2048), "16:9": (2048, 1152), "9:16": (1152, 2048),
    "3:4": (1536, 2048), "4:3": (2048, 1536), "4:5": (1638, 2048), "9:21": (880, 2048),
    "2:3": (1366, 2048), "3:2": (2048, 1366),
}

TYPE_OUTPUTS_982: dict[str, dict] = {

    # --- accepted 1:1 (product: keep 1024x1024) ---
    "logo-abstract": _out(1024, 1024, "1:1", 1,
        ("logo-abstract", "极简几何抽象 Logo", "Minimal Geometric Abstract Logo"),
        refs="reference photo (image 1)"),
    "fabric-collage": _out(1024, 1024, "1:1", 1,
        ("fabric-collage", "布艺拼贴画", "Fabric Collage"),
        refs="uploaded refs"),
    "naive-illustration": _out(1024, 1024, "1:1", 1,
        ("naive-illustration", "稚拙手绘插画", "Naive Illustration"),
        refs="uploaded refs"),
    "taobao-product": _out(1024, 1024, "1:1", 4,
        ("taobao-product", "淘宝商品视觉", "Taobao Product Visuals"),
        refs="product image (main image is 1:1)"),
    # --- wide 16:9 (provider 2K: 2048x1152) ---
    "banner-design-director": _out(2048, 1152, "16:9", 1,
        ("banner-design-director", "横幅设计", "Banner Design"),
        refs="uploaded refs; pass every one"),
    # PROVISIONAL 982: page counts pending visual review.
    "ppt-visual": _out(2048, 1152, "16:9", 3,
        ("ppt-visual", "高级感 PPT 视觉", "Premium PPT Visual"),
        refs="uploaded refs; pass every one",
        calls=[_call(2048, 1152, "16:9", "cover"), _call(2048, 1152, "16:9", "section"),
               _call(2048, 1152, "16:9", "comparison")]),
    "product-website": _out(2048, 1152, "16:9", 3,
        ("product-website", "产品网站设计师", "Product Website Designer"),
        refs="uploaded refs; pass every one",
        calls=[_call(2048, 1152, "16:9", "hero"), _call(2048, 1152, "16:9", "spec grid"),
               _call(2048, 1152, "16:9", "supporting section")]),
    # #1137: interior-architectural-visualization left this table for a single 16:9 agent_plan hero in OUTPUTS.
    # --- portrait 3:4 (product: 1024x1360 / 2k) ---
    # PROVISIONAL 982: 4:5 vs 3:4 pending visual review; current 4:5.
    "photo-split-poster": _out(1638, 2048, "4:5", 1,
        ("photo-split-poster", "照片对半抽象海报", "Photo Split Abstract Poster"),
        refs="photo (image 1); keep the photo/geometry split"),
    "yingzao": _out(1536, 2048, "3:4", 1,
        ("yingzao", "营造·在地编辑海报", "Yingzao Local Editorial Poster"),
        refs="photo (image 1); no invented architecture"),
    # #1135: crt-interface left this table for a single 4:3 agent_plan hero in OUTPUTS.
    # --- video skills: still/image-call default only; film uses generate_video/animate_image ---
    # PROVISIONAL 982: still ratio pending visual review; current 3:4.
    "motion-poster-generator": _out(1536, 2048, "3:4", 1,
        ("motion-poster-generator", "动态海报", "Motion Poster"),
        refs="source_image (the static artwork)", media="video"),
    # PROVISIONAL 982: still ratio pending visual review; current 16:9.
    "anim-2d": _out(2048, 1152, "16:9", 1,
        ("anim-2d", "2D动画转换器", "2D Animation Converter"),
        refs="primary visual", media="video"),
    # PROVISIONAL 982: still ratio pending visual review; current 3:4.
    "animated-poster": _out(1536, 2048, "3:4", 1,
        ("animated-poster", "动态海报生成器", "Animated Poster Generator"),
        refs="source artwork", media="video"),
    # --- follow-ref (server reads image 1; see FOLLOW_REF_SIZES) ---
    # --- multi-asset kits (3 calls) ---
    # PROVISIONAL 982: asset set pending visual review; current avatar+cover+1:1.
    "creator-identity": _out(1024, 1024, "1:1", 3,
        ("creator-identity", "创作者视觉识别系统", "Creator Visual Identity System"),
        refs="creator refs",
        calls=[_call(1024, 1024, "1:1", "avatar 1:1"),
               _call(2048, 1152, "16:9", "channel cover 16:9"),
               _call(1024, 1024, "1:1", "social template 1:1")]),
    # PROVISIONAL 982: asset set pending visual review; current 3x 9:16.
    "live-promo-decor": _out(1152, 2048, "9:16", 3,
        ("live-promo-decor", "电商直播素材", "Live Commerce Promo Decor"),
        refs="product/stream refs",
        calls=[_call(1152, 2048, "9:16", "background 9:16"),
               _call(1152, 2048, "9:16", "price tag 9:16"),
               _call(1152, 2048, "9:16", "corner badge 9:16")]),
}

# #982: last-resort neutral floor for a custom/unknown skill that is neither in
# OUTPUTS nor managed by a registered pin. Known unpinned skills are typed in
# TYPE_OUTPUTS_982 instead. The floor follows the page's card semantics (1024
# SHORT side), never the old long-side interpretation that shrank wide/portrait
# outputs; `size_lock` still makes a smaller provider file visible.
FALLBACK_OUTPUT_982: dict[str, int | str] = {"width": 1024, "height": 1024, "ratio": "1:1"}
OUTPUTS: dict[str, dict] = {
    "before-after": {
        "width": 1920, "height": 1080, "ratio": "16:9", "images": 1,
        "names": ("before-after", "前后对比视觉", "Before / After Visuals"),
    },
    "pose-fission": {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 4,
        "names": ("pose-fission", "电商同场景角色姿势裂变", "Same-Scene Pose Fission"),
    },
    "game-art": {
        "width": 1024, "height": 1824, "ratio": "9:16", "images": 1,
        "names": ("game-art", "游戏美术与运营视觉设计", "Game Art & Ops Visuals"),
    },
    "linkedin-banner": {
        "width": 1584, "height": 396, "images": 1,
        "names": ("linkedin-banner", "LinkedIn横幅", "LinkedIn Banner"),
    },
    # #911: clothing-swap follows the person photo (image 1); see FOLLOW_REF_SIZES.
    # This row is only the fallback when image 1's size cannot be read.
    "clothing-swap": {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 1,
        "names": ("clothing-swap", "AI服装换装", "AI Clothing Swap"),
    },
    # #996 / #982: 4 separate 1:1 material studies of the same uploaded logo at
    # Lovart's measured 1254×1254 (product confirmed 2K). Dead presets are gone
    # (#981). Ratio-locked because flare/edit cannot hit exact 1254 pixels.
    # #1052: agent-planned plaza default path (no hardcoded 4x1254 lock or fixed material list).
    # #1081: plaza default path (two-stage strategy lock + single-image Product Lock anchor,
    # agent_plan + no_template_default + no_placeholder_quote + always_confirm).
    "commerce-strategist": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "ask_allow_other": True,
        "refs": "optional ref assets",
        "names": ("commerce-strategist", "电商视觉策略师", "Commerce Visual Strategist"),
    },
    # #1084: plaza default path (two-stage reference analysis + zero-preselect ask_user +
    # textless unified-lighting lifestyle scene, default 3:4 1536x2048, agent_plan).
    "lifestyle-scene": {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "refs": "product image (when provided)",
        "names": ("lifestyle-scene", "电商生活场景设计师", "E-commerce Lifestyle Scene Designer"),
    },
    "logo-material-explorer": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "names": ("logo-material-explorer", "标志材质探索器", "徽标材质探索器", "Logo Material Explorer"),
    },
    # #982: eight templates, eight plans (collection entry).
    # #1075: plaza default is general agent_plan (no_template_default + no_placeholder_quote + always_confirm);
    # default follows ref orientation/ratio via FOLLOW_REF_SIZES, or explicit user ratio via USER_RATIOS / ratio_pixels.
    "style-transfer": {
        "width": 1024, "height": 1024, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "names": ("style-transfer", "自适应风格迁移导演", "Adaptive Style Transfer Director"),
        "refs": "style reference image (and optional content image)",
    },
    # #1080 (#911 #16): single 3:4 (or image-1 aspect) editorial swap via generic agent_plan.
    "person-swap": {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 1,
        "refs": "scene/pose first, then face and outfit",
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "ask_allow_other": True,
        "names": ("person-swap", "电商三图换人", "E-commerce 3-Image Person Swap"),
    },
    # #1078: plaza default is general agent_plan (no_template_default + no_placeholder_quote + always_confirm).
    # ask_allow_other matches #13 marketing-campaign-generator and #33 premium-website:
    # every ask_user question keeps a free-text row and drops preselect / recommended marks.
    "web-product-visual-design": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "ask_allow_other": True,
        "names": ("web-product-visual-design", "Web 产品视觉设计", "Web产品视觉设计", "Web Product Visual Design"),
        "refs": "uploaded refs; pass every one",
    },
    # #1129 (#911 #40): plaza default is general agent_plan (no_template_default + no_placeholder_quote + always_confirm).
    # One 16:9 hero anchor; pixels come from AGENT_PLAN_RATIO_PIXELS. No 3-call pack and no video.
    "restaurant-website": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "media": "image",
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "ask_allow_other": True,
        "refs": "uploaded refs; pass every one",
        "names": ("restaurant-website", "餐厅网站创建器", "Restaurant Website Builder"),
    },
    # #1137 (#911 #44): plaza default is general agent_plan (no_template_default + no_placeholder_quote + always_confirm).
    # One 16:9 living-room hero; pixels come from AGENT_PLAN_RATIO_PIXELS. No 4:3 detail vignette and no 3-image set.
    "interior-architectural-visualization": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "media": "image",
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "ask_allow_other": True,
        "refs": "optional reference image; pass it in refs when provided, otherwise generate from the text alone",
        "names": ("interior-architectural-visualization", "室内与建筑可视化", "Interior & Architectural Visualization"),
    },
    # #1135 (#911 #43): plaza default is general agent_plan (no_template_default + no_placeholder_quote + always_confirm).
    # One 4:3 hero; pixels come from AGENT_PLAN_RATIO_PIXELS. No 3-image or 5-image set and no video.
    "crt-interface": {
        "width": 2048, "height": 1536, "ratio": "4:3", "images": 1,
        "media": "image",
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "ask_allow_other": True,
        "refs": "optional person or product reference; mascot identity anchor only; pass via refs",
        "names": ("crt-interface", "CRT 复古界面", "CRT Retro Interface"),
    },
    # #1054: no template selected is the plaza default path (agent_plan + no_placeholder_quote + always_confirm).
    "character-sheet-design": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "presets": CHARACTER_PRESETS_982,
        "names": ("character-sheet-design", "角色设定表", "Character Sheet Design",
                  "Character Sheet", "真人角色设定与参考板",
                  "Realistic Human Character Design & Reference Sheets"),
    },
    # #979: an industry template keeps its declared stages (presets below).
    # #1019: no template selected is the plaza default path. The skill brief and the
    # user's card answers decide how many images and which ratio each one takes;
    # the row only declares the constraints the shared tools enforce.
    "brand-identity-director": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "exact_size_models": {"t2i": "wavespeed-ai/qwen-image-2.0/text-to-image",
                              "edit": "wavespeed-ai/qwen-image-2.0/edit"},
        "opaque": True,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "presets": {pid: {"stages": BRAND_STAGES_979, "images": 4,
                          "width": 1024, "height": 1024, "ratio": "1:1", **row}
                    for pid, row in BRAND_PRESETS_979.items()},
        "names": ("brand-identity-director", "品牌识别", "Brand Identity", "品牌视觉识别", "Logo System"),
    },
    # #1062: plaza default path (no template selected). Multi-stage poster workflow:
    # 0-cost inquiry gate -> Stage 1 visual direction board -> Stage 2 final key visual.
    "poster-differentiated-compiler": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "refs": "Stage 1 direction board and any user reference images",
        "names": ("poster-differentiated-compiler", "海报设计", "Poster Design"),
    },
    # #1064: plaza default path (no template selected). Cross-platform cover/thumbnail
    # workflow: 0-cost spec gate -> 0-cost composition direction gate -> confirmed generation.
    "cover-design-director": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "refs": "user reference or subject photos when provided",
        "names": ("cover-design-director", "封面设计", "Cover Design Director",
                  "YouTube 缩略图", "YouTube Thumbnail"),
    },
    # #979: five templates, five plans (collection entry).
    # #1047: no template selected is the plaza default path. The skill brief and the
    # user's card answers decide how many images and which ratio each one takes;
    # the row only declares the constraints the shared tools enforce.
    # #1056 (#911 #6): agent-planned Meta paid-social creative workflow (no fixed 3-call pack / pixel lock).
    "meta-ads-creative-director": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "names": ("meta-ads-creative-director", "Meta广告创意", "Meta Ads Creative", "Meta 投放创意"),
    },
    # #1060 (#911 #7): agent-planned Product TVC workflow (Product Truth Gate -> anchor -> scene/cast -> storyboard/video).
    "product-tvc-advertisement-generator": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "media": "video",
        "names": ("product-tvc-advertisement-generator", "产品广告片", "Product TVC Advertisement",
                  "Product Commercial", "电商产品图", "E-commerce Product Images"),
    },
    # #1073 (#911 #13): agent-planned platform-native marketing campaign workflow
    # (Turn 1 0-cost intake -> Turn 2 product truth anchor + review -> Turn 3 differentiated direction boards + pick -> Turn 4 production).
    "marketing-campaign-generator": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "ask_allow_other": True,
        "refs": "brand/product refs, same on every call",
        "names": ("marketing-campaign-generator", "营销活动生成器", "营销战役生成器", "Marketing Campaign Generator"),
    },
    # #1131 (#911 #41): plaza default is one picture-book crayon still.
    # Turn 1 is a zero-preselect ask_user (ratio / paper / line color); then one confirmed image.
    # Default canvas is 3:4; pixels come from AGENT_PLAN_RATIO_PIXELS, never a hardcoded pair.
    "crayon-sketch": {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 1,
        "media": "image",
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "ask_allow_other": True,
        "refs": "optional subject reference (image 1); pass it in refs when provided",
        "names": ("crayon-sketch", "潦草蜡笔画风", "Rough Crayon Sketch"),
    },
    # #1086 (#911 #19): agent-planned e-commerce promotional branding workflow
    # (Turn 1 zero-preselect alignment -> 2K core promo KV -> optional multi-ratio/chrome extension).
    "promo-ecommerce": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "names": ("promo-ecommerce", "电商促销主视觉", "E-commerce Promo Key Visual",
                  "Ecommerce Promotional Branding", "电商大促视觉"),
    },
    # #1070 (#911 #12): agent-planned Screenshot -> Flash-Cut Video workflow
    # (STEP 0 strict 16:9 frame gate -> Stage 1 4 experimental style stills + mandatory pick -> Stage 2 flash-cut clips).
    "flash-cut-video": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "refs": "landscape 16:9 screenshot",
        "media": "video",
        "names": ("flash-cut-video", "截图闪剪视频", "Screenshot → Flash-Cut Video", "Screenshot Flash-Cut Video"),
    },
    # #1127 (#911 #38): plaza default is general agent_plan. Turn 1 0-cost intake
    # (no logo required) -> Turn 2 storyboard + pacing confirm -> Turn 3 one 16:9
    # static keyframe; video only after a later confirmed video quote_plan.
    "logo-animation": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "media": "video",
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "ask_allow_other": True,
        "refs": "confirmed 16:9 keyframe or logo image (image 1)",
        "names": ("logo-animation", "LOGO动画视频", "Logo Animation Video"),
    },
    # #1068: rednote-cover-maker uses two-turn 0-cost gates (ratio/hook -> visual direction)
    # and confirmed agent_plan generation with no hardcoded 3-call multi-ratio pack or model pin.
    "rednote-cover-maker": {
        "width": 1536, "height": 2048, "ratio": "3:4", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "refs": "uploaded refs (product/person) when provided",
        "names": ("rednote-cover-maker", "小红书封面制作器", "小红书封面制作", "RedNote Cover Maker"),
    },
    # #1066: mobile-app-visual-design uses staged agent planning (0-cost spec gate
    # + 5-state confirmation -> Stage 1 16:9 visual direction boards -> Stage 2 deepening)
    # with no hardcoded 2-call 9:21 lock and no per-skill model pin.
    "mobile-app-visual-design": {
        "width": 2048, "height": 1152, "ratio": "16:9", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        # #1067: Turn 2 is a second zero-cost ask_user (IA + 5-state confirmation) before quote_plan,
        # and every card keeps the free-text row with no recommended marker.
        "staged_ask": True,
        "ask_allow_other": True,
        "refs": "uploaded refs and confirmed direction board on follow-up screens",
        "names": ("mobile-app-visual-design", "移动应用视觉设计", "移动端应用视觉设计", "Mobile APP Visual Design"),
    },
    # #1123 (#911 #33): premium-website plaza default. No hardcoded 2×16:9 pack.
    # Turn 1 is one zero-cost ask_user. With no product photo, the first visual is a
    # 3:2 brand/product anchor picked from ratio_pixels, not the row's 1:1 placeholder.
    # A single direction then delivers about 4 mixed portrait and landscape frames.
    # The row's 1:1 size stays a no_placeholder_quote placeholder and is not the plan.
    "premium-website": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        # Server-side zero-preselection: every question keeps the free-text row and drops （推荐）.
        "ask_allow_other": True,
        "refs": "the brand/product anchor frame (the first product group still), or the user product photo when attached, on later frames",
        "names": ("premium-website", "高端网站艺术总监", "Premium Website Art Director"),
    },
    "packaging-design-director": {
        "width": 2048, "height": 2048, "ratio": "1:1", "images": 1,
        "agent_plan": True,
        "no_template_default": True,
        "no_placeholder_quote": True,
        "ratio_pixels": AGENT_PLAN_RATIO_PIXELS,
        "exact_size_models": {"t2i": "wavespeed-ai/qwen-image-2.0/text-to-image",
                              "edit": "wavespeed-ai/qwen-image-2.0/edit"},
        "opaque": True,
        "always_confirm": True,
        "confirm_ttl_s": 600,
        "presets": PACKAGING_PRESETS_979,
        "names": ("packaging-design-director", "包装设计", "Packaging Design",
                  "品牌包装设计系统", "Brand Packaging Design System"),
    },
}
OUTPUTS.update(TYPE_OUTPUTS_982)
# #982 design 6874380577: these values are PROVISIONAL and must be reviewed
# visually before they become a product contract. The rows stay so the pipeline
# has a deterministic default, but run_hint and the skill read say so.
PROVISIONAL_982: dict[str, str] = {
    "photo-split-poster": "4:5 vs 3:4 pending visual review; current 4:5",
    "ppt-visual": "page count pending visual review; current 3",
    "product-website": "page count pending visual review; current 3",
    "motion-poster-generator": "still ratio pending visual review; current 3:4",
    "anim-2d": "still ratio pending visual review; current 16:9",
    "animated-poster": "still ratio pending visual review; current 3:4",
    "creator-identity": "asset set pending visual review; current avatar+cover+1:1",
    "live-promo-decor": "asset set pending visual review; current 3x 9:16",
}
for _provisional_sid, _provisional_note in PROVISIONAL_982.items():
    OUTPUTS[_provisional_sid]["provisional"] = _provisional_note

_BY_NAME = {n.casefold(): sid for sid, row in OUTPUTS.items() for n in row["names"]}
# #911: staged/interactive delivery has no fixed output row or total count.
MULTI_ANGLE = "universal-multi-angle-grid"
_BY_NAME.update({name.casefold(): MULTI_ANGLE for name in
                 (MULTI_ANGLE, "多角度图像生成器", "Multi-Angle Image Generator")})
_DETOUR = frozenset({"list_models", "expand_image", "create_frame"})


def resolve(name: object) -> str | None:
    key = str(name or "").strip().casefold()
    return _BY_NAME.get(key)


def output_of(name: object) -> dict | None:
    sid = resolve(name)
    return OUTPUTS.get(sid) if sid else None


# #979: rows whose plan depends on the selected template / delivery stage.
PRESET_PLAN_SKILLS = frozenset(
    sid for sid, row in OUTPUTS.items() if row.get("presets") or row.get("stages")
)
# #982: rows whose default delivery is a set of calls, each with its own canvas
# (ratio packs, phone screens, multi-asset kits). Flat row fields = call 1.
CALL_PLAN_SKILLS = frozenset(sid for sid, row in OUTPUTS.items() if row.get("calls"))
# #982: the six video skills. Their image call is a still/storyboard only; the
# film itself is generate_video / animate_image, so they are never single-image.
VIDEO_SKILLS = frozenset(sid for sid, row in OUTPUTS.items() if row.get("media") == "video")


def call_plan(sid: str, ratio: object = "", width: object = 0, height: object = 0) -> dict:
    """#982: the effective call for one generate_image of a multi-call default.

    An explicit ratio (or a width/height pair the relay already filled) selects the
    matching call; otherwise call 1. The model is told each call's ratio in the
    Output lock, so the pack is reachable without a second table."""
    row = OUTPUTS[sid]
    calls = list(row.get("calls") or [])
    if not calls:
        raise KeyError(f"{sid} has no calls")
    chosen = None
    if ratio:
        chosen = next((c for c in calls if str(c.get("ratio")) == str(ratio)), None)
    if chosen is None and width and height:
        chosen = next((c for c in calls
                       if (int(c["width"]), int(c["height"])) == (int(width), int(height))), None)
    if chosen is None:
        chosen = calls[0]
    return {
        "width": int(chosen["width"]),
        "height": int(chosen["height"]),
        "ratio": chosen.get("ratio"),
        "images": int(chosen.get("images") or 1),
        "label": chosen.get("label", ""),
        "index": calls.index(chosen) + 1,
        "calls": calls,
        "total_images": int(row["images"]),
    }


def _preset_row(sid: str, preset_id: object = "") -> tuple[str, dict, bool]:
    """(effective template id, plan row, defaulted). No/unknown template → the skill's
    default template (the first one), never a 1024x1024 fallback."""
    row = OUTPUTS[sid]
    presets: dict[str, dict] = row.get("presets") or {}
    if not presets:
        return "", row, True
    key = str(preset_id or "").strip()
    # #1019: a row that declares no_template_default runs its own row when no
    # template is selected. An unknown id still falls back to the first template.
    if row.get("no_template_default") and not key:
        return "", row, True
    if key in presets:
        return key, presets[key], False
    first = next(iter(presets))
    return first, presets[first], True


def plan_for(sid: str, preset_id: object = "", stage: object = 1) -> dict:
    """The effective plan for one generate_image call: template + 1-based stage.

    Returns width/height/ratio/images for that stage, the total across stages, and
    the effective template so the lock can state it. Unknown stage clamps to the
    last stage (never to 1024x1024)."""
    pid, spec, defaulted = _preset_row(sid, preset_id)
    stages = list(spec.get("stages") or OUTPUTS[sid].get("stages") or [])
    total = int(spec.get("images") or OUTPUTS[sid]["images"])
    if stages:
        try:
            n = int(stage or 1)
        except (TypeError, ValueError):
            n = 1
        n = max(1, min(len(stages), n))
        chosen = stages[n - 1]
        total = sum(int(s.get("images") or 1) for s in stages)
    else:
        n, chosen = 1, spec
    return {
        "preset": pid,
        "default_template": defaulted,
        "stage": n,
        "stages": stages,
        "total_images": total,
        "width": int(chosen["width"]),
        "height": int(chosen["height"]),
        "ratio": chosen.get("ratio"),
        "images": int(chosen.get("images") or 1),
    }


# #982 / design 6874380577: the model enums do not name 9:19.5; the supported
# phone frame is 9:21 at 880x2048 (2K long edge). Map the old wording to it so the
# page's RATIOS gate and the size lock do not reject a size-less phone request.
RATIO_ALIASES_982: dict[str, tuple[str, int, int]] = {
    "9:19.5": ("9:21", 880, 2048),
    "9:21": ("9:21", 880, 2048),
}


def pixels_for_ratio(ratio: object) -> tuple[int, int] | None:
    """#982 QA HOLD 6874585151: provider 2K output is the source of truth.

    16:9 -> 2048x1152, 3:4 -> 1536x2048, 4:5 -> 1638x2048, 9:16 -> 1152x2048,
    4:3 -> 2048x1536. 1:1 stays 1024x1024 (1K) as the neutral floor. The old
    1824x1024 / 1024x1360 values were the 1024-short-side convention and did not
    match the provider's 2K canvas, so exact size_lock would false-report.
    """
    m = re.fullmatch(r"\s*(\d{1,3}(?:\.\d+)?)\s*[:：]\s*(\d{1,3}(?:\.\d+)?)\s*", str(ratio or ""))
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    if not a or not b:
        return None
    # Measured provider 2K canvases (QA HOLD 6874585151). 1:1 stays 1K (1024).
    known = {
        "1:1": (1024, 1024),
        "16:9": (2048, 1152), "9:16": (1152, 2048),
        "3:4": (1536, 2048), "4:3": (2048, 1536),
        "4:5": (1638, 2048), "5:4": (2048, 1638),
        "9:21": (880, 2048),
    }
    key = f"{a:g}:{b:g}"
    if key in known:
        return known[key]
    long = 2048
    if a >= b:
        return long, max(64, round(long * b / a))
    return max(64, round(long * a / b)), long


def fill_unpinned_fallback(args: dict, skill: object) -> dict:
    """#982: fill the documented floor for a skill that has no declared canvas.

    A call that would otherwise submit no size gets pixels: the neutral 1:1
    default, or the model's explicit ratio at the page's 1024 SHORT side. Explicit
    width+height and a resolution tier win. A registered skill pin owns its size
    (#708/#911), so pinned skills are left untouched.
    """
    skill_id = str(skill or "").strip()
    if not skill_id:
        return args
    from ..api.auto_models import skill_pin
    if skill_pin(skill_id):
        return args
    if args.get("width") and args.get("height"):
        return args
    if args.get("resolution") or args.get("edit_resolution"):
        return args
    ratio = args.get("ratio")
    if ratio:
        alias = RATIO_ALIASES_982.get(str(ratio).strip())
        if alias:
            args["ratio"], args["width"], args["height"] = alias
        else:
            pixels = pixels_for_ratio(ratio)
            if not pixels:
                return args
            args["width"], args["height"] = pixels
    else:
        args["width"] = int(FALLBACK_OUTPUT_982["width"])
        args["height"] = int(FALLBACK_OUTPUT_982["height"])
        args["ratio"] = str(FALLBACK_OUTPUT_982["ratio"])
    # The page audits the downloaded file; a provider that still returns a small
    # file is reported instead of being silently delivered as the result.
    args["size_lock"] = True
    args.setdefault("skill", skill_id)
    return args


# #979: the lock itself names the template so a relay pass (no user text) can be
# filled the same way. Kept on the single Output-lock line, which #905/#978 already
# strip before reading the user's own words.
_TEMPLATE_ID_RE = re.compile(r"(?:^|\n)Output lock:[^\n]*?\btemplate=([A-Za-z0-9_.-]+)")


def preset_from_text(text: object) -> str:
    m = _TEMPLATE_ID_RE.search(str(text or ""))
    return m.group(1) if m else ""


def accepted_image_counts(name: object, preset_id: object = "") -> tuple[int, int] | None:
    """Inclusive (min, max) delivered-image counts that must not turn red.

    Most skills have min == max == images. Poster allows 1 or 2 (#996 product ruling).
    """
    sid = resolve(name)
    if not sid:
        return None
    if (OUTPUTS.get(sid) or {}).get("agent_plan") and not str(preset_id or "").strip():
        return None  # count follows the plan the agent quotes from the brief and cards
    if sid in PRESET_PLAN_SKILLS:
        n = int(plan_for(sid, preset_id)["images"])
        return n, n
    if sid == MULTI_ANGLE:
        return None  # count depends on the answered composition card
    row = OUTPUTS[sid]
    lo = int(row.get("images_min", row["images"]))
    hi = int(row.get("images_max", row["images"]))
    return lo, hi


def is_single(name: object, preset_id: object = "") -> bool:
    sid = resolve(name)
    if not sid:
        return False
    if sid in VIDEO_SKILLS:
        # #982: a video skill is never a one-shot still skill; its still path may
        # legitimately run more than once (storyboard/style candidates).
        return False
    # A confirmed quote_plan count wins over a row that says images=1.
    # No confirmed quote leaves the row's own rule.
    if _row_images(sid) == 1:
        quoted = confirmed_quote_image_count()
        if quoted is not None:
            return quoted == 1
    counts = accepted_image_counts(name, preset_id)
    return counts == (1, 1)

# #905: a ratio the user wrote in their own message overrides the default.
# One exact size per ratio. A ratio the chat model wrote is ignored; a ratio not in the table falls back.
# #979: brand/packaging are default values too — a ratio the user wrote still wins over
# the template's ratio (the plan's images/stage count is unchanged).
# #905: a reference card sets the ratio only for before-after. Packaging/brand keep
# their template ratio when the user names none (an upload is not a ratio request).
REF_CARD_RATIO = frozenset({"before-after"})
USER_RATIOS: dict[str, dict[str, tuple[int, int]]] = {
    "before-after": {"16:9": (1920, 1080), "4:5": (1024, 1280), "1:1": (1024, 1024), "9:16": (1080, 1920)},
    "brand-identity-director": {"1:1": (1024, 1024), "16:9": (2048, 1152),
                                "4:5": (1024, 1280), "9:16": (1152, 2048)},
    "packaging-design-director": {"3:4": (1536, 2048), "16:9": (2048, 1152), "1:1": (1536, 1536),
                                  "4:5": (1600, 2000), "9:16": (1152, 2048)},
}
# #994: typed values are defaults, not user-ratio locks. These are the image
# ratios represented in the checked-in provider schemas; the FINAL selected provider
# schema is checked again before quote/submit (a whitelist is not runtime proof).
TYPED_USER_RATIOS_994 = {
    "1:1": (1024, 1024), "1:2": (1024, 2048), "2:1": (2048, 1024),
    "1:3": (682, 2048), "3:1": (2048, 682),
    "2:3": (1366, 2048), "3:2": (2048, 1366),
    "3:4": (1536, 2048), "4:3": (2048, 1536),
    "4:5": (1638, 2048), "5:4": (2048, 1638),
    "9:16": (1152, 2048), "16:9": (2048, 1152),
    "9:21": (878, 2048), "21:9": (2048, 878),
    "1:4": (512, 2048), "4:1": (2048, 512),
    "1:8": (256, 2048), "8:1": (2048, 256),
}
for _sid_994 in TYPE_OUTPUTS_982:
    USER_RATIOS[_sid_994] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["style-transfer"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["person-swap"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["crayon-sketch"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["web-product-visual-design"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["restaurant-website"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["interior-architectural-visualization"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["crt-interface"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["rednote-cover-maker"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["mobile-app-visual-design"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["poster-differentiated-compiler"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["cover-design-director"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["logo-animation"] = dict(TYPED_USER_RATIOS_994)
USER_RATIOS["premium-website"] = dict(TYPED_USER_RATIOS_994)

RATIO_REFUSAL_994 = "_ratio_refusal_994"
STRICT_RATIO_994 = "_strict_user_ratio_994"
_EXPLICIT_RATIO_994 = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*[:：]\s*(\d+(?:\.\d+)?)(?![\d.])")


def requested_ratio_994(user_text: object) -> str | None:
    """Read the user's text, never our injected template/default lock. Do not
    skip an unsupported/decimal ratio and silently choose a later default."""
    from fractions import Fraction
    text = own_user_text(user_text)
    for match in _EXPLICIT_RATIO_994.finditer(text):
        if re.search(r"(?:\bnot|不要|不是|别用)\s*$", text[:match.start()], re.I):
            continue
        a, b = map(Fraction, match.groups())
        if a <= 0 or b <= 0:
            return match.group(0)
        ratio = a / b
        # Preserve catalog spelling for e.g. 21:9 (rather than reduced 7:3).
        return next((r for r in TYPED_USER_RATIOS_994 if Fraction(r.replace(":", "/")) == ratio),
                    f"{match.group(1)}:{match.group(2)}")
    for word, ratio in {**_RATIO_WORDS, "square format": "1:1", "square image": "1:1", "portrait orientation": "9:16", "landscape orientation": "16:9"}.items():
        for match in re.finditer(rf"(?<![a-z]){re.escape(word)}(?![a-z])" if word.isascii() else re.escape(word), text, re.I):
            if not re.search(r"(?:\bnot|不要|不是|别用)\s*$", text[:match.start()], re.I):
                return ratio
    return None


def ratio_refusal_994(ratio: str) -> dict:
    options = ", ".join(TYPED_USER_RATIOS_994)
    message = (f"不支持请求的比例 {ratio}，未提交；请选择 {options}。"
               f" / Requested ratio {ratio} is not supported; nothing submitted. Choose {options}.")
    return {"status": "failed", "submitted": False, "generation_succeeded": False,
            "kind": "userRatioUnsupported", "error": message, "user_message": message}


_RATIO_WORDS = {"横版": "16:9", "竖版": "9:16", "方图": "1:1", "正方形": "1:1"}
_RATIO_RE = re.compile(r"(?<![\d.])(\d{1,2})\s*[:：]\s*(\d{1,2})(?![\d.])")
# Text the app adds to the user turn (skill start hint, output lock); never the user's own words.
_INJECTED_RE = re.compile(r"Use the ComfyArt skill [\s\S]*?then follow those instructions\.|Output lock:[^\n]*")
# #978 HOLD: the selected template prompt is also app-added text, not the user's words. Size/ratio parsing
# must not read it: a template's 16:9 must never override the 4:5 the user typed this turn. The markers are
# emitted by api/bot_send.compose_provider_text (keep the two in sync).
TEMPLATE_BLOCK_START = "[ComfyArt selected template]"
TEMPLATE_BLOCK_END = "[/ComfyArt selected template]"
_TEMPLATE_BLOCK_PATTERN = re.escape(TEMPLATE_BLOCK_START) + r"[\s\S]*?" + re.escape(TEMPLATE_BLOCK_END)
TEMPLATE_BLOCK_RE = re.compile(_TEMPLATE_BLOCK_PATTERN + r"[ \t]*\n?")
# A locked brief is app text, same as a selected template: a ratio inside it is not the user's.
LOCKED_BRIEF_START = "[ComfyArt locked brief]"
LOCKED_BRIEF_END = "[/ComfyArt locked brief]"
_LOCKED_BRIEF_RE = re.compile(
    re.escape(LOCKED_BRIEF_START) + r"[\s\S]*?" + re.escape(LOCKED_BRIEF_END) + r"[ \t]*\n?"
)


def own_user_text(text: object) -> str:
    """The user's own words. Strips the skill-start line, Output lock, selected-template
    block, and locked brief the app prepends. Size and pixel parsers must use this
    so a ratio table such as ``1:1 = 2048x2048`` is not treated as pixels the user asked for.
    """
    stripped = TEMPLATE_BLOCK_RE.sub(" ", str(text or ""))
    stripped = _LOCKED_BRIEF_RE.sub(" ", stripped)
    return _INJECTED_RE.sub(" ", stripped)
USER_RATIO_KEY = "_user_ratio"

# #911: skills whose output ratio follows image 1 (the first reference). The
# server reads that image's pixel size and snaps to the closest ratio here
# (api/wavespeed._nearest, the same snap used for a model's aspect_ratio enum;
# the model's own enum snap still runs on submit). One in-limit size per ratio.
# If image 1 cannot be read, the OUTPUTS row (3:4) is used.
FOLLOW_REF_SIZES: dict[str, dict[str, tuple[int, int]]] = {
    "clothing-swap": {
        "1:1": (1536, 1536),
        "4:5": (1600, 2000), "5:4": (2000, 1600),
        "3:4": (1536, 2048), "4:3": (2048, 1536),
        "2:3": (1344, 2016), "3:2": (2016, 1344),
        "9:16": (1152, 2048), "16:9": (2048, 1152),
    },
}
# #982: style-transfer follows the content image (image 1); person-swap follows
# the scene/pose base (image 1). These are the page's card sizes at a 1024 short
# side, so a readable reference never produces a smaller request than main.
FOLLOW_REF_SIZES_982 = {
    # #982 QA HOLD 6874585151: provider 2K is the source of truth. 1:1 stays 1K
    # (1024 square); the other ratios use the provider's 2K output canvas.
    "1:1": (1024, 1024),
    "4:5": (1638, 2048), "5:4": (2048, 1638),
    "3:4": (1536, 2048), "4:3": (2048, 1536),
    "9:16": (1152, 2048), "16:9": (2048, 1152),
}
FOLLOW_REF_SIZES["style-transfer"] = FOLLOW_REF_SIZES_982
FOLLOW_REF_SIZES["person-swap"] = FOLLOW_REF_SIZES_982
# Marker so the relay pass (no image bytes) keeps the ratio the chat loop read.
REF_RATIO_KEY = "_ref_ratio"


def user_ratio(sid: str, user_text: object) -> str | None:
    """The first whitelisted ratio in the user's own text, or None (default size)."""
    if sid in TYPE_OUTPUTS_982:
        requested = requested_ratio_994(user_text)
        return requested if requested in TYPED_USER_RATIOS_994 else None
    table = USER_RATIOS.get(sid)
    if not table:
        return None
    # #978 HOLD: user_text may be the whole provider turn, including our template block; strip it first.
    text = own_user_text(user_text)
    for m in _RATIO_RE.finditer(text):
        r = f"{int(m.group(1))}:{int(m.group(2))}"
        if r in table:
            return r
    for word, r in _RATIO_WORDS.items():
        if word in text and r in table:
            return r
    return None


# A scope word counts only when it modifies the ratio in the same clause.
_CLAUSE_SPLIT = re.compile(r"[，,。；;！!？?\n]|(?<!\d)\.(?!\d)")
_SCOPE_BEFORE = re.compile(
    r"(?:全部|所有|每张)(?:都|用|要|按|成|是)*\s*(?:图|图片|帧|画面)?(?:都|用|要|按|成|是)*\s*$"
    r"|(?i:(?:all|every)(?:\s+(?:images?|frames?))?)\s*$"
)
_SCOPE_AFTER = re.compile(
    r"(?i)^\s*(?:(?:for|on)\s+)?(?:every|all)\s+(?:images?|frames?)\b"
)
_SCOPE_WINDOW = 32
# An ask-card option label ("16:9 · 横版"), not a ratio mentioned in the brief.
_CARD_LABEL_RE = re.compile(r"\s*[·・•]")
# A ratio sitting next to one of these is bound to that frame only.
# "一张" is not a frame binding; "第N张" / "第一张" / "first image" are.
_FRAME_BIND_RE = re.compile(
    r"首屏|首帧|首图|第\s*\d+\s*[张帧]|第\s*[一二三四五六七八九十两]+\s*[张帧]"
    r"|(?<![A-Za-z])hero(?![A-Za-z])"
    r"|(?<![A-Za-z])first\s+(?:image|frame)(?![A-Za-z])"
    r"|(?<![A-Za-z])frame\s+\d+\b",
    re.I,
)
# Wide enough for "The first frame is a 3:2", not the later "every later frame".
_FRAME_BIND_WINDOW = 24
# A whole-line card label: optional short header (画幅：), the ratio, a
# separator, a direction word, then the end of the line. A ratio inside a
# sentence ("做一张 3:4 竖版的图") is not a label.
_LABEL_HEADER_RE = re.compile(r"\s*\S{1,16}\s*[:：]\s*")
_LABEL_TAIL_RE = re.compile(r"(?:\s+|[·・•｜|]\s*)(?:横版|竖版|方图|正方形)\s*")


def is_generic_agent_plan(sid: str) -> bool:
    """agent_plan skills that share this path: not a template plan, not a #982 typed row."""
    row = OUTPUTS.get(sid) or {}
    return bool(row.get("agent_plan")) and sid not in PRESET_PLAN_SKILLS and sid not in TYPE_OUTPUTS_982


def agent_plan_user_ratio_ids() -> list[str]:
    """agent_plan skills registered in USER_RATIOS.

    Derived from the tables, not a fixed roster. A skill such as animated-poster
    or crt-interface joins this list when a branch marks it agent_plan and
    registers it here; nothing else has to name it.
    """
    return sorted(
        sid for sid, row in OUTPUTS.items()
        if row.get("agent_plan") and sid in USER_RATIOS
    )


def _scope_agent_plan_ratio(sid: str, plan: dict | None) -> bool:
    """Per-frame ratio on an agent_plan row with no template selected.

    A selected template keeps that template's user-ratio lock. A preset skill
    that is not in USER_RATIOS (character-sheet) keeps its previous default.
    Any agent_plan skill in USER_RATIOS uses this path, including one that is
    still listed as a typed row until its branch lands.
    """
    row = OUTPUTS.get(sid) or {}
    if not row.get("agent_plan"):
        return False
    if plan is not None and str(plan.get("preset") or ""):
        return False
    if sid in PRESET_PLAN_SKILLS and sid not in USER_RATIOS:
        return False
    return True


def _frame_ratio_pixels(sid: str) -> dict[str, tuple[int, int]]:
    """Pixels for a ratio the model passed. The row table wins; USER_RATIOS
    covers an agent_plan skill that was registered there before it grew a
    ratio_pixels table."""
    row = OUTPUTS.get(sid) or {}
    pixels = row.get("ratio_pixels") or {}
    if pixels:
        return pixels
    if row.get("agent_plan"):
        return dict(USER_RATIOS.get(sid) or {})
    return {}


def _agent_plan_pixels(sid: str) -> dict[str, tuple[int, int]]:
    """Ratios this agent_plan row can emit. The row's table wins on a shared key."""
    row = OUTPUTS.get(sid) or {}
    table = dict(USER_RATIOS.get(sid) or {})
    table.update(row.get("ratio_pixels") or {})
    return table


def _ratios_in_text(text: str, table: dict) -> list[tuple[str, int, int]]:
    found = []
    for match in _RATIO_RE.finditer(text):
        ratio = f"{int(match.group(1))}:{int(match.group(2))}"
        if ratio in table:
            found.append((ratio, match.start(), match.end()))
    return found


def _bound_to_frame(text: str, start: int, end: int) -> bool:
    window = text[max(0, start - _FRAME_BIND_WINDOW):end + _FRAME_BIND_WINDOW]
    return bool(_FRAME_BIND_RE.search(window))


def _clause_bounds(text: str, start: int, end: int) -> tuple[int, int]:
    left, right = 0, len(text)
    for match in _CLAUSE_SPLIT.finditer(text):
        if match.start() < start:
            left = match.end()
        elif match.start() >= end:
            right = match.start()
            break
    return left, right


def _ratio_is_label(text: str, start: int, end: int) -> bool:
    """A first-card option, not a ratio written inside a sentence.

    ``4:5 · 约8秒`` stays a label (middle dot, then a duration or other note).
    A direction-word label must be the whole line: optional ``画幅：`` header,
    the ratio, a separator (space, ·, ｜, |), then 横版/竖版/方图, then the
    line ends.
    """
    if _CARD_LABEL_RE.match(text[end:end + 8]):
        return True
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    if line_end < 0:
        line_end = len(text)
    before = text[line_start:start]
    after = text[end:line_end]
    if before.strip() and not _LABEL_HEADER_RE.fullmatch(before):
        return False
    return _LABEL_TAIL_RE.fullmatch(after) is not None


def _scope_modifies_ratio(text: str, start: int, end: int) -> bool:
    """True when a scope word in this clause modifies the ratio, not a product noun."""
    left, right = _clause_bounds(text, start, end)
    before = text[max(left, start - _SCOPE_WINDOW):start]
    after = text[end:min(right, end + _SCOPE_WINDOW)]
    return bool(_SCOPE_BEFORE.search(before) or _SCOPE_AFTER.search(after))


def agent_plan_named_ratio(sid: str, user_text: object) -> tuple[str | None, bool, bool]:
    """(picked, enforce, frame_only).

    The server enforces a ratio for a first-card option label, or a scope
    word that modifies that ratio in the same clause (全部用 16:9, all images
    16:9, 16:9 for every image). 所有产品 / all my products does not. A frame
    word next to the ratio (首屏, hero, 第N张, 第一张, 第N帧, first frame) wins over a
    scope word in another clause. A bare number is not enforced here;
    apply_generate enforces it only for one image this round on a USER_RATIOS
    skill. A direction word is not a pick.
    """
    table = _agent_plan_pixels(sid)
    text = own_user_text(user_text)
    found = _ratios_in_text(text, table)
    labeled = [item for item in found if _ratio_is_label(text, item[1], item[2])]
    if labeled:
        ratio, start, end = labeled[-1]
        from_label = True
    elif found:
        ratio, start, end = found[0]
        from_label = False
    else:
        return None, False, False
    frame_only = (not from_label) and _bound_to_frame(text, start, end)
    scoped = (not from_label) and (not frame_only) and _scope_modifies_ratio(text, start, end)
    return ratio, from_label or scoped, frame_only


def _user_ratio_hint(sid: str, user_text: object) -> tuple[str | None, bool]:
    """(picked, frame_only) for the output lock.

    A skill outside USER_RATIOS does not get the unbound "on every image"
    sentence. A frame binding or a scope word still names that ratio. The
    lock always lists the row's ratio table.
    """
    picked, enforce, frame_only = agent_plan_named_ratio(sid, user_text) if user_text else (None, False, False)
    if sid not in USER_RATIOS and not frame_only and not enforce:
        return None, False
    return picked, frame_only


def follows_ref(name: object) -> bool:
    sid = resolve(name)
    return bool(sid) and sid in FOLLOW_REF_SIZES


def image_size(data: bytes | None) -> tuple[int, int] | None:
    """Pixel (width, height) of image bytes; None when absent or undecodable."""
    if not data:
        return None
    try:
        import io

        from PIL import Image
        with Image.open(io.BytesIO(data)) as img:
            w, h = img.size
    except Exception:
        return None
    return (int(w), int(h)) if w and h else None


def ref_ratio(sid: str, data: bytes | None) -> str | None:
    """Closest FOLLOW_REF_SIZES ratio to image 1's pixel aspect; None if unreadable."""
    table = FOLLOW_REF_SIZES.get(sid)
    size = image_size(data)
    if not table or not size:
        return None
    from ..api.wavespeed import _nearest
    return _nearest(list(table), size[0] / size[1])


def _row_images(sid: str) -> int | None:
    """The skill row's ``images`` value, or None when the row does not declare one."""
    row = OUTPUTS.get(sid) or {}
    if "images" not in row or row.get("images") is None:
        return None
    try:
        return int(row["images"])
    except (TypeError, ValueError):
        return None


def _confirmed_quote_images() -> int | None:
    """Image steps in this turn's confirmed quote_plan.

    None when this turn has no confirmed quote. A zero from the counter means
    the same thing: there is nothing confirmed to count.
    """
    try:
        from .generation_bind import current_turn_blocks
        from .self_check import confirmed_plan_count
        count = confirmed_plan_count(current_turn_blocks(), "image")
    except Exception:
        return None
    return count or None


def confirmed_quote_image_count() -> int | None:
    """Image count of this turn's confirmed quote_plan, or None when there is none."""
    return _confirmed_quote_images()


def _round_is_single(sid: str, confirmed_images: int | None) -> bool:
    """One image only when a structured count says so.

    The two structured values are the skill row's ``images`` and the confirmed
    quote_plan image count (passed in, or read from this turn). A quote count
    that is present wins. When neither value is available, this is not a
    one-image round. Wording in the user text is not a count.
    """
    if confirmed_images is None:
        confirmed_images = confirmed_quote_image_count()
    row_images = _row_images(sid)
    if confirmed_images is None and row_images is None:
        return False
    if confirmed_images is not None:
        return confirmed_images == 1
    return row_images == 1


def apply_generate(args: dict | None, current_skill: str = "", user_text: str | None = None,
                   ref_image: bytes | None = None, current_preset: str = "",
                   confirmed_images: int | None = None) -> dict:
    """Fill the skill id and its declared pixels.

    #982: skills without a declared canvas (and without a registered pin) get the
    documented 1024x1024 floor instead of submitting no size; explicit pixels/ratio
    still win. Skills managed by a pin keep that pin's size behavior.

    A declared size replaces a square default or a ratio the model invented.
    count stays 1: a multi-shot skill varies the prompt per call, not count.
    #905: user_text is given only where the user's own message is known (the chat
    loop); it sets or clears the USER_RATIO_KEY marker. Without it (the relay),
    only a marker matching the table is kept. A before-after reference with no
    user ratio follows the card inside it.
    #911: a FOLLOW_REF_SIZES skill takes image 1's ratio (ref_image bytes, or the
    marker a previous pass set); unreadable -> the declared fallback row.
    """
    args = dict(args or {})
    raw = str(args.get("skill") or "").strip()
    named = resolve(raw)
    if raw and not named:
        # #982: an unknown/custom skill id must not reach the provider with no size.
        return fill_unpinned_fallback(args, raw)
    sid = named or resolve(current_skill)
    if not sid:
        # #911 / #912: studio-model and ai-model are not in OUTPUTS (no
        # declared canvas). Still pass skill= on generate_image so the call
        # is attributable. Only in that skill's session, only when skill is
        # omitted, and only when the call did not name an explicit model.
        # Do not invent a size, do not use a generic skill_pin hook, and
        # do not fill when the call already names a model.
        from ..api.auto_models import named_or_none
        cur_raw = str(current_skill or "").strip()
        cur = cur_raw.casefold()
        if (
            cur in {"studio-model", "ai-model"}
            and not raw
            and not named_or_none(args.get("model"))
            and not named_or_none(args.get("edit_model"))
        ):
            args["skill"] = cur
            return args
        if cur_raw:
            # #982: a custom/undeclared skill run also gets the floor.
            return fill_unpinned_fallback(args, cur_raw)
        return args
    if sid == MULTI_ANGLE:
        # The relay stage guard owns pixels and selection, not the old static table.
        args["skill"] = sid
        args["count"] = 1
        return args
    row = OUTPUTS[sid]
    if not named:
        args["skill"] = sid
    # #982: a multi-call default (ratio pack / kit / screens) picks the call by
    # explicit ratio or by the pixels the relay already filled; otherwise call 1.
    call = None
    if sid in CALL_PLAN_SKILLS:
        try:
            asked_w = int(args.get("width") or 0)
            asked_h = int(args.get("height") or 0)
        except (TypeError, ValueError):
            asked_w = asked_h = 0
        call = call_plan(sid, args.get("ratio"), asked_w, asked_h)
    # #979: resolve the template before anything else. An explicit arg wins (the relay
    # re-runs this function), then the lock line the client already received, then the
    # skill's default template. Unknown/no template never becomes 1024x1024.
    plan = None
    if sid in PRESET_PLAN_SKILLS:
        requested = str(args.pop("preset", "") or "").strip()
        preset_id = requested or preset_from_text(user_text) or str(current_preset or "").strip()
        stage_raw = args.pop("stage", None)
        if stage_raw is None:
            # The model may pass the stage's pixels instead of stage=N (the lock names both).
            # Use a size that exactly matches one of this template's stages; otherwise stage 1.
            try:
                asked = (int(args.get("width") or 0), int(args.get("height") or 0))
            except (TypeError, ValueError):
                asked = (0, 0)
            _pid, _spec, _ = _preset_row(sid, preset_id)
            _stages = _spec.get("stages") or OUTPUTS[sid].get("stages") or []
            stage_raw = next((i + 1 for i, st in enumerate(_stages)
                              if (int(st["width"]), int(st["height"])) == asked), 1)
        plan = plan_for(sid, preset_id, stage_raw)
    # #994: the authoritative user turn can clear a stale relay marker. A
    # relay without that turn retains the validated marker/refusal, not args.ratio.
    args.pop(STRICT_RATIO_994, None)
    if sid in TYPE_OUTPUTS_982 and sid in USER_RATIOS:
        requested = (requested_ratio_994(user_text) if user_text is not None
                     else str(args.get(USER_RATIO_KEY) or "") or None)
        if user_text is not None:
            args.pop(RATIO_REFUSAL_994, None)
        if requested and requested not in USER_RATIOS[sid]:
            args[RATIO_REFUSAL_994] = ratio_refusal_994(requested)
        if args.get(RATIO_REFUSAL_994):
            return args
    scoped_plan = _scope_agent_plan_ratio(sid, plan)
    keep_model_ratio = False
    picked = None
    if scoped_plan and user_text is not None:
        # Direction words are not a pick. Without a scope word, a ratio the model
        # passed from this row's table is kept and only the pixels are filled.
        # A missing or out-of-table model ratio falls back to the named user ratio.
        named, enforce, frame_only = agent_plan_named_ratio(sid, user_text)
        asked = str(args.get("ratio") or "").strip()
        # Only a card label or a scope word replaces the model's ratio.
        # A number in the text does not, except one image this round for a
        # USER_RATIOS agent_plan skill: then the user's own ratio is enforced.
        # A frame-bound number stays on that frame. Locked brief and template
        # text are already gone from own_user_text, so they never become `named`.
        if (named and not enforce and not frame_only and sid in USER_RATIOS
                and (OUTPUTS.get(sid) or {}).get("agent_plan")
                and _round_is_single(sid, confirmed_images)):
            enforce = True
        if enforce and named:
            picked = named
        elif asked in _frame_ratio_pixels(sid):
            keep_model_ratio = True
        elif named:
            picked = named
    elif scoped_plan:
        marker = str(args.get(USER_RATIO_KEY) or "")
        picked = marker if marker in _agent_plan_pixels(sid) else None
    elif sid in USER_RATIOS:
        # #905: user_text is given only where the user's own message is known (the chat loop); it sets
        # or clears the marker. Without it (the relay), only a marker matching the table is kept.
        if user_text is not None:
            picked = user_ratio(sid, user_text)
            if not picked and ref_image and args.get("refs") and sid in REF_CARD_RATIO:
                # #905: no ratio in the user message, but a reference: follow the card inside it.
                # Decided from pixels on the server (bot/ref_orientation.py); the model has no say.
                from .ref_orientation import reference_ratio
                ref = reference_ratio(ref_image)
                picked = ref if ref in USER_RATIOS[sid] else None
        else:
            picked = str(args.get(USER_RATIO_KEY) or "")
            picked = picked if picked in USER_RATIOS.get(sid, {}) else None
    user_picked = bool(picked)
    if not picked and not keep_model_ratio and sid in FOLLOW_REF_SIZES:
        picked = ref_ratio(sid, ref_image) if ref_image is not None else None
        if picked is None and ref_image is None:
            marker = str(args.get(REF_RATIO_KEY) or "")
            picked = marker if marker in FOLLOW_REF_SIZES[sid] else None
    # Drop incoming markers for every OUTPUTS skill (linkedin-banner may carry a stale
    # _user_ratio; a relay for a non-follow-ref skill must not leak _ref_ratio).
    args.pop(USER_RATIO_KEY, None)
    args.pop(REF_RATIO_KEY, None)
    if user_picked:
        # A skill that already publishes USER_RATIOS keeps those pixels when the
        # user's ratio is the one we apply (scope word, or the model named none).
        # ratio_pixels only supplies a ratio that table does not list.
        user_table = USER_RATIOS.get(sid) or {}
        if picked in user_table:
            w, h = user_table[picked]
        else:
            w, h = _agent_plan_pixels(sid)[picked]
        args["width"], args["height"], args["ratio"] = w, h, picked
        args[USER_RATIO_KEY] = picked
        if sid in TYPE_OUTPUTS_982:
            args[STRICT_RATIO_994] = picked
    elif picked and sid in FOLLOW_REF_SIZES:
        args["width"], args["height"] = FOLLOW_REF_SIZES[sid][picked]
        args["ratio"] = picked
        args[REF_RATIO_KEY] = picked
    else:
        picked = None
    if not picked:
        # #982: a call's own canvas; #979: a preset plan's stage size; otherwise the
        # row's flat default.
        agent = _agent_plan_row(sid, plan)
        asked_ratio = str(args.get("ratio") or "").strip()
        if call:
            width, height, ratio = call["width"], call["height"], call.get("ratio")
        elif agent is not None and asked_ratio in _frame_ratio_pixels(sid):
            # Agent-planned path: each call names its ratio from the declared table.
            # USER_RATIOS supplies the table until the row grows ratio_pixels.
            width, height = _frame_ratio_pixels(sid)[asked_ratio]
            ratio = asked_ratio
        elif agent is not None and row.get("no_placeholder_quote"):
            # #1047: the row's placeholder width/height/ratio/images must not be
            # written into a real quote. Size comes only from a named table ratio
            # (or exact pixels the user stated). Keep any other size the call
            # already wrote; strip the placeholder if it is all that is there.
            width = height = ratio = None
            pw, ph = int(row["width"]), int(row["height"])
            pr = str(row.get("ratio") or "")
            try:
                aw = int(args.get("width") or 0)
                ah = int(args.get("height") or 0)
            except (TypeError, ValueError):
                aw = ah = 0
            ar = str(args.get("ratio") or "").strip()
            if aw == pw and ah == ph and ar in ("", pr):
                args.pop("width", None)
                args.pop("height", None)
                if ar == pr:
                    args.pop("ratio", None)
        elif plan:
            width, height, ratio = plan["width"], plan["height"], plan.get("ratio")
        else:
            width, height, ratio = int(row["width"]), int(row["height"]), row.get("ratio")
        if width is not None and height is not None:
            args["width"], args["height"] = width, height
            if ratio:
                args["ratio"] = ratio
            else:
                args.pop("ratio", None)
    # One frame per generate_image. A confirmed quote of 3 or 5 wins over the
    # row's images=1 for single-vs-multi (see _round_is_single); it is N calls,
    # not count=N on this call. Unanswered count stays one frame.
    if sid:
        _round_is_single(sid, confirmed_images)
    args["count"] = 1
    # The page audits the downloaded file against these pixels. This does not change the model.
    if "width" in args and "height" in args:
        args["size_lock"] = True
    else:
        args.pop("size_lock", None)
    if row.get("lock") == RATIO_LOCK or args.get(STRICT_RATIO_994):
        # flare/edit and other tier-only models cannot hit exact pixels (e.g. 1254²).
        from ..api.skill_size import RATIO_MODE
        args["size_lock_mode"] = RATIO_MODE
    else:
        args.pop("size_lock_mode", None)
    if plan:
        # #979: keep the resolved template/stage on the args so the relay pass
        # (api/mcp_tools/canvas.py applies this a second time) is idempotent.
        args["preset"] = plan["preset"]
        args["stage"] = plan["stage"]
    agent = _agent_plan_row(sid, plan)
    if agent is not None:
        args = pin_exact_size(args, agent, user_text)
    if args.get("prompt"):
        # Internal lock labels never reach an image prompt, for any skill.
        args["prompt"] = scrub_internal_marks(str(args.get("prompt") or ""))
    return args


def _agent_plan_row(sid: str, plan: dict | None) -> dict | None:
    """The row of an agent-planned default path (no template selected), else None."""
    row = OUTPUTS.get(sid) or {}
    if not row.get("agent_plan"):
        return None
    if plan is not None and str(plan.get("preset") or ""):
        return None
    return row


_INTERNAL_MARK = re.compile(
    r"(?i)(?:\b(?:STRUCTURE|GUIDELINE|LAYOUT|APPLICATION)\s+LOCK(?:\s*[ABC])?\s*:?|\bOutput lock:)"
)


def scrub_internal_marks(text: str) -> str:
    """Remove internal lock labels (STRUCTURE LOCK:, Output lock:, ...) from an image prompt."""
    cleaned = _INTERNAL_MARK.sub("", str(text or ""))
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r" *\n *", "\n", cleaned)
    return cleaned.strip()


def pin_exact_size(args: dict, row: dict, user_text: str | None = None) -> dict:
    """Honor a row's exact-size models only when the user asked for pixels.

    The row declares ``exact_size_models`` (the models that can submit ``size=W*H``)
    and ``opaque``. Neither field is a skill id. When the user did not give pixel
    dimensions, the declared canvas is a ratio target: the shared router picks the
    model, that model uses its native size, and delivery is accepted by ratio.
    Pinning Qwen here would override that route.
    """
    from ..api.skill_size import RATIO_MODE, USER_PIXELS_KEY, explicit_user_pixels

    models = row.get("exact_size_models") or {}
    args = dict(args)
    pixels = explicit_user_pixels(user_text, args) if models else None
    if models and pixels:
        w, h = pixels
        args["width"], args["height"] = w, h
        args[USER_PIXELS_KEY] = f"{w}*{h}"
        if args.get("refs") or args.get("base"):
            args.pop("model", None)
            args["edit_model"] = models["edit"]
            args["size_candidates"] = [models["edit"]]
        else:
            args.pop("edit_model", None)
            args["model"] = models["t2i"]
            args["auto_model"] = True
            args["size_candidates"] = [models["t2i"]]
        args["size_lock"] = True
        args["exact_size_pin"] = True
        args.pop("size_lock_mode", None)
    elif models:
        # Drop a pin a previous pass wrote. Leave a different model the caller named.
        pinned = {models.get("t2i"), models.get("edit")} - {None}
        if args.get("model") in pinned:
            args.pop("model", None)
            args.pop("auto_model", None)
        if args.get("edit_model") in pinned:
            args.pop("edit_model", None)
        args.pop("size_candidates", None)
        args.pop("exact_size_pin", None)
        args.pop(USER_PIXELS_KEY, None)
        args["size_lock"] = True
        args["size_lock_mode"] = RATIO_MODE
    if row.get("opaque"):
        args["opaque_output"] = True
    return args


def _size_text(sid: str, width: int, height: int, ratio: object, picked: str | None = None) -> str:
    if sid in FOLLOW_REF_SIZES:
        return ("the size and ratio of image 1 (the server fills width, height and ratio; "
                "do not pass them)")
    if picked:
        return f"width={width} height={height} ratio={picked}"
    out = f"width={width} height={height}"
    return out + (f" ratio={ratio}" if ratio else "")


def _preset_hint(sid: str, preset_id: str, user_text: str) -> str:
    """#979: one-line lock naming the template, its count(s) and its size(s)."""
    row = OUTPUTS[sid]
    plan = plan_for(sid, preset_id, 1)
    preset = plan["preset"]
    name = str((row.get("presets") or {}).get(preset, {}).get("name") or preset)
    picked = user_ratio(sid, user_text) if user_text else None
    if picked:
        w, h = USER_RATIOS[sid][picked]
        override = f" The user named ratio {picked}, so use width={w} height={h} ratio={picked} on every image."
    else:
        override = ""
    stages = plan["stages"]
    total = plan["total_images"]
    default = " (skill default template: none was selected)" if plan["default_template"] else ""
    if row.get("agent_plan") and not str(preset or "").strip():
        named, frame_only = _user_ratio_hint(sid, user_text)
        return _agent_plan_hint(sid, row, named, frame_only=frame_only)
    if stages:
        parts = []
        call_at = 1
        for i, s in enumerate(stages, 1):
            sw, sh = (USER_RATIOS[sid][picked] if picked else (s["width"], s["height"]))
            size = _size_text(sid, sw, sh, s.get("ratio"), picked)
            n = int(s["images"])
            part = f"stage {i} = {n} image(s) at {size}"
            if s.get("label"):
                part += f" ({s['label']})"
            if n > 1:
                part += f" (pass stage={i} on calls {call_at}-{call_at + n - 1})"
            else:
                part += f" (pass stage={i})"
            if s.get("pause_before"):
                part += (f"; before stage {i}, stop and ask the user to pick from stage {i - 1} "
                         f"and do not render stage {i} until they answer")
            parts.append(part)
            call_at += n
        return (
            f"Output lock: template={preset} ({name}){default} — deliver exactly {total} separate images "
            f"in {len(stages)} stages: " + "; ".join(parts) + ". "
            f"Call generate_image exactly {total} times, count=1 each, with a different prompt each time; "
            f"pass skill={sid!r} and preset={preset!r} on every call and use each stage's declared size. "
            "Do not substitute 1024x1024." + override
        )
    plan_w, plan_h = (USER_RATIOS[sid][picked] if picked else (plan["width"], plan["height"]))
    size = _size_text(sid, plan_w, plan_h, plan.get("ratio"), picked)
    n = int(plan["images"])
    if n == 1:
        return (
            f"Output lock: template={preset} ({name}){default} — call generate_image exactly once with "
            f"skill={sid!r}, preset={preset!r}, stage=1, {size}, count=1. Do not call list_models, "
            "expand_image, or create_frame. Do not outpaint. Then wait_generation and finish. "
            "Lettering must be real words in quotes, large enough to read." + override
        )
    return (
        f"Output lock: template={preset} ({name}){default} — deliver exactly {n} separate images, each "
        f"{size}, count=1. Call generate_image exactly {n} times with a different prompt each time; "
        f"pass skill={sid!r}, preset={preset!r}, stage=1 and count=1 on every call. "
        "Do not repeat the same arguments. Do not use 1024x1024." + override
    )


_AGENT_PLACEHOLDER_KEYS = ("width", "height", "ratio", "images")


def agent_visible_output(row: dict | None, preset_id: object = "") -> dict | None:
    """#1048: no template on a no_placeholder_quote agent_plan row: skill-facing output
    drops the placeholder canvas and collection presets. The ratio table is names only;
    the stored row still has the canvases the server fills."""
    if not row:
        return row
    if not (row.get("agent_plan") and row.get("no_placeholder_quote")) or str(preset_id or "").strip():
        return row
    out = {k: v for k, v in row.items() if k not in _AGENT_PLACEHOLDER_KEYS and k != "presets"}
    table = row.get("ratio_pixels") or {}
    if table:
        out["ratio_pixels"] = list(table)
    return out


def apply_agent_visible_skill_read(result: object, args: object = None) -> object:
    """#1048: the Python skill MCP tool returns this to the agent. A page skill read
    still used to return the stored output row (placeholder + pixel pairs + presets).
    No template: rewrite that output through agent_visible_output. Do not merge the
    server OUTPUTS extra keys into what the agent sees. Collection preset is unchanged.
    Already-visible names-only output stays names-only."""
    if not isinstance(result, dict) or not isinstance(args, dict):
        return result
    if str(args.get("action") or "").lower() != "read":
        return result
    output = result.get("output")
    if not isinstance(output, dict):
        return result
    visible = agent_visible_output(output, args.get("preset"))
    if visible is output:
        return result
    return {**result, "output": visible}


def _agent_plan_hint(sid: str, row: dict, picked: str | None, *, frame_only: bool = False) -> str:
    """No template on an agent-planned row: constraints only. The brief and the cards decide the plan."""
    visible = agent_visible_output(row, "") or row
    table = visible.get("ratio_pixels") or {}
    # Ratios only: listing ``2048x2048`` here used to be read as pixels the user asked for
    # and pinned Qwen over the shared router. The server fills width/height from the stored table.
    sizes = ", ".join(str(r) for r in table)
    override = ""
    if picked and frame_only:
        override = (
            f" The user named ratio {picked} for that frame; "
            f"use ratio={picked} only for that frame."
        )
    elif picked:
        override = f" The user named ratio {picked}, so use ratio={picked} on every image."
    return (
        "Output lock: no template selected. Plan the images from the skill brief and the user's answers; "
        "the number of images and each image's ratio follow that plan. "
        f"Every generate_image passes skill={sid!r}, count=1 and one ratio from this table: {sizes}. "
        "Quote each paid step with quote_plan before it runs and wait for Start." + override
    )


def _calls_hint(sid: str, row: dict) -> str:
    """#982: a default set of calls with different canvases (packs, kits, screens)."""
    calls = list(row.get("calls") or [])
    total = int(row["images"])
    parts = []
    for i, call in enumerate(calls, 1):
        n = int(call.get("images") or 1)
        label = f" ({call['label']})" if call.get("label") else ""
        parts.append(f"call {i}{label} = {n} image(s) at "
                     f"{_size_text(sid, int(call['width']), int(call['height']), call.get('ratio'))}")
    refs = f" Refs: {row['refs']}." if row.get("refs") else ""
    return (
        f"Output lock: deliver exactly {total} separate images in {len(calls)} calls: "
        + "; ".join(parts)
        + f". Call generate_image exactly {total} times, count=1 each, with a different prompt per call; "
          f"pass skill={sid!r} and that call's ratio on every call. Do not use 1024x1024 unless that call says so."
        + refs
    )


def _video_hint(sid: str, row: dict) -> str:
    """#982: a video skill's still/storyboard default, never a one-image film."""
    size = _size_text(sid, int(row["width"]), int(row["height"]), row.get("ratio"))
    refs = f" Refs: {row['refs']}." if row.get("refs") else ""
    return (
        f"Output lock: {sid!r} is a video skill. The final deliverable is a video via generate_video or "
        f"animate_image, not a single generate_image. If you generate a still/storyboard frame, use "
        f"skill={sid!r}, {size}, count=1; do not submit a size-less image. The film's own "
        "ratio and duration belong to the generate_video/animate_image flow, not this image lock."
        + refs
    )


def _run_hint_declared(name: object, user_text: str = "", ref_image: bytes | None = None,
                       preset_id: str = "") -> str:
    """One line appended to the skill-start user text. Empty when the skill has no declared size.

    #905: when the user's own message names a whitelisted ratio, the lock states that size, so the
    model is not told 16:9 while the user asked for 4:5. A reference with no user ratio follows
    the card inside it.
    #911: FOLLOW_REF_SIZES skills tell the model the server will fill size from image 1.
    #979: for a template-aware skill the lock states the selected template's count(s) and size(s)
    (and its default when no template was sent), so a template's plan is never read as the skill default.
    """
    sid = resolve(name)
    if not sid:
        return ""
    if sid == MULTI_ANGLE:
        return (
            "Multi-angle staged delivery: use ask_user once for a single card with source and final aspect "
            "(recommended 1:1, not a forced default; Skip and Submit). If a reference is already attached, "
            "reuse that same file through the lineart preview and the selected finals; do not ask for it again. "
            "Still ask the source classification on that card; do not skip it, preselect it, or treat the attachment as the answer. "
            "After the setup card, do not call generate_image until the existing "
            "quote/approval card is confirmed. Then generate_image skill='universal-multi-angle-grid', multi_angle_stage='preview', count=1, using the independent preview default 1152x2048 (9:16) unless the user explicitly specifies a preview size; the selected final aspect applies to finals only: "
            "ONE numbered nine-panel lineart preview. REQUIRED composition_plan={subject, purpose, subject_geometry, appearance, panels:[{id,name,description,geometry,appearance,content} x9]}: "
            "inspect the real subject/reference and intended use, then plan nine distinct appropriate compositions (not a universal view list). "
            "Geometry fields contain only subject shape and each camera/framing: specify camera position relative to the subject, viewing direction, subject pose, visible surfaces and occluded surfaces consistently for every panel. For an overhead panel, place the camera directly above the subject looking vertically down, not in front looking at a tilted subject; specify which front-facing/interior surfaces are hidden from this camera. Check all nine panels and shared geometry for conflicting camera or visibility instructions before freezing the plan. Do not make an interior close-up requirement global. Appearance fields retain material/color/finish for finals only. Never copy names, purpose or raw user wording into preview geometry. Submitted legacy mixed plans are archive/query only, never migrate or pay again; unsubmitted legacy plans require a new structured plan. This plan is persisted before preview dispatch and frozen; preview labels, selection card and each final use the same mapping. "
            "Respect explicit preview specifications separately from final specifications. Call wait_generation. Only after it is delivered, "
            "use ask_user for composition multi-select (panel IDs 1..9), then WAIT for the answer. "
            "For EACH selected ID call generate_image with multi_angle_stage='final', composition_id=that ID, "
            "count=1, then wait_generation. Keep reference, original description and chosen final aspect. "
            "Give every panel a short content (max 200 characters) naming only the structures that composition shows, e.g. 'earcup depth, yokes, headband curve'; "
            "never left/right, camera, facing or other direction words in content (rejected; a final takes orientation only from its cropped preview cell). "
            "For a final whose frozen plan has no content for that panel, pass the same kind of short note as panel_content on that final call. "
            "No final before the composition answer. No fixed output count; no repeated paid calls on resume."
        )
    row = OUTPUTS[sid]
    # agent_plan wins over the typed strict lock. A typed skill that is not
    # agent_plan keeps the #994 refusal and every-image behavior. animated-poster
    # and crt-interface pick up the per-frame path when a branch marks them
    # agent_plan; they do not need a special case here.
    if row.get("agent_plan") and sid not in PRESET_PLAN_SKILLS:
        picked, frame_only = _user_ratio_hint(sid, user_text)
        return _agent_plan_hint(sid, row, picked, frame_only=frame_only)
    if sid in TYPE_OUTPUTS_982:
        requested = requested_ratio_994(user_text)
        if requested:
            if requested not in USER_RATIOS[sid]:
                return "Output lock: " + ratio_refusal_994(requested)["error"] + " Do not generate or silently use a default."
            w, h = USER_RATIOS[sid][requested]
            lo, hi = accepted_image_counts(sid, preset_id)
            return (f"Output lock: the user explicitly requested ratio {requested}; every IMAGE call uses "
                    f"width={w} height={h} ratio={requested} count=1 skill={sid!r}. "
                    f"Keep this skill's delivery count {lo}..{hi} and every uploaded reference unchanged. "
                    "User ratio overrides typed default, call-plan and reference ratios; never substitute a default. "
                    "The selected provider schema must support it; otherwise refuse with alternatives, do not switch models. "
                    + ("This applies only to image/still calls, not the video contract. " if sid in VIDEO_SKILLS else ""))
    if sid in CALL_PLAN_SKILLS:
        return _calls_hint(sid, row)
    if sid in VIDEO_SKILLS:
        return _video_hint(sid, row)
    if sid in PRESET_PLAN_SKILLS:
        return _preset_hint(sid, preset_id, user_text)
    if row.get("agent_plan"):
        picked, frame_only = _user_ratio_hint(sid, user_text)
        return _agent_plan_hint(sid, row, picked, frame_only=frame_only)
    if sid in FOLLOW_REF_SIZES:
        # #911: the server sets width/height/ratio from image 1; the model must not pick one.
        size = "the size and ratio of image 1 (the server fills width, height and ratio; do not pass them)"
    else:
        picked = user_ratio(sid, user_text) if user_text else None
        if not picked and ref_image and sid in REF_CARD_RATIO:
            from .ref_orientation import reference_ratio
            ref = reference_ratio(ref_image)
            picked = ref if ref in USER_RATIOS[sid] else None
        if picked:
            w, h = USER_RATIOS[sid][picked]
            size = f"width={w} height={h} ratio={picked}"
        else:
            size = f"width={row['width']} height={row['height']}"
            if row.get("ratio"):
                size += f" ratio={row['ratio']}"
    refs = f" Refs: {row['refs']}." if row.get("refs") else ""
    if sid == "taobao-product":
        return (
            f"Output lock: deliver exactly {int(row['images'])} separate 1:1 images, each {size}, count=1, "
            f"skill={sid!r}. Call generate_image {int(row['images'])} times, one module per call "
            "(main image, carousel frame, lifestyle scene, detail-page benefit block), with a different "
            "prompt each time. Pass product shape ids in refs (ref_modes content) on every call."
            + refs
        )
    if int(row["images"]) == 1:
        return (
            f"Output lock: call generate_image exactly once with skill={sid!r}, {size}, count=1. "
            "Do not call list_models, expand_image, or create_frame. Do not outpaint. "
            "Then wait_generation and finish. Lettering must be real words in quotes, large enough to read."
            + refs
        )
    if sid in FOLLOW_REF_SIZES:
        # #982: multi-image follow-ref skill uses image 1's aspect per frame.
        return (
            f"Output lock: deliver exactly {int(row['images'])} separate images, each at the size and ratio "
            "of image 1 (the server fills width, height and ratio; do not pass them), count=1. "
            f"Call generate_image {int(row['images'])} times, one useful frame per call "
            "(hero, side/detail, ...), with a different prompt each time; pass skill={sid!r} and every "
            "uploaded ref on every call." + refs
        )
    return (
        f"Output lock: each generate_image uses skill={sid!r}, {size}, count=1, and a different prompt "
        "(pose and angle only, not camera or shot size). Do not repeat the same arguments. Do not use 1024x1024."
    )


def run_hint(name: object, user_text: str = "", ref_image: bytes | None = None,
             preset_id: str = "") -> str:
    """Declared Output lock, plus an explicit PROVISIONAL note when design has not
    finished visual review (#982 design 6874380577)."""
    hint = _run_hint_declared(name, user_text, ref_image, preset_id)
    sid = resolve(name)
    note = str((OUTPUTS.get(sid) or {}).get("provisional") or "") if sid else ""
    if hint and note:
        hint += f" PROVISIONAL: {note}; visual review pending, do not treat it as final."
    return hint


# Fixed tool result for a COUNT_TABLE skill once this round already has its
# allowed generate_image calls. Not a card option and not a new prompt line.
COUNT_TABLE_EXTRA_SKIP = {
    "zh": "已达到本次确认的张数，多出来的 generate_image 没有提交，也没有扣费。",
    "en": "The confirmed image count for this run is already used. This extra generate_image was not submitted and nothing was charged.",
}


def count_table_extra_skip(lang: str = "zh") -> str:
    if str(lang or "zh").lower().startswith("zh"):
        return COUNT_TABLE_EXTRA_SKIP["zh"]
    return COUNT_TABLE_EXTRA_SKIP["en"]


def _tool_base_name(name: object) -> str:
    return re.sub(r"^mcp__\w+__", "", str(name or ""))


def _quote_result_confirmed(block: dict) -> bool:
    if block.get("status") in ("error", "cancelled"):
        return False
    try:
        import json
        data = json.loads(str(block.get("text") or ""))
    except (TypeError, ValueError):
        return False
    if not isinstance(data, dict) or data.get("cancelled") or data.get("start") is False:
        return False
    return bool(data.get("start") or data.get("ok"))


def _quote_from_blocks(blocks) -> tuple[str, int | None]:
    """Latest confirmed quote_plan in ``blocks``: (tool_result id, image count)."""
    uses: dict[str, dict] = {}
    found: tuple[str, int | None] = ("", None)
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        name = _tool_base_name(block.get("name"))
        if block.get("type") == "tool_use" and name == "quote_plan":
            uses[str(block.get("id") or "")] = block.get("input") if isinstance(block.get("input"), dict) else {}
            continue
        if block.get("type") != "tool_result" or name != "quote_plan":
            continue
        if not _quote_result_confirmed(block):
            continue
        plan = uses.get(str(block.get("id") or "")) or (list(uses.values())[-1] if uses else {})
        n = 0
        for step in plan.get("steps") or []:
            if not isinstance(step, dict):
                continue
            if _tool_base_name(step.get("tool")) != "generate_image":
                continue
            step_args = step.get("arguments") if isinstance(step.get("arguments"), dict) else {}
            try:
                n += max(1, int(step_args.get("count") or 1))
            except (TypeError, ValueError):
                n += 1
        if n:
            found = (str(block.get("id") or ""), n)
    return found


def confirmed_quote_budget(run=None, chat_id: str = "") -> tuple[str, int | None]:
    """(quote id, image count) for this dispatch.

    The split runs before any MCP call, so BOT_CHAT_ID is not set. Read the
    live turn by the chat id on the turn, and restored run.blocks after a
    checkpoint. A later confirmation wins. ("", None) when nothing is confirmed.
    """
    sources: list = []
    if run is not None:
        sources.append(getattr(run, "blocks", None) or [])
    if chat_id:
        try:
            from ..api.bot_turns import ACTIVE_TURNS
            state = ACTIVE_TURNS.get(str(chat_id))
        except Exception:
            state = None
        if state is not None:
            sources.append(getattr(state, "blocks", None) or [])
    key, count = "", None
    for blocks in sources:
        found_key, found_count = _quote_from_blocks(blocks)
        if found_count:
            key, count = found_key, found_count
    return key, count


def dispatched_under_quote(run, chat_id: str = "") -> int:
    """Calls already dispatched on this run for the current quote id."""
    bucket = getattr(run, "count_table_sent", None) if run is not None else None
    if not isinstance(bucket, dict):
        return 0
    key, _count = confirmed_quote_budget(run, chat_id)
    try:
        return int(bucket.get(key, 0) or 0)
    except (TypeError, ValueError):
        return 0


def note_dispatched_generate(run, skill: object, chat_id: str = "") -> None:
    """Count one generate_image that is about to be sent, including a failed submit.

    This is the only increment of ``count_table_sent``. Skip and refuse are
    decided before the call and are not counted. The bucket is keyed by the
    confirmed quote id read from ``chat_id`` and ``run.blocks``, so a new
    quote starts again at 0.
    """
    from .plan_quote import _count_table_ceiling
    sid = resolve(skill or "")
    if run is None or not sid or _count_table_ceiling(sid) is None:
        return
    bucket = getattr(run, "count_table_sent", None)
    if not isinstance(bucket, dict):
        bucket = {}
        setattr(run, "count_table_sent", bucket)
    key, _count = confirmed_quote_budget(run, chat_id)
    try:
        n = int(bucket.get(key, 0) or 0)
    except (TypeError, ValueError):
        n = 0
    bucket[key] = n + 1


def split_confirmed_generate_calls(items: list, lang: str = "zh", run=None, chat_id: str = "") -> list:
    """Prepare generate_image calls for a COUNT_TABLE skill.

    Only a skill whose text declares a COUNT_TABLE is touched. Its calls across
    every iteration of the same confirmed quote are capped at that quote's
    count, or at 1 when the count was left open, and never above the table
    maximum. The count lives on the run, keyed by the quote id, and includes a
    submit that failed. One model call with count>1 becomes that many count=1
    calls and the prompt is left unchanged. Further calls are marked skip so
    dispatch does not run or charge them. A new confirmed quote id starts the
    count at 0. A skill with no COUNT_TABLE is returned as main left it.
    """
    from .plan_quote import count_cap_reply, _count_table_ceiling
    out: list = []
    used: dict[str, int] = {}
    allowance: dict[str, tuple[int, str | None] | None] = {}
    _quote_key, quote_count = confirmed_quote_budget(run, chat_id)

    def allowance_for(sid: str) -> tuple[int, str | None] | None:
        if sid not in allowance:
            ceiling = _count_table_ceiling(sid)
            if ceiling is None:
                allowance[sid] = None
            else:
                confirmed = quote_count
                if confirmed is None or confirmed <= 0:
                    allowed, reply = 1, None
                elif confirmed > ceiling:
                    allowed, reply = ceiling, count_cap_reply(sid, confirmed, lang)
                else:
                    allowed, reply = confirmed, None
                allowance[sid] = (allowed, reply)
                used.setdefault(sid, dispatched_under_quote(run, chat_id))
        return allowance[sid]

    for it in items or []:
        if not isinstance(it, dict) or it.get("name") != "generate_image":
            out.append(it)
            continue
        if it.get("skip") or it.get("refuse") or it.get("reject"):
            out.append(it)
            continue
        args = dict(it.get("args") or {})
        model_args = it.get("model_args") if isinstance(it.get("model_args"), dict) else {}
        sid = resolve(args.get("skill") or model_args.get("skill") or "")
        if not sid:
            out.append(it)
            continue
        cap = allowance_for(sid)
        if cap is None:
            out.append(it)
            continue
        allowed, reply = cap
        raw_count = model_args.get("count")
        if raw_count is None:
            raw_count = args.get("count") or 1
        try:
            asked = max(1, int(raw_count))
        except (TypeError, ValueError):
            asked = 1
        already = used.get(sid, 0)
        remaining = max(0, allowed - already)
        if remaining <= 0:
            skipped = dict(it)
            skipped["skip"] = count_table_extra_skip(lang)
            skipped.pop("cap_reply", None)
            out.append(skipped)
            continue
        take = min(asked, remaining)
        base_id = str(it.get("id") or "gen")
        for i in range(take):
            frame_args = dict(args)
            frame_args["count"] = 1
            clone = dict(it)
            clone["args"] = frame_args
            if take > 1:
                clone["id"] = base_id if i == 0 else f"{base_id}-f{i + 1}"
            if reply and already == 0 and i == 0:
                clone["cap_reply"] = reply
            else:
                clone.pop("cap_reply", None)
            out.append(clone)
        used[sid] = already + take
    return out


def single_image_skip(tool: str, skill: object, lang: str, generated: int,
                      preset_id: object = "") -> str | None:
    """Canned result for a detour or a second generate on a single-image skill. None = run the tool.

    The text is a normal tool result, not a non-retryable error, so the model can finish.
    #979: single-image is per template — packaging gold (3) and playful (4) are never skipped.
    """
    sid = resolve(skill)
    if not sid or not is_single(sid, preset_id):
        return None
    row = OUTPUTS[sid]
    plan = plan_for(sid, preset_id) if sid in PRESET_PLAN_SKILLS else None
    width = plan["width"] if plan else row["width"]
    height = plan["height"] if plan else row["height"]
    size = f"{width}x{height}"
    base = tool.split(".")[-1]
    if base == "generate_image" and generated < 1:
        return None
    if base != "generate_image" and base not in _DETOUR:
        return None
    if lang == "zh":
        if base == "generate_image":
            return (
                f"单图技能 {sid} 只生成 1 次，这一次没有提交，也没有扣费。"
                f"请调用 wait_generation 查看已有结果，然后结束。不要再生成、不要扩图、不要 list_models。"
            )
        return (
            f"单图技能 {sid} 不使用 {base}。请直接 generate_image 一次，"
            f"skill={sid}，width={width}，height={height}（{size}），count=1。"
            "不要扩图，不要另建不同尺寸的画框。"
        )
    if base == "generate_image":
        return (
            f"Single-image skill {sid} already used its one generate_image. This call did not submit "
            "and nothing was charged. Call wait_generation if needed, then finish. "
            "Do not generate again, expand, or list models."
        )
    return (
        f"Single-image skill {sid} does not use {base}. Call generate_image once with "
        f"skill={sid!r}, width={width}, height={height} ({size}), count=1. "
        "Do not outpaint and do not create a frame at another size."
    )


_RECOMMENDED_MARKS = ("（推荐）", "(推荐)", "【推荐】", "（Recommended）", "(Recommended)", "(recommended)")


def strip_recommended_marks(text: str) -> str:
    """#1067: drop （推荐） / (Recommended) steering markers from a live option label/description."""
    out = str(text or "")
    for mark in _RECOMMENDED_MARKS:
        out = out.replace(mark, "")
    out = re.sub(r"^\s*(?:推荐[:：]|Recommended:\s*)", "", out)
    return re.sub(r"\s{2,}", " ", out).strip()


def staged_ask(skill: object) -> bool:
    """#1067: the skill runs a second zero-cost ask_user (e.g. IA + 5 states) before quote_plan."""
    row = output_of(skill)
    return bool(row and row.get("staged_ask"))


def _skill_instruction_text(sid: str) -> str:
    from pathlib import Path
    src = Path(__file__).resolve().parents[1].joinpath("src/skills.ts").read_text(encoding="utf-8")
    found = re.search(
        rf"id: '{re.escape(sid)}', name: t\('[^']+'\), instructions: '((?:\\'|[^'])*)'",
        src,
    )
    if not found:
        return ""
    return found.group(1).replace("\\n", "\n")


def _structural_tables(sid: str) -> list[dict]:
    """Option tables in the skill text, including the other-row line parts.

    ``other_join`` keeps its spacing. The other line is prefix + joined
    placeholder rows + suffix, all taken from the table.
    """
    instr = _skill_instruction_text(sid)
    tables: list[dict] = []
    for match in re.finditer(r"([A-Z0-9_]+_TABLE)\n(.*?)\nEND_\1", instr, re.S):
        table = {"name": match.group(1), "options": [], "placeholders": [],
                 "prefix": "", "suffix": "", "join": None}
        for line in match.group(2).splitlines():
            if "|" not in line:
                continue
            role, raw = line.split("|", 1)
            role = role.strip()
            if raw.startswith(" "):
                raw = raw[1:]
            raw = raw.rstrip("\r\n")
            value = raw.strip()
            if role.startswith("option"):
                table["options"].append(value)
            elif role == "placeholder":
                table["placeholders"].append(value)
            elif role == "other_prefix":
                table["prefix"] = raw
            elif role == "other_suffix":
                table["suffix"] = raw
            elif role == "other_join":
                table["join"] = raw
        if table["options"] or table["prefix"] or table["suffix"] or table["placeholders"]:
            tables.append(table)
    return tables


def _other_line(table: dict) -> str:
    items = table.get("placeholders") or []
    joiner = table.get("join")
    if joiner is None:
        joiner = " / "
    body = joiner.join(items) if items else ""
    return f"{table.get('prefix') or ''}{body}{table.get('suffix') or ''}"


def _question_labels(question: dict) -> list[str]:
    labels = []
    for opt in question.get("options") or []:
        if isinstance(opt, dict):
            labels.append(str(opt.get("label") or "").strip())
        else:
            labels.append(str(opt).strip())
    return labels


def fill_table_other_lines(args: dict, skill: object) -> dict:
    """Overwrite other-row placeholders that a structural table already defines.

    The model does not write those lines. Labels are matched as a set after
    stripping whitespace (including full-width spaces) and recommend markers,
    so order, a stray space, or （推荐） still hits. A match always overwrites
    the placeholder with the server line and writes each option label back
    from the table, in the order the model gave. A question whose options are
    not a table's option rows, such as brief-derived modules, is left as written.
    """
    def _option_key(text: str) -> str:
        cleaned = strip_recommended_marks(text).replace("\u3000", "")
        return re.sub(r"\s+", "", cleaned)

    def _option_keys(labels) -> set[str]:
        return {key for key in (_option_key(label) for label in labels) if key}

    if not isinstance(args, dict):
        return args
    sid = resolve(skill or "")
    if not sid:
        return args
    tables = [table for table in _structural_tables(sid) if _other_line(table)]
    if not tables:
        return args
    questions = args.get("questions")
    if not isinstance(questions, list):
        return args
    out = dict(args)
    filled = []
    for question in questions:
        if not isinstance(question, dict):
            filled.append(question)
            continue
        got = _option_keys(_question_labels(question))
        match = next((table for table in tables if _option_keys(table["options"]) == got and got), None)
        if match is None:
            filled.append(question)
            continue
        canonical: dict[str, str] = {}
        for official in match["options"]:
            canonical.setdefault(_option_key(official), official)
        question = dict(question)
        question["placeholder"] = _other_line(match)
        options = []
        for opt in question.get("options") or []:
            if isinstance(opt, dict):
                opt = dict(opt)
                key = _option_key(str(opt.get("label") or ""))
                if key in canonical:
                    opt["label"] = canonical[key]
                options.append(opt)
            else:
                key = _option_key(str(opt))
                options.append(canonical.get(key, opt))
        question["options"] = options
        filled.append(question)
    out["questions"] = filled
    return out


def strip_ask_preselect(args: dict, skill: str | None) -> dict:
    """Enforce zero pre-selection on ask_user cards for generic agent_plan skills.

    Removes top-level and per-question `defaults` as well as option-level `recommended`
    so the UI never renders a pre-highlighted/recommended option badge on agent_plan
    alignment or direction-selection cards. Non-agent_plan skills are returned untouched.
    """
    if not isinstance(args, dict):
        return args
    sid = resolve(skill)
    row = OUTPUTS.get(sid) if sid else None
    if not row or not row.get("agent_plan"):
        return args

    def _clean_options(opts):
        if not isinstance(opts, list):
            return opts
        return [
            {k: v for k, v in o.items() if k != "recommended"} if isinstance(o, dict) else o
            for o in opts
        ]

    open_card = bool(row.get("ask_allow_other"))
    if open_card:
        _base_clean = _clean_options

        def _clean_options(opts):  # noqa: F811 - #1067: also drop （推荐）/(Recommended) markers
            opts = _base_clean(opts)
            if not isinstance(opts, list):
                return opts
            out_opts = []
            for o in opts:
                if isinstance(o, dict):
                    o = dict(o)
                    for key in ("label", "description"):
                        if isinstance(o.get(key), str):
                            o[key] = strip_recommended_marks(o[key])
                out_opts.append(o)
            return out_opts

    out = {k: v for k, v in args.items() if k not in ("defaults", "recommended")}
    if "options" in out:
        out["options"] = _clean_options(out["options"])
        if open_card:
            out["allow_other"] = True
    if isinstance(out.get("questions"), list):
        cleaned_qs = []
        for q in out["questions"]:
            if isinstance(q, dict):
                cq = {k: v for k, v in q.items() if k not in ("defaults", "recommended")}
                if "options" in cq:
                    cq["options"] = _clean_options(cq["options"])
                if open_card:
                    cq["allow_other"] = True
                    cq.pop("preselect", None)
                cleaned_qs.append(cq)
            else:
                cleaned_qs.append(q)
        out["questions"] = cleaned_qs
    return out
