# QA #1259 native PNG delivery check on 244d7fea

Verdict: PASS for exact 244d7fea.

Pins: head 244d7feac46794e8315ee98cf7ad21698a48e7a7, tree 83c4831a390030543ad7f57a3be18abdb3150fd3, dist d97f6dc535852a6912faa0757e69d7127f85ca72.
Baseline replayed for contrast: eeb3887955d1370b2a067c03f43f5b38f7113c69.

Replay: archived scripts qa/1258-native-export-intent-244d7fea at review-assets ebb5aa1cc6f0d96967782c6b89044cf88a560650. Inputs matched frozen hashes: original PNG 326fc56e..., ZIP 2a56aae1..., patch 00d07b53.... Candidate 1 passed in 11.00s. Baseline 1 passed in 8.46s. External model calls, media calls, supplier submits 0. Spend $0.

Harness notes: launched /usr/bin/google-chrome; scratch moved from noexec /dev/shm to /tmp; python /workspace/.venv-review/bin/python. Assertions unchanged. No paid DeepSeek rerun.

Observed:
- candidate: terminal done. Reply 标题已复排并导出一张原生 PNG。 No failure card and no internal assertion. Self-check pass, expected 1, placed 1, missing 0, exported artboards 1. Exported PNG 1536×2048 sha256 4677e12d2526415cd1d58f061e912182188829484c0a40d181bec0417e02678f.
- baseline: same reply, then yellow card 目标核对未通过：要 2 张图，已生成 0 张，画布上 0 张。缺 2 张。 and assert 'done' == 'verified'. Terminal error. Same exported PNG sha256.
