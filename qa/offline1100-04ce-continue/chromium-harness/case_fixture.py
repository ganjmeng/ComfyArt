"""Script one genuine paused paid turn, Continue, and a new same-chat request."""
from test_a_class_fullapp_e2e_911 import _calls, _last_tool_json, _reply

SKILL = 'creator-identity'
BRIEF = '为原创播客与视频创作者「野白电台 YEBAI LAB」设计一套个人创作者视觉识别系统：主打城市微徒步与轻量户外装备测评，覆盖 YouTube、小红书与播客频道，整体克制干净带胶片户外质感，需要统一头像、频道横幅与内容封面视觉体系，暂无现成标志或头像照片。'
ARCHIVE = '2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef'
GOAL = BRIEF + '头像 1:1。总共一张图。'
BOARD_LABEL = '创作者方向板 A'
FRESH_REQUEST = '新任务。总共一张图。请做一张全新的正方形频道头像。'
FRESH_LABEL = '新的独立频道头像'
FRESH_DONE = '已完成新一轮独立频道头像。'
RESUME_CHECK = '已检查这次继续请求。'
BOARD_ARGS = {'skill': SKILL, 'stage': 1, 'ratio': '16:9', 'count': 1,
              'prompt': '制作一张野白电台临时方向板，标签为方向板 A。'}
FRESH_ARGS = {'skill': SKILL, 'stage': 1, 'ratio': '1:1', 'count': 1,
              'prompt': '制作一张全新的正方形频道头像，独立于原来的方向板和封面。'}


def scripted(state):
    trace = []
    state['fixture_trace'] = trace

    def call(index, name, args):
        trace.append({'step': index, 'tool': name, 'arguments': args})
        result = _calls((name, args))
        result['choices'][0]['message']['tool_calls'][0]['id'] = f'yebai-continue-{index}'
        return result

    def quote(index, label, args):
        return call(index, 'quote_plan', {'steps': [
            {'tool': 'generate_image', 'text': label, 'arguments': args}
        ]})

    def respond(messages, index):
        phase = state.get('continue_probe_phase', '')
        if not phase:
            if index == 0:
                return quote(index, BOARD_LABEL, BOARD_ARGS)
            if index == 1:
                return call(index, 'generate_image', BOARD_ARGS)
            return _reply('第一张方向板已提交。')
        phase_step = state.get('continue_probe_index', 0)
        state['continue_probe_index'] = phase_step + 1
        if phase == 'resume':
            if phase_step == 0:
                args = {**state['extra_args'], 'prompt': '请求在恢复后的同一任务里额外生成一张 3:4 封面。'}
                state['resume_args'] = args
                return quote(index, '续跑额外封面', args)
            state.setdefault('resume_results', []).append(messages[-1]['content'])
            return _reply(RESUME_CHECK)
        if phase_step == 0:
            return quote(index, FRESH_LABEL, FRESH_ARGS)
        if phase_step == 1:
            return call(index, 'generate_image', FRESH_ARGS)
        if phase_step == 2:
            result = _last_tool_json(messages, 'ids')
            assert result and len(result['ids']) == 1 and result.get('submitted', True), result
            [state['fresh_holder']] = result['ids']
            return call(index, 'wait_generation', {'ids': [state['fresh_holder']]})
        assert phase_step == 3
        result = _last_tool_json(messages, 'results')
        assert result and result['status'] == 'done' and len(result['results']) == 1, result
        [item] = result['results']
        assert item['id'] == state['fresh_holder'] and item['placed'] and item['generation_succeeded'], item
        [shape] = item['shapes']
        state['fresh_asset'] = {'shape': shape, 'src': item['urls'][0], 'holder': item['id']}
        return _reply(FRESH_DONE)

    return respond
