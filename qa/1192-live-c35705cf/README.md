# #1192 北岸一号 · 同源原生排版

在 [c35705cf](pin.json) 上，外接 6.3 Astra 从 Reference 中的江岸黄昏源照开始，经真实 MCP 自主完成构图与导出。没有交给操作者旧稿、已有排版参数、参考答案或操作顺序。

## 比较范围

- [源照](../../911/lovart-ai/photo-split-poster/originals/mEIVzUYDWb9mNgem.png) 的 SHA-256 以 82f8b5a9 开头，[Lovart 海报](../../911/lovart-ai/photo-split-poster/originals/sDDpwye1JL3xmY8C.png) 以 41047926 开头。两份历史原件来自 review-assets a0cf4465。原始确认见 [Turn 2](../../911/lovart-ai/photo-split-poster/turn2-notes.txt)。
- [任务](brief.txt) 采用同一简报、历史已选答案与 [#1406 的排版段](https://github.com/ganjmeng/ComfyArt/blob/3e201961778e9569696f43f2d2550f777faddf7d/src/skills.ts)。固定 1200×1600，要求原生可编辑。仅执行源照就绪后的排版。未启动生成、计费或 PR 默认付费流程，未走默认线上模型或导入技能。#1406 仍为草稿。
- 旧本地 39 层初稿 b219d76a 与 31 层反馈精修 36a175cc 当前不可见。此次重新制作，不作为前两版复测，不增加配对计数。

## 本次成品与历史对照

ComfyArt 原生排版 | Lovart 既有成品
---|---
![54 层原生海报](poster.png) | ![历史海报](../../911/lovart-ai/photo-split-poster/originals/sDDpwye1JL3xmY8C.png)

[两位独立 6.3 Astra](votes.json) 先看同宽源照，按相反顺序看匿名成品。320 宽锁票后才看 768 宽。两档审美与简报契合各 2 票投原生稿。标题易读，岸线从照片延伸到几何楼群，江面倒影延续高光。两位均建议缩小右下弧线，给倒影留空间。选票仅反映这个案例，未按建议改稿后再计票。盲评视图用 ImageMagick convert 的 Lanczos 滤镜等比缩至指定宽度，移除元数据。

## 测量

- [自主会话](receipt.json) 35 次工具调用成功，含 10 次看图。画板在重启 Chromium 后逐层比对一致。54 个直接子层含 52 个原生形状、1 个可编辑文字、1 张照片。保留 Reference 原图。服务端持续运行，ComfyUI 宿主用测试替身。
- 原照片 1152×2048 取左侧 768×2048，等比置入 600×1600。仅在复导完成后另建仅含同一照片层的对照板。部分形状的边界穿过中线，最终左半 960000 个像素与对照的 RGBA 差异为零。
- [新项目重放](replay-receipt.json) 重新分配图层 ID。两次运行各自重开前后共四份 1200×1600 导出均与 [poster.png](poster.png) 同字节，SHA-256 为 `f0ee14c107240b5e1489ab5d51581c2f900ca695dc370a3333ac622960cb3164`。冷开复验与重建均通过。重建沿用动作记录，仅第一轮为自主设计。
- [动作记录](recipe.json) 用临时符号替换图层 ID，去掉只读 get_canvas。保留几何、文字、调整、看图与导出操作。未包含账户、工作区截图或会话记录。

## 复跑

按[共享环境](../1086-cold-2b7bcb1f/README.md) 准备固定版本应用 REPO，ASSETS 为 review-assets 根目录。OUT 为不存在的目录，路径均为绝对路径。复跑需要 Chromium、中文字体与 Python 3.11+。原环境提供 Noto CJK，字体回退可能影响字节。以下命令在本目录用 Bash 执行。

```bash
mkdir fixture
cp ../1086-cold-2b7bcb1f/fixture/{run.sh,loopback.c} fixture/
cp reopen.py fixture/
bash fixture/run.sh "$REPO" "$ASSETS" "$OUT" &
pid=$!
python replay.py ../auto-reference-7eecf28d/client.py "$OUT/design" recipe.json
wait "$pid"
python verify.py "$ASSETS" "$OUT/design" > "$OUT/verified.json"
cmp poster.png "$OUT/design/after.png"
```

若做新创作，另开干净项目，仅提供 [brief.txt](brief.txt) 和[本地客户端说明](../auto-reference-7eecf28d/README.md)，由独立操作者替代 replay.py。最多 64 次工具调用，空闲超时 360 秒，操作结束发送 finish。新创作单独评估，不要求与已存成品同字节。
