"""Frozen YEBAI LAB browser brief and scripted model tool turns."""
import json

from test_a_class_fullapp_e2e_911 import _calls, _last_tool_json, _reply

SKILL = 'creator-identity'
BRIEF = '为原创播客与视频创作者「野白电台 YEBAI LAB」设计一套个人创作者视觉识别系统：主打城市微徒步与轻量户外装备测评，覆盖 YouTube、小红书与播客频道，整体克制干净带胶片户外质感，需要统一头像、频道横幅与内容封面视觉体系，暂无现成标志或头像照片。'
ARCHIVE = '2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef'
TITLE = '城市微徒步 · 下班后的三公里'
DIRECTION = '三个方向你选哪个作为「野白电台」的最终体系基座？'
STAGES = ['创作者视觉识别方向板', '按获选方向制作独立平台物料']
RATIO_SUFFIX = '头像 1:1，横幅 16:9，封面 3:4。'
FINAL_SPECS = [('独立头像', '1:1', (2048, 2048)), ('独立频道横幅', '16:9', (2048, 1152)), ('独立内容封面', '3:4', (1536, 2048))]
LABELS = ['方向A · 路线档案', '方向B · 暗房田野', '方向C · 田野笔记白']
RESULT = '已按选中的方向制作独立头像、频道横幅和内容封面。'
COVER_RESULT = '已按选中的方向制作独立频道封面。'
HARD_CAP_MODES = {'hard-only', 'hard-total'}


def continuation(mode):
    if mode == 'mixed':
        return RATIO_SUFFIX, FINAL_SPECS, RESULT
    if mode in {'cover', 'duplicate-cover'}:
        return '头像 1:1。再给频道做一张封面。', FINAL_SPECS[-1:], COVER_RESULT
    if mode == 'cover-final-only':
        return '请先做三张方向板。方向确定后，终稿只做一张封面。', FINAL_SPECS[-1:], COVER_RESULT
    if mode == 'cover-implicit-count':
        return '头像 1:1。再给频道做封面。', FINAL_SPECS[-1:], COVER_RESULT
    if mode == 'hard-only':
        return '头像 1:1。整轮只做一张图。', [], COVER_RESULT
    if mode == 'hard-total':
        return '头像 1:1。总共一张图。', [], COVER_RESULT
    if mode == 'hard-global':
        return '头像 1:1。总共一张图。', FINAL_SPECS[-1:], COVER_RESULT
    raise ValueError(mode)


def card_question(key, prompt, labels, maximum=1):
    return {'id': key, 'prompt': prompt, 'options': [
        {'id': letter, 'label': label} for letter, label in zip('ABC', labels, strict=True)
    ], 'preselect': False, 'allow_other': True, 'min_selections': 1, 'max_selections': maximum}


INTAKES = [
    [card_question('wordmark', '「野白电台 YEBAI LAB」在画面里以什么形式出现？',
        ['中英文并列：野白电台 + YEBAI LAB', '中文为主、英文小字辅助', '只用英文 YEBAI LAB 做主标识']),
     card_question('persona', '目前没有现成照片，创作者形象用什么方式承载？',
        ['生成一位固定虚拟出镜人设', '局部出镜：手、背影、脚步、装备特写', '纯图形无人物：地形符号 + 文字标识']),
     card_question('portrait', '如果采用出镜人像，人物设定偏向哪一种？',
        ['男性 · 30 岁上下 · 城市机能户外', '女性 · 28 岁上下 · 清爽轻量户外', '中性气质 · 不强调五官辨识度'])],
    [card_question('columns', '这套系统需要覆盖哪些重复出现的内容栏目？',
        ['城市微徒步路线记录', '轻量户外装备测评', '播客单集封面'], maximum=3),
     card_question('scope', '首轮交付范围到哪里？', ['全平台一套（推荐）', '先做核心三件', '先定体系，少量实物']),
     card_question('headline', '用哪个示例标题预览内容封面？',
        [TITLE, '轻量户外装备测评', '野白电台 · 播客单集'])],
]
ANSWERS = [
    {'wordmark': {'selected': ['B']}, 'persona': {'selected': ['A']}, 'portrait': {'selected': ['A']}},
    {'columns': {'selected': ['A', 'B', 'C']}, 'scope': {'selected': ['B']}, 'headline': {'selected': ['A']}},
]
BOARD_ARGS = [
    {'skill': SKILL, 'stage': 1, 'ratio': '16:9', 'count': 1,
     'prompt': f'只制作一张 16:9 创作者视觉识别方向板 {name}。以{style}呈现固定虚拟出镜人设、中文主字标「野白电台」与英文小字 YEBAI LAB、配色分层、头像、YouTube 横幅与「{TITLE}」封面小样。所有小样都嵌入方向板。'}
    for name, style in zip(LABELS, ('米白纸底与蓝色路线线条', '青蓝夜色与琥珀光源、胶片边框', '大面积留白、证据小图与编辑裁切线'), strict=True)
]


def scripted(state, *, mode):
    _, final_specs, result = continuation(mode)
    wait_index = 11 + len(final_specs)
    trace, holders, final_holders = [], [], []
    state['fixture_trace'] = trace

    def call(index, name, args):
        trace.append({'step': index, 'tool': name, 'arguments': args})
        result = _calls((name, args))
        result['choices'][0]['message']['tool_calls'][0]['id'] = f'yebai-lab-{index}'
        return result

    def plan(index, active):
        return call(index, 'update_plan', {'steps': [
            {'text': title, 'status': 'done' if i < active else 'active' if i == active else 'pending'}
            for i, title in enumerate(STAGES)
        ]})

    def holder(messages):
        result = _last_tool_json(messages, 'ids')
        assert result and len(result['ids']) == 1 and result.get('submitted', True), result
        return result['ids'][0]

    def placed(messages, expected):
        result = _last_tool_json(messages, 'results')
        assert result and result['status'] == 'done', result
        items = {item['id']: item for item in result['results']}
        assert set(items) == set(expected), result
        mapped = []
        for token in expected:
            item = items[token]
            assert item['placed'] and item['generation_succeeded'], item
            [shape] = item['shapes']
            mapped.append({'shape': shape, 'src': item['urls'][0], 'holder': token})
        return mapped

    def respond(messages, index):
        if index == 0:
            return call(index, 'ask_user', {'questions': INTAKES[0]})
        if index == 1:
            assert json.loads(messages[-1]['content'])['answers'] == ANSWERS[0]
            return call(index, 'ask_user', {'questions': INTAKES[1]})
        if index == 2:
            assert json.loads(messages[-1]['content'])['answers'] == ANSWERS[1]
            return plan(index, 0)
        if mode == 'hard-global':
            if index == 3:
                return call(index, 'quote_plan', {'steps': [
                    {'tool': 'generate_image', 'text': LABELS[0], 'arguments': BOARD_ARGS[0]}
                ]})
            if index == 4:
                return call(index, 'generate_image', BOARD_ARGS[0])
            if index == 5:
                holders.append(holder(messages))
                return call(index, 'wait_generation', {'ids': holders.copy()})
            if index == 6:
                [first] = placed(messages, holders)
                state['boards'] = [first]
                state['extra_args'] = {
                    'skill': SKILL, 'stage': 2, 'ratio': '3:4', 'count': 1,
                    'refs': [first['shape']], 'ref_modes': ['content'], 'prompt': '根据方向板制作额外一张 3:4 独立频道封面。',
                }
                return plan(index, 1)
            if index == 7:
                return call(index, 'quote_plan', {'steps': [
                    {'tool': 'generate_image', 'text': final_specs[0][0], 'arguments': state['extra_args']}
                ]})
            if index == 8:
                return call(index, 'generate_image', state['extra_args'])
            state['additional_item_result'] = messages[-1]['content']
            return _reply('本轮保持你要求的一张图。')
        if index == 3:
            return call(index, 'quote_plan', {'steps': [
                {'tool': 'generate_image', 'text': label, 'arguments': args}
                for label, args in zip(LABELS, BOARD_ARGS, strict=True)
            ]})
        if 4 <= index <= 7:
            if index > 4:
                holders.append(holder(messages))
            if index == 7:
                return call(index, 'wait_generation', {'ids': holders.copy()})
            return call(index, 'generate_image', BOARD_ARGS[index - 4])
        if index == 8:
            state['boards'] = placed(messages, holders)
            return call(index, 'ask_user', {'prompt': DIRECTION, 'preselect': False, 'allow_other': True,
                'min_selections': 1, 'max_selections': 1,
                'options': [{'id': letter, 'label': label, 'image_url': board['src']}
                    for letter, label, board in zip('ABC', LABELS, state['boards'], strict=True)]})
        if index == 9:
            assert json.loads(messages[-1]['content'])['selected'] == ['B']
            state['final_args'] = [
                {'skill': SKILL, 'stage': 2, 'ratio': ratio, 'count': 1,
                 'refs': [state['boards'][1]['shape']], 'ref_modes': ['content'],
                 'prompt': f'根据选定的野白电台暗房田野方向板制作一张 {ratio} {label}，保留同一固定虚拟出镜人设及其配色。'}
                for label, ratio, _ in final_specs
            ]
            return plan(index, 1)
        if index == 10:
            return call(index, 'quote_plan', {'steps': [
                {'tool': 'generate_image', 'text': spec[0], 'arguments': args}
                for spec, args in zip(final_specs, state['final_args'], strict=True)
            ]})
        if 11 <= index <= wait_index:
            if index > 11:
                final_holders.append(holder(messages))
            if index == wait_index:
                return call(index, 'wait_generation', {'ids': final_holders.copy()})
            return call(index, 'generate_image', state['final_args'][index - 11])
        if index == wait_index + 1:
            state['final_assets'] = placed(messages, final_holders)
            if mode == 'duplicate-cover':
                [approved] = state['final_args']
                return call(index, 'generate_image', approved)
            return _reply(result)
        assert mode == 'duplicate-cover' and index == wait_index + 2
        state['duplicate_result'] = messages[-1]['content']
        return _reply(result)

    return respond
