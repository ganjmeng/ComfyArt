# QA offline recheck of #1235 on 402ac604

Exact tip `402ac6047cd36610b4da86d0a5d30dbc038a69c5`.
Tree `d84e9f550be0469bfb9abe1c09cd29e3b2cc6f46`.
Dist `a41783faa3bae71e5dcfcd4a735865412c30d4f1`, matching receipt `dist`.
Parent baseline `fec8dac6434bdf1607305ec0dc539ec96534f851`.

The archived replay used real WaveSpeed and was not rerun.

Viewed `baseline-rejected.jpg`: no direction card, status 「已暂停」, error `questions[0] needs options`.
Viewed `candidate-direction-card.jpg`: question card with A 「方向甲 · 深色声场科技感」 and B 「方向乙 · 明亮极简编辑风」, submit grey before a choice.
No post-submit screenshot is in the archive. Receipt `candidate_answer_replay.answer` records HTTP 202, selected `["B"]`, media_posts 0.

Schema change is in `api/mcp_tools/bot_tools.py`. Candidate `ask_user` requires either top-level `prompt` plus `options` with at least 2 items, or `questions`. Each grouped question requires either at least 2 options, or `allow_other: true` with an empty options list. Baseline schema has none of those `anyOf` constraints.

Runtime `bot_asks.validate_spec` behaves the same on both commits: missing options are rejected, two options are accepted, and open text with `allow_other` is accepted.

Offline tests on the tip:
- ask unit files `test_ask_multi_select_1027.py`, `test_ask_user_960.py`, `test_bot_asks.py`, `test_ask_persist_387.py`, `test_ask_answer_bubble_766.py`: 55 passed.
- `test_ask_multi_select_1027.py` alone: 9 passed.
- `test_e2e_ask_card_960.py`: 2 passed.

Baseline with the candidate multi-select test file copied in: 1 failed, 8 passed. The new schema test fails with `KeyError: 'anyOf'`.
Baseline `test_e2e_ask_card_960.py`: 2 passed. Those browser cases do not distinguish the model-facing schema.
