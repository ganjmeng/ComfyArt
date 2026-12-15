# #1192 换用 ComfyArt 实付源照后的可编辑交付

[我方原生稿](poster.png)在同照对照中胜过历史实付稿。加入[不同源照的 Lovart 稿](../../911/lovart-ai/photo-split-poster/originals/sDDpwye1JL3xmY8C.png)后，两名评审均更喜欢 Lovart。这个结果限制了[上次同用 Lovart 源照](../1192-zip-f98dae0d/README.md)的结论可以推广的范围。#1406 继续 Draft。

同源实付稿 | 同源原生稿 | 不同源照，仅风格参考
---|---|---
![实付稿](../1193-photo-split-paid-9cf4b30f/originals/poster.png) | ![本轮独立实作](poster.png) | ![Lovart](../../911/lovart-ai/photo-split-poster/originals/sDDpwye1JL3xmY8C.png)

- [两名 6.3 Astra](votes.json) 先看同宽源照和反序匿名双稿。320 宽锁票后再看 768 宽，两档审美及契合度均 2:0 选原生稿。江岸水平线衔接、楼群和倒影呼应更好。两名评审随后才看第三稿，均在两档将 Lovart 排第一，原生稿第二，实付稿第三。第三稿最后展示，有顺序偏差，不能算同照胜负。评审提到窗灯、纸纹与留白。可在不违反纯几何约束的前提下改进深色斜带占比和扶手衔接。
- [自主会话](live-verified.json) 26 次调用含 7 次看图，35 个形状、1 层标题、1 层原照，1200×1600。[重放](repeat-verified.json)与自主会话各冷开一次 Chromium，测试宿主持续运行，四份 PNG 同 SHA b29cf0d2。左半 960000 个像素与同裁切单图层对照一致。两轮导出自检都仅当前版本通过，缺导出、过期、追加生成均未通过。未新增付费。
- 同为 150×400 的左半分析图，实付稿和原生稿的亮度相关系数分别为 0.619、0.989，拟合亮度后的均方根误差分别为 38.87、6.95（范围 0–255）。原生稿此处有整数定位及缩放误差，不能混同上面的全尺寸同裁切对照。实付稿与单纯水平裁切加调色有明显差异，不能据此判定原因。

## 测试范围

复用[我方历史实付源照与成品](../1193-photo-split-paid-9cf4b30f/REPORT.md)。外接 6.3 Astra 仅收到[完整任务及 ZIP 正文](../1192-zip-f98dae0d/task.txt)、画布中的源照和工具返回，独立操作 MCP。[程序和构建固定版本](pin.json) 与上次一致。复用相同导入文本，没有交付旧稿、布局参数或动作。相同创意简报，另指定可编辑交付。未重跑付费生成或默认线上选技。参考照为生成示意。

[测量](metrics.json) 将两稿左半分别等比缩至高 400 像素，使用等高源照穷举整像素水平裁切，以亮度相关性选取最佳起点，再拟合全局亮度增益和偏置。合成对照检查已知裁切、同裁切加调色。该方法无法区分缩放、纵移、透视、局部重绘和其他变形。原生保真另在原始分辨率逐像素核对。

## 复跑

按[环境说明](../1192-zip-f98dae0d/README.md) 配置 REPO、ASSETS 和 OUT。使用本目录的副本，安装 NumPy 和 Pillow。以下复跑使用[去标识动作](recipe.json)，仅验证重建。自主创作必须从新项目开始，不给操作者任何旧稿或动作。

```bash
set -eu
cp ../1192-zip-f98dae0d/{check.py,verify.py,task.txt} .
node ../1192-zip-f98dae0d/probe.mjs "$REPO"
node ../1192-zip-f98dae0d/import-bundle.mjs ../1192-zip-f98dae0d/external.zip >read.txt
mkdir fixture
cp ../1086-cold-2b7bcb1f/fixture/{run.sh,loopback.c} fixture/
cp ../1192-zip-f98dae0d/reopen.py fixture/
bash fixture/run.sh "$REPO" "$ASSETS" "$OUT" &
pid=$!
python replay.py ../auto-reference-7eecf28d/client.py "$OUT/design" recipe.json
wait "$pid"
python verify.py "$ASSETS" "$OUT/design"
PYTHONPATH="$REPO/tests" COMFYART_SKIP_NODE_TESTS=1 python check.py "$OUT/design"
cmp poster.png "$OUT/design/after.png"
python metrics.py "$ASSETS"
```
