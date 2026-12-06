"""Inputs for the #1089 zero-cost browser case; use from a separate Chromium harness."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEFT = json.loads((ROOT / 'left' / 'manifest.json').read_text(encoding='utf-8'))
SKILL_ID = LEFT['skill_id']
BRIEF = LEFT['locked_turn1_prompt']
ANCHOR_ASSET = ROOT / 'right' / 'ws_c96deea05f3d_0.jpeg'
ANCHOR_SHA256 = '8dcfb67da98eb6eaf08454c7bf75c777ede54c3f1eeb5571f8d0c9b1ec3b8971'
SALES_COPY = ('雾栖（WUQI）', '轻拍三档调光', '2700K 护眼柔光', '满电续航 30 天')


def question(id, prompt, choices, placeholder):
    return {
        'id': id, 'prompt': prompt, 'options': [{'id': chr(65+i), 'label': choice}
                                            for i, choice in enumerate(choices)],
        'min_selections': 1, 'max_selections': 1, 'allow_other': True,
        'placeholder': placeholder, 'preselect': False,
    }


INTAKE = {'questions': [
    question('scope', '本次淘宝主图希望交付几张？（画幅按你说的锁定 1:1）',
             ('1 张首图主视觉', '标准 5 张图组'), '自定义张数...'),
    question('audience', '这款云朵小夜灯主要卖给谁？（用于锁定视觉方向与场景）',
             ('25–35 岁都市青年 / 独居租房', '有婴幼儿的家庭', '设计感家居爱好者 / 送礼'), '其他（请说明）...'),
], 'preselect': False}

ANCHOR_STEP = {
    'tool': 'generate_image', 'text': '云朵无线感应小夜灯 1:1 产品身份锚点',
    'arguments': {
        'skill': SKILL_ID, 'ratio': '1:1', 'count': 1,
        'prompt': ('Square 1:1 studio product photograph for "雾栖（WUQI）". One cream-white cloud-shaped '
                   'matte silicone lampshade on a light walnut solid-wood base, exact product dimensions '
                   '115×90×78mm, with the Type-C charge port at the underside only. Preserve shape, materials '
                   'and proportions. Neutral warm studio backdrop, clean product-only identity anchor, '
                   'centered large subject, no marketing copy, no stickers, no unprovided claims.'),
    },
}

DIRECTIONS = (
    ('A', '方向 A｜深夜一寸暖光', '深炭棕夜景 + 琥珀暖光，床头一线光，治愈休眠氛围',
     'warm sienna and walnut night scene with restrained amber bedside light'),
    ('B', '方向 B｜白日留白原木', '暖白大留白 + 浅榛场景，突出设计感家居身份、卖点标题主打续航',
     'airy warm white daylight, plenty of negative space and natural light oak accents'),
    ('C', '方向 C｜夜色对比轮廓', '深蓝夜空底 + 奶白云朵剪影，高对比，强调缩略图识别',
     'deep navy night, high contrast ivory cloud silhouette and calm neutral staging'),
)


def board_steps(anchor_shape):
    if not isinstance(anchor_shape, str) or not anchor_shape.startswith('shape:') or len(anchor_shape) <= 6:
        raise ValueError('use the actual placed canvas shape returned by wait_generation')
    copy = ', '.join(f'"{phrase}"' for phrase in SALES_COPY)
    return [
        {'tool': 'generate_image', 'text': f'{label} · 3×3 方向探索板', 'arguments': {
            'skill': SKILL_ID, 'ratio': '1:1', 'count': 1, 'refs': [anchor_shape], 'ref_modes': ['content'],
            'prompt': (f'One 1:1 square 3 by 3 visual exploration board, direction {key}, {art}. '
                       'Use exactly the referenced cloud-shaped lamp: cream-white matte silicone, light walnut real-wood base, '
                       '115×90×78mm, underside Type-C. Keep the product identical across the nine panels. '
                       f'At mobile-legible size use the exact supplied copy only: {copy}. '
                       'Show lighting and materials without invented prices, deals, endorsements or certification claims. '
                       'A board explored before approval, with nine complementary cells; do not make nine separate files.'),
        }} for key, label, _, art in DIRECTIONS
    ]


def board_question(results):
    """Turn actual placement results in A/B/C order into the shared ask_user schema."""
    if len(results) != len(DIRECTIONS):
        raise ValueError('three actually placed board results required')
    options = []
    for result, (key, label, desc, _) in zip(results, DIRECTIONS, strict=True):
        if not result.get('placed') or len(result.get('urls', ())) != 1 or len(result.get('shapes', ())) != 1:
            raise ValueError('use wait_generation output for an actually placed image')
        url = result['urls'][0]
        if not url.startswith('/api/view?'):
            raise ValueError('use an actual local canvas media URL')
        options.append({'id': key, 'label': label, 'description': desc, 'image_url': url})
    if len({option['image_url'] for option in options}) != len(options):
        raise ValueError('each option must show its own placed board')
    options[0]['recommended'] = True
    return {'prompt': LEFT['turn2_followup_card']['prompt'], 'options': options,
            'min_selections': 1, 'max_selections': 1, 'allow_other': True, 'preselect': False}


def initial_case(path="hero"):
    if sha256(ANCHOR_ASSET.read_bytes()).hexdigest() != ANCHOR_SHA256:
        raise ValueError('historical ComfyArt anchor no longer matches the pinned original')
    intake = deepcopy(INTAKE)
    selected = {'scope': ['A'], 'audience': ['A']}
    if path == 'boards':
        intake['questions'].append(question('exploration', '进入最终单张首图前，是否需要比较视觉方向？',
            ('直接生成一张首图', '先比较三套方向板，再选一套做一张首图'), '其他（请说明）...'))
        selected['exploration'] = ['B']
    elif path != 'hero':
        raise ValueError('use the official hero path or the independently selected boards path')
    return {'brief': BRIEF, 'intake': intake, 'selected': selected, 'anchor_step': deepcopy(ANCHOR_STEP)}


def hero_step(anchor_shape):
    if not isinstance(anchor_shape, str) or not anchor_shape.startswith('shape:') or len(anchor_shape) <= 6:
        raise ValueError('use the actual placed canvas shape returned by wait_generation')
    copy = ', '.join(f'"{phrase}"' for phrase in SALES_COPY)
    return {'tool': 'generate_image', 'text': '雾栖 1:1 淘宝单张首图', 'arguments': {
        'skill': SKILL_ID, 'ratio': '1:1', 'count': 1, 'refs': [anchor_shape], 'ref_modes': ['content'],
        'prompt': ('One 1:1 Taobao 2K hero image, for ages 25–35 urban rental households living alone. '
                   'Use the same cloud-shaped lamp identity from the reference: cream-white matte silicone, light walnut '
                   'solid-wood base, 115×90×78mm, underside Type-C. Center the lamp as the largest element in a warm, '
                   'real lived-in setting. Restrained mobile-legible Chinese typography; only these exact supplied lines: '
                   f'{copy}. Keep the promotional layout clear. Do not invent prices, discounts, awards, or certification.'),
    }}
