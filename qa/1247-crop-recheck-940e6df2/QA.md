# QA #1247 精确 940e6df2：Loomi 与 LinkedIn 裁切 $0 复核

精确 head `940e6df2e7a69820cd85f102ce93c4de076650bd`，tree `abcf72a5a319234b97490f47edd2c2960aaba8ff`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。检出干净。

归档在 review-assets `bc4f2c4700a6180a7df4bdc1ada2ef4332db1922`：

- `qa/1226-view-canvas-real-loomi-crop-940e6df2/`
- `qa/1226-view-canvas-real-linkedin-crop-940e6df2/`

两份归档的 SHA256SUMS 全部 OK。外部技能 ZIP 归档里真实模型首请求 HTTP 400 是 #1249 修的问题，不作为本层失败，本次没有重跑真实供应商。

## 命令

Loomi：

```sh
bash fixture/run.sh /path/to/ComfyArt /tmp/loomi-real-crop-fixed /workspace/qa-1249/review-assets
```

LinkedIn：

```sh
bash fixture/run.sh /path/to/clean/ComfyArt /tmp/linkedin-c-proof \
  /path/to/review-assets ./inputs
```

本机没有 `/usr/bin/chromium`。夹具文件未改，只通过环境变量把浏览器指到 `/usr/bin/google-chrome`，Python 用 `/workspace/.venv-review/bin/python`。LinkedIn 启动器默认把预加载库写到 noexec 的 `/dev/shm`，本次把 `LINKEDIN_TEST_TMP` 设为 `/tmp`。断言未改。

## 结果

Loomi：`1 passed in 14.47s`。四张图与 `d799fff1211f0e68d15fa0e742a199b5491d2a77` 的 `qa/1226-view-canvas-real-loomi-crop-50868d32/` 逐字节一致：

- 1546×423 `bdc342a642b65271d4f08eceea7eb4208c5cabddee6e90ab024295cb8e18bb35`
- 320×88 `b3bedb26b551d7389bcae2a519cf711bdbacbe8bc093841853051e0bfa9c16e4`
- 390×107 `5ceecf9c0f94571d151d9109182e1d7a27a735006572ef8e3ed3a9706f15ee5e`
- 组合图 `8dbf603209975f5fa7ae1365d5a2a43866dd1fdc50d3907670c72e532734e31f`

`receipt.json` 与钉在 `940e6df2` 的 Loomi 归档回执逐字节一致，sha256 `d6567aa40255b519f088570e524ff6845456ea33914aa704ebe673e0c9c9d398`。相对新 1× 裁片 RGB 差为 0，320 和 390 相对独立缩放也为 0，冷重开后预览逐字节一致，供应商花费 0。

LinkedIn：`1 passed in 12.95s`。六张 MCP 裁片、两张对照图、头像保留区模拟图和 `receipt.json` 都与钉在 `940e6df2` 的 LinkedIn 归档逐字节一致。`receipt.json` sha256 `15f67f4504b5d324fdfcece4f021d94f62f38aedbfc71eb1cd8d1b75fb419c14`。新 1× PNG 仍是 `827fd93a701de75ebb9b1f30c9e553b80eb62e3bef09482a9917e5fe201d354d`。精确裁片相对新 1× 的 RGBA 差为 0，手机预览相对独立 Chromium 缩放的 RGBA 差为 0，重开后六张裁片逐字节一致，供应商花费 0。

`linkedin-reopened-canvas.jpg` 与归档不是逐字节相同：本地 `340521f7b69c3da1cadcaa91d96fe89ca70cc0dfd200b15ba449f6ebba5cb062`，归档 `802ceb84a3cf52cd7f0fe1825c29183c8a76bc521b4218a82dc5a4abcbd924ba`。差异在画布周围的界面文字和工具栏。画板内部区域 `[940,730,1780,1150]` 与 `[1500,760,2100,1120]` 的差异像素都是 0。放大差异图是 `linkedin-reopened-canvas-diff-amp.png`。这张界面截图不改变六张裁片的结论。

## 目视

Loomi 1546×423 裁片三行字完整：Loomi Studio、AI 绘画教程 · 创意工作流、每周二 / 周五更新。蓝色笔触从右侧靠近文字，末端有橙色和桃色。320×88 和 390×107 是同一块画面的缩小，字和笔触都在。

LinkedIn x=252 和 x=0 的裁片里，职位行、两行标题和姓名都完整。x=252 右侧有青色网格，x=0 右侧网格不在裁片里。头像保留区灰块在左侧，没有盖住文字。重开后的画布仍是 Direction C 画板。对照图左边是 Lovart 历史 C，右边 ComfyArt 试排更暗，没有左边那条亮蓝波纹。归档写明右侧方向未选，交付仍是 HOLD。本层只验收裁切预览，不签 LinkedIn C 方向，也不签 YouTube 实际发布裁切。
