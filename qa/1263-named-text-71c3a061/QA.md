# QA #1263 named-text closeout on 71c3a061

Verdict: PASS for the five recorded Composer paths on exact 71c3a061.

Pins: head 71c3a061f1344e4110355b38df0807856865094a, tree 30bdea58385f5dac8c2b9e54072a0bdaa0fb669d, dist 0cb30f9ce364457fe2019ba1dfae84ec100d6083.

Replay: archived fixture qa/1262-named-text-guard-71c3a061/fixture at review-assets d07dedbb7646bd8b6aedefcf5d0bee54c65c305d, stage candidate. Result: 1 passed in 18.76s. Supplier quotes, uploads, submissions 0. Spend $0.

Harness notes: launched /usr/bin/google-chrome because /usr/bin/chromium is absent; scratch moved from noexec /dev/shm to /tmp. Initial SONA export is not byte-equal to archived SONA PNG 0f494006...daf6. Decoded pixels differ on 6902 glyph-edge pixels; the visible text is still 铝镁合金声学腔体. YeBai initial export is byte-equal to archive ca482af2...32b9. Later unchanged-export checks compared against this run initial exports, not the archived SONA bytes. Product closeout assertions were not weakened.

Observed:
- rejected-explicit-edit: terminal error. Card says 已核实 2 张 PNG。未核实指定的文字修改。 Native and persisted text remain 铝镁合金声学腔体. Completion sentence is not shown.
- export-only-with-incidental-error: terminal done. Reply 已按各自要求交付 SONA 与野白的 1× PNG。 Earlier failure card remains above in the same chat.
- retry-edit-and-export: terminal done. Reply 已将 SONA 文字改成「铝镁合金声学外壳」，并按各自尺寸交付两份 1× PNG。 SONA board shows 铝镁合金声学外壳.
- already-matching-literal: terminal done. Reply SONA 指定图层已是「铝镁合金声学外壳」，并按各自尺寸交付两份 1× PNG。 SONA board shows 铝镁合金声学外壳.
- matching-literal-in-wrong-frame: terminal error. Same unverified-text card. Named text is 铝镁合金声学外壳 but parent is YeBai B, and SONA no longer shows the Chinese material line. Small 铝镁合金声学外壳 is visible on the YeBai board.
