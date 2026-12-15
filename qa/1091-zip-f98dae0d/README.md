# #1091 木语工坊 · 外部 ZIP 双图交付

ComfyArt 原生新稿 | 同图历史原生稿 | Lovart 历史成品
---|---|---
![九层新稿](poster.png) | ![原生旧版](../1092-kigu-native-final-75f7993d/green/agent-final.png) | ![历史对照](../../911/before-after/lovart/originals/turn2-03-final-16x9.png)

## 结果与限制

[两位 6.3 Astra](votes.json) 匿名反序独立读图，360 宽先锁票，再看 1200 宽，等比 Lanczos 缩放。两档文字可读性均为新稿、旧原生、Lovart。360 宽时只有新稿的「效果示意 · 非实拍」被两人完整读出。1200 宽三稿都能读出。两档审美和自然可信度均为 Lovart、新稿、旧原生。新稿保留完整照片和笔筒投影，但旧桌黄色水痕仍显刻意。Lovart 的木纹与磨损更自然，品牌压窗框。三稿仅前两张同源，不能把对 Lovart 的比较记作同图签收。

- [实作任务](task.txt) 延续[历史双图简报](../1092-kigu-native-final-75f7993d/replay/frozen_brief.py)，限定原生可编辑、禁止重绘。After 走 Dock，Before 走 Reference。没有代选、重新生成或付费。参见[双图及历史反例核对](../1091-kigu-archive-f98dae0d/check.mjs)。
- 在 [main f98dae0d](pin.json) 用前端 importSkillFile 和 skillTool(read) 读入[外部 ZIP](external.zip)，存储用测试替身。正文与 [#1393 指令](https://github.com/ganjmeng/ComfyArt/blob/1738d2d46e1a8271a786af02d544fa7e4b3de26f/src/skills.ts) 完全一致，SHA-256 9222c5314165454b2205b09ef19f53211a1ab4879fa4cb694f3842b9f856700b。人工衔接文本到独立外接 6.3 Astra，仅给任务和工具返回。未验证默认模型自主读取或从零生成。
- [自主实作](live-verified.json) 12 次 MCP 操作。[新项目重建](repeat-verified.json) 使用[脱敏动作](recipe.json)。两个项目分别重启 Chromium，测试服务保持运行。九个可编辑层，左右各 1024×1024 整图、底栏 128 像素，四个文字层。四次 2048×1152 导出均为 0a3eb5772dc4e966d455559f53cc2b4042f8eac2dcaea49458d45aebeffd780c。Sol 的 12 项检查通过。
- 另用[共享自检回放](check.py)核对记录。f98dae0d 在「不要重绘或生成」误报缺两张，改成「不要生成」则通过。导出的 PNG 仍可用。修复前此自检会失败，独立于浏览器与导出校验。

## 复跑

参见[环境](../1192-zip-f98dae0d/README.md)，使用固定 REPO、review-assets 根目录 ASSETS 和新目录 OUT，均为绝对路径。在本目录副本执行，须有 Chromium 和 Noto CJK。重放只验证重建，不作新创作计票。

```bash
set -eu
node probe.mjs "$REPO"
node import-bundle.mjs external.zip >read.txt
sha256sum read.txt
mkdir fixture
cp ../1086-cold-2b7bcb1f/fixture/{run.sh,loopback.c} fixture/
cp reopen.py fixture/
bash fixture/run.sh "$REPO" "$ASSETS" "$OUT" &
pid=$!
python replay.py ../auto-reference-7eecf28d/client.py "$OUT/design" recipe.json
wait "$pid"
python verify.py "$ASSETS" "$OUT/design"
cmp poster.png "$OUT/design/after.png"
PYTHONPATH="$REPO/tests" COMFYART_SKIP_NODE_TESTS=1 python check.py "$OUT/design"
```
