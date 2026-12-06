"""Run normal Local/MCP dispatch with fixture provider results only."""
import asyncio
import json
from pathlib import Path

import pytest
import test_paid_gen_guard as rig
from ComfyArt.api import paid_guard, wavespeed
from ComfyArt.api.bot_send import compose_provider_text
from ComfyArt.bot.local_llm import LocalLlmProvider
from ComfyArt.bot.skill_output import apply_generate

SID = 'creator-identity'
BRIEF = ('帮我为野白电台 YEBAI LAB 做一套创作者视觉识别系统，针对城市微徒步与轻量户外装备测评。'
         '覆盖 YouTube、小红书、播客。没有现成标志或头像照片。')
BOARD_IDS = ('shape:micro-lines', 'shape:darkroom', 'shape:field-notes')
BOARD = 'gen:2'
ASSET = ('Avatar', 'YouTube banner', 'Social cover')
TITLES = ['Identity boards', 'Individual platform assets']


async def replay(final_count, stage_update, brief=BRIEF):
    quote_cards = []
    price_rows = []
    monkeypatch = pytest.MonkeyPatch()
    submits_ctx = rig.submits.__wrapped__(monkeypatch)
    submits = next(submits_ctx)

    async def price(_model, args):
        price_rows.append({key: args.get(key) for key in ('width', 'height', 'ratio', 'refs', 'ref_modes')})
        return 0.03, 'mock price', ''

    async def confirm(_provider, spec, turn, _handle, **_kwargs):
        guard = paid_guard.TURNS[turn.chat_id]
        quote_cards.append({'units': len(spec['lines']), 'used_before': len(submits),
                            'item': guard.plan_item, 'cap': guard.cap, 'user_count': guard.user_count})
        spec['confirmation_id'] = 'mock-start-' + str(len(quote_cards))
        return 'start'

    monkeypatch.setattr(wavespeed, 'quote_detail', price)
    monkeypatch.setattr(LocalLlmProvider, '_confirm_plan', confirm)
    monkeypatch.setattr(LocalLlmProvider, '_quote_route', staticmethod(lambda tool, args, position=0: ('mock/image', args)))
    calls = []
    for index, rows in enumerate(([(i, '16:9') for i in BOARD_IDS], list(zip(ASSET, ('1:1', '16:9', '3:4')))[:final_count])):
        if stage_update:
            calls.append(('update_plan', {'steps': [
                {'text': title, 'status': 'done' if offset < index else 'active' if offset == index else 'pending'}
                for offset, title in enumerate(TITLES)
            ]}))
        args = [dict(skill=SID, prompt=name, ratio=ratio, count=1, **({'refs': [BOARD], 'ref_modes': ['content']} if index else {})) for name, ratio in rows]
        calls += [('quote_plan', {'steps': [{'text': row['prompt'], 'tool': 'generate_image', 'arguments': row} for row in args]})]
        for i, row in enumerate(args):
            calls += [('generate_image', row), ('wait_generation', {'ids': [f'gen:{1 + i + (3 if index else 0)}']})]
    try:
        error, events, _ = await rig._local(monkeypatch, calls, typed=brief, user_text=compose_provider_text(brief, skill_name=SID))
        return {'final_count':final_count, 'stage_updates':stage_update, 'brief':brief, 'error':error, 'cards':quote_cards, 'prices':price_rows,
                'submitted':[{k: args.get(k) for k in ('prompt', 'width', 'height', 'ratio', 'refs', 'ref_modes')} for _,args in submits],
                'refusals':[{'id': e.id, 'text': e.text} for e in events if e.t == 'tool_result' and getattr(e, 'is_error', False)]}
    finally:
        submits_ctx.close()
        monkeypatch.undo()


async def main():
    cases = [await replay(count, staged) for count, staged in ((1, False), (3, False), (3, True))]
    texts = ['', 'YouTube 横幅要 16:9。', '头像 1:1，横幅 16:9，封面 3:4。', '先出方向板 16:9。']
    rows = [('Board', '16:9'), ('Avatar', '1:1'), ('Banner', '16:9'), ('Cover', '3:4')]
    ratios = [{'user_text': text, 'ratios': [apply_generate({'skill': SID, 'prompt': prompt, 'ratio': ratio}, SID, user_text=text).get('ratio') for prompt,ratio in rows]} for text in texts]
    typed = await replay(3, True, BRIEF + '头像 1:1，横幅 16:9，封面 3:4。')
    out = {'cases': cases, 'typed_case': typed, 'direct_explicit_ratio_scope': ratios}
    Path('../creator-shared-phase-probe.json').write_text(json.dumps(out, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps([{'final_count': c['final_count'], 'stage_updates': c['stage_updates'], 'submits': len(c['submitted']), 'error': c['error']} for c in cases], ensure_ascii=False))
    assert [len(c['submitted']) for c in cases] == [4, 4, 6]
    assert not cases[0]['error'] and cases[1]['error'] and not cases[2]['error']


asyncio.run(main())
