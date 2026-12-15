# 北岸一号 · 外部 ZIP 和原生可编辑交付

[完整任务](task.txt) 使用 [#1406 ec380cfd](https://github.com/ganjmeng/ComfyArt/blob/ec380cfd35cc496a82fb98efc818ef92985d767f/src/skills.ts) 的完整技能、[已确认简报](../../911/lovart-ai/photo-split-poster/turn2-notes.txt) 和[已选源照](../../911/lovart-ai/photo-split-poster/originals/mEIVzUYDWb9mNgem.png)。本次指定已有照片、可编辑交付与 1200×1600 导出，不重复请求付费。历史 Lovart 成品采用相同创意简报，未要求相同交付格式。

ComfyArt · 22 层原生稿 | Lovart · 历史成品
---|---
![原生海报](poster.png) | ![历史对照](../../911/lovart-ai/photo-split-poster/originals/sDDpwye1JL3xmY8C.png)

## 执行与判断

- 使用前次外部 ZIP 经 importSkillFile → skillTool(read) 返回的完整正文。用下附等内容 ZIP 在 [main f98dae0d](pin.json) 的前端导入器复读，ID 为 external，2921 字符，SHA-256 为 a13f5abe55b08972d1388dddfcd03008a9abab5657f394777a45deb6ecf8961d。文件存储使用测试替身。操作者只拿到任务和工具，未提供旧稿或操作顺序。
- 外接 6.3 Astra 通过 12 次 MCP 调用完成，其中看图 3 次。空白项目仅放入源照。设计师未看过匿名对照。模型输入由测试人员交接，未验证默认线上模型自行选技、读取 ZIP 或付费生成。保留 Draft。
- [两名独立 Astra](votes.json) 分别按相反顺序看同宽源照及匿名成品，320 宽先锁票，再看 768 宽。两档审美与简报契合均 2 比 0 选原生稿。日轮、楼群和横纹呼应实景。可继续检验标题「一」的字重和留白。未改稿后重计票。
- [自主结果](receipt.json) 和[新项目动作重放](repeat.json) 各重启一次 Chromium，测试宿主持续运行。20 个形状、1 层文字、1 张照片，前后逐层一致。左半 960000 个 RGBA 像素相对同裁切原图层差异为零。四次 PNG 同 SHA 113259b5ea87fa8d0cd24ccb7b1010e91ebad839a1778db4181af2341b029fba。额外回放共享自检，仅当前版本通过，缺导出、版本过期和另要一张新图均未通过。无报价提交。
- [动作](recipe.json) 已替换图层 ID。仅首轮自主，复跑用于检查重建。未上传工作台截图、会话或账户信息。

## 复跑

按[共享环境](../1086-cold-2b7bcb1f/README.md) 准备干净的固定版 REPO 并安装 Node 依赖。ASSETS 为 review-assets 根目录，OUT 为新目录，均使用绝对路径。在本目录副本中执行，使用 Chromium 和 Noto CJK。字体差异可能改变导出字节。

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
python ../1192-live-c35705cf/replay.py ../auto-reference-7eecf28d/client.py "$OUT/design" recipe.json
wait "$pid"
python verify.py "$ASSETS" "$OUT/design"
PYTHONPATH="$REPO/tests" COMFYART_SKIP_NODE_TESTS=1 python check.py "$OUT/design"
cmp poster.png "$OUT/design/after.png"
```
