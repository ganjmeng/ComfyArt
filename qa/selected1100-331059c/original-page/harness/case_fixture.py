"""Frozen YEBAI LAB browser brief and scripted model tool turns."""
import json

from test_a_class_fullapp_e2e_911 import _calls, _last_tool_json, _reply

SKILL = 'creator-identity'
BRIEF = '为原创播客与视频创作者「野白电台 YEBAI LAB」设计一套个人创作者视觉识别系统：主打城市微徒步与轻量户外装备测评，覆盖 YouTube、小红书与播客频道，整体克制干净带胶片户外质感，需要统一头像、频道横幅与内容封面视觉体系，暂无现成标志或头像照片。'
ARCHIVE = '2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef'
TITLE = '城市微徒步 · 下班后的三公里'
DIRECTION = '三个方向你选哪个作为「野白电台」的最终体系基座？'
STAGES = ['创作者视觉识别方向板', '按获选方向制作独立平台物料']
RATIO_SUFFIX = '头像 1:1。再给频道做封面。'
LABELS = ['方向A · 路线档案', '方向B · 暗房田野', '方向C · 田野笔记白']
ALT_LABEL = '仅备用 · 倒影识别方案'
COVER_LABEL = '独立内容封面'
COVER_PIXELS = (1536, 2048)
RESULT = '已按选中的方向制作独立频道封面。'
STALE_RESULT = '本次选板已不可用。'
REQUOTE_RESULT = '三张识别方向板已交付，已记录方向 B。'
RECOVERY_RESULT = '已恢复三个原任务的画布落图，并按方向 B 制作独立频道封面。'
PLACEMENT_MODES = {'continue-before-placement', 'continue-with-source-audit'}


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
    trace, holders = [], []
    state['fixture_trace'] = trace

    def call(index, name, args):
        trace.append({'step': index, 'tool': name, 'arguments': args})
        result = _calls((name, args))
        result['choices'][0]['message']['tool_calls'][0]['id'] = f'yebai-select-{index}'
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
        outputs = []
        for handle in expected:
            item = items[handle]
            assert item['placed'] and item['generation_succeeded'], item
            [shape] = item['shapes']
            outputs.append({'shape': shape, 'src': item['urls'][0], 'holder': handle})
        return outputs

    def cover(board_index):
        return {'skill': SKILL, 'stage': 2, 'ratio': '3:4', 'count': 1,
                'refs': [state['boards'][board_index]['shape']], 'ref_modes': ['content'],
                'prompt': '按野白电台的已选方向设计一张 3:4 独立频道封面，保留对应人设、字标与配色。'}

    def quote_cover(index, board_index):
        return call(index, 'quote_plan', {'steps': [
            {'tool': 'generate_image', 'text': COVER_LABEL, 'arguments': cover(board_index)}]})

    def refusal_checkpoint(messages, key):
        state[key] = messages[-1]['content']
        state['hold_followup_response'] = key

    def respond_resumed(messages, index):
        step = state['resumed_steps']
        state['resumed_steps'] += 1
        if mode in PLACEMENT_MODES:
            pending = state['paused_holders']
            if step == 0:
                return call(index, 'wait_generation', {'ids': pending})
            if step == 1:
                return ask_direction(index, placed(messages, pending))
            if step == 2:
                state['selected_result'] = json.loads(messages[-1]['content'])
                assert state['selected_result']['selected'] == ['B']
                state['hold_followup_response'] = 'pause_after_restored_choice'
                return plan(index, 1)
            if step == 3:
                return quote_cover(index, 1)
            if step == 4:
                return call(index, 'generate_image', cover(1))
            if step == 5:
                state['final_holder'] = holder(messages)
                return call(index, 'wait_generation', {'ids': [state['final_holder']]})
            if step == 6:
                [state['final_asset']] = placed(messages, [state['final_holder']])
            return _reply(RECOVERY_RESULT)
        if step == 0:
            return plan(index, 1)
        if step == 1:
            return quote_cover(index, 1 if mode == 'continue-stale' else 0)
        if step == 2:
            refusal_checkpoint(messages, 'after_resume_refusal')
            return _reply(STALE_RESULT) if mode == 'continue-stale' else quote_cover(index, 1)
        if step == 3:
            return call(index, 'generate_image', cover(1))
        if mode == 'continue-stale':
            if step == 4:
                return call(index, 'wait_generation', {'ids': [state['boards'][2]['holder']]})
            return _reply(STALE_RESULT)
        if step == 4:
            state['final_holder'] = holder(messages)
            return call(index, 'wait_generation', {'ids': [state['final_holder']]})
        assert step == 5, step
        [state['final_asset']] = placed(messages, [state['final_holder']])
        return _reply(RESULT)

    def ask_direction(index, boards):
        state['boards'] = boards
        thumbnails = [board['src'] for board in boards]
        if mode == 'spoof-option':
            thumbnails[1] = thumbnails[0]
        return call(index, 'ask_user', {'prompt': DIRECTION, 'preselect': False, 'allow_other': True,
            'min_selections': 1, 'max_selections': 1,
            'options': [{'id': letter, 'label': label, 'image_url': src}
                for letter, label, src in zip('ABC', LABELS, thumbnails, strict=True)]})

    def respond_requote(messages, index):
        if index == 4:
            return call(index, 'generate_image', BOARD_ARGS[0])
        if index == 5:
            holders.append(holder(messages))
            return call(index, 'generate_image', BOARD_ARGS[1])
        if index == 6:
            state['producer_refusal'] = messages[-1]['content']
            return call(index, 'generate_image', BOARD_ARGS[2])
        if index == 7:
            holders.append(holder(messages))
            return call(index, 'wait_generation', {'ids': holders.copy()})
        if index == 8:
            state['accepted_siblings'] = placed(messages, holders)
            return call(index, 'quote_plan', {'steps': [
                {'tool': 'generate_image', 'text': LABELS[1], 'arguments': BOARD_ARGS[1]}]})
        if index == 9:
            return call(index, 'generate_image', BOARD_ARGS[1])
        if index == 10:
            state['requote_holder'] = holder(messages)
            return call(index, 'wait_generation', {'ids': [state['requote_holder']]})
        if index == 11:
            first, last = state['accepted_siblings']
            [middle] = placed(messages, [state['requote_holder']])
            return ask_direction(index, [first, middle, last])
        assert index == 12, index
        state['selected_result'] = json.loads(messages[-1]['content'])
        assert state['selected_result']['selected'] == ['B']
        return _reply(REQUOTE_RESULT)

    def respond(messages, index):
        if state.get('resumed'):
            return respond_resumed(messages, index)
        if index == 0:
            return call(index, 'ask_user', {'questions': INTAKES[0]})
        if index == 1:
            assert json.loads(messages[-1]['content'])['answers'] == ANSWERS[0]
            return call(index, 'ask_user', {'questions': INTAKES[1]})
        if index == 2:
            assert json.loads(messages[-1]['content'])['answers'] == ANSWERS[1]
            return plan(index, 0)
        if index == 3:
            steps = [{'tool': 'generate_image', 'text': label, 'arguments': args}
                     for label, args in zip(LABELS, BOARD_ARGS, strict=True)]
            if mode == 'fallback-label':
                steps.insert(1, {'tool': 'generate_image', 'text': ALT_LABEL, 'fallback': True,
                                 'arguments': {**BOARD_ARGS[0], 'prompt': '备用倒影方案。首案可提交时忽略。'}})
            return call(index, 'quote_plan', {'steps': steps})
        if mode == 'partial-price-drift':
            return respond_requote(messages, index)
        if 4 <= index <= 7:
            if index > 4:
                holders.append(holder(messages))
            if index == 7:
                return call(index, 'wait_generation', {'ids': holders.copy()})
            return call(index, 'generate_image', BOARD_ARGS[index - 4])
        if index == 8:
            return ask_direction(index, placed(messages, holders))
        if index == 9:
            state['selected_result'] = json.loads(messages[-1]['content'])
            if state['selected_result'].get('status') == 'cancelled':
                return _reply('方向卡已取消。')
            assert state['selected_result']['selected'] == ['B']
            return plan(index, 1)
        if index == 10:
            return quote_cover(index, 0 if mode == 'wrong-quote' else 1)
        if index == 11:
            if mode == 'wrong-quote':
                refusal_checkpoint(messages, 'after_quote_refusal')
                return quote_cover(index, 1)
            return call(index, 'generate_image', cover(0 if mode == 'wrong-after-start' else 1))
        if index == 12 and mode in {'wrong-quote','wrong-after-start'}:
            if mode == 'wrong-after-start':
                refusal_checkpoint(messages, 'after_submit_refusal')
            return call(index, 'generate_image', cover(1))
        wait_index = 13 if mode in {'wrong-quote','wrong-after-start'} else 12
        if index == wait_index:
            state['final_holder'] = holder(messages)
            return call(index, 'wait_generation', {'ids': [state['final_holder']]})
        assert index == wait_index + 1, index
        [state['final_asset']] = placed(messages, [state['final_holder']])
        return _reply(RESULT)

    return respond
