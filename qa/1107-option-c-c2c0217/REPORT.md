# #27 棚拍上身图，#1107 草稿的历史 C 选项回放

原生 Chromium 在草稿提交 `c2c0217d4410f996b85fa9c9c026813e665e907f` 通过。源码树 `cea66b5341c21e6aa99b3a7d3d7fb5de7e82eb25`，前端树 `5522485abbd6adf5c374bde6d3849072daa66659`。从技能广场进入，上传冻结原衣。服装参考 SHA-256 为 `fc5b929f447fd698f7496913d63a37ce614589888d50186fd3d410bfcc181165`。 [回执明细](EVIDENCE.json) · [Chromium 结果](browser.log)

首张问询选择女模特、皇家蓝纯色主体与整体廓形、亚洲人。第二张问询选择 **C，浅米色无缝背景，3/4 侧身半身，单手轻拉下摆**。两张问询初始均未选中选项。 [首张问询](01-question.png)

![第二张问询的 C 选项](02-question.png)

应用显示一行报价，一次浏览器 Start 返回 HTTP 202。本机替身观察到一次引用上传以及一条 `openai/gpt-image-2.6-sunburst/edit` 生成 POST。请求为 3:4、2K、单张原衣引用，提示词沿用历史 C 选项的完整英文原文。成功落图一张，自检 1/1/1 通过。 [原生报价](03-quote.png) · [供应商请求载荷与摘要](EVIDENCE.json)

![原生画布中的原衣与历史 C 上身图](04-canvas.png)

本机供应商替身返回历史获批运行 `dbed74e1` 的 C 成片。当前画布下载为 **880×1184 `image/png`**，与历史原件逐字节相同，保留原件尺寸。SHA-256 `e7fa57f2fc55d98ea362665ad019c7f995b60f96ba593868bd42659c2a130490`。历史授权属于原运行。本次回放的外部供应商调用和新费用均为零。 [同字节归档 PNG](../../911/ours/studio-model/main-dbed74e1-optC-color/original.png)

## 回放

在隔离检出准备固定前端产物、项目测试依赖和 Chromium。启动前加载仅允许回环 TCP 的拦截器，本次执行附带空环境。本用例复用 #1107 的既有浏览器夹具，在仓库根目录执行以下命令。路径基于已检出的 `review-assets` 工作树。

```bash
case_archive=/path/to/review-assets
case_fixture="$case_archive/qa/1107-option-c-c2c0217/fixture"
export STUDIO_REFERENCE_PNG="$case_archive/911/lovart-ai/studio-model/input/garment-input.png"
export STUDIO_HISTORICAL_PNG="$case_archive/911/ours/studio-model/main-dbed74e1-optC-color/original.png"
export STUDIO_HISTORICAL_PROMPT="$case_archive/911/ours/studio-model/main-dbed74e1-optC-color/prompt.txt"
export STUDIO_PINS="$case_fixture/pins.json"
export STUDIO_LOOPBACK_PRELOAD=/path/to/localhost-only.so
export STUDIO_OUT=/tmp/studio-option-c-new
bash "$case_fixture/run.sh" with-garment
```
