# 野白电台 · B 暗房田野 · 单张竖封续作

使用 Lovart 原方向板的完整 PNG，SHA-256 `0b3c4e51f9d93905c2154a27ab7edf0dd0871745733a2d84fa1b42fa0ff32d1e`。同阶段交付规格为一张独立小红书封面，3:4，1536×2048 PNG。按冻结简报核验人物、文字、390 px 阅读和画布重开。

原方向板来自历史项目。单张小红书竖封是本轮冻结的 QA 续作。历史方向板的稿件范围是核心三件。

[冻结简报](frozen-brief.json) · [B 原件](https://github.com/ganjmeng/ComfyArt/blob/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/originals/turn2-03.png) · [#1099](https://github.com/ganjmeng/ComfyArt/issues/1099) · [#1100](https://github.com/ganjmeng/ComfyArt/pull/1100)

## 本机回归与只读查价

真实 Chromium 使用正常 Reference 抽屉和 Composer 入口。固定 QA 计划经过共享报价与取消工具。参考抽屉、唯一内容参考和取消后画布原件均核对 `0b3c4e51…`。确认卡只列一个 3:4、2K 的 Flare Edit，取消返回 HTTP 202。此回归供应商请求与费用均为零。独立归档复跑 1/1，业务回执与首次逐字节相同。

官方只读查询记录 US$0.115 基础价。原生卡对应相同请求摘要 `2a8d2a87…`，采用官方有效折后价 US$0.1035。首次实线核价在开始前停住，确认了两种价格的字段差异。该次上传、生成提交和消耗均为零。

![共享报价卡和唯一的 B 参考](dry/02-native-local-quote.jpg)

[本机回执](dry/receipt.json) · [官方基础价回执](official-price-only.json) · [有效价回执](price-check/preview-price.json) · [归档复跑](dry/archive-replay.xml) · [锁定 ComfyArt 版本的 GitHub Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48272182210)

## ComfyArt 真图

确认卡一次 Start。供应商接收唯一 B 原件，按包含原文与真实素材链接的最终实参再次核价，实扣 US$0.1035。提交一次，完成任务 `240aef4aadfb41e69a5ca79f7064cd85`。供应商 PNG 为 1664×2224、SHA-256 `58a2dc667d766d594252c288817ee59a819cc434309ea4fb86b64e92a25a70fa`，通过应用结果入口下载得到相同字节。B 原件仍独立保留在项目中。QA 模型固定计划，供应商实际生成像素。

![真生成图原生交付后的 390×520 小红书尺寸预览](export/delivery-390px.png)

视觉焦点落在「野白电台」和男主角。微乱短发、眉眼、鼻梁与胡茬特征延续原锚，夜蓝、琥珀边光与湿地反射延续 B。390px 缩览逐字读回三段文字。按可见浅色像素测得中文字标 46px、英文 10px、内容标题 18px，内容标题低于预设的 24px 目标。检查项和文件证据落实到同一次生成。[审阅回执](review/visual-review.json)

[实际画布](live/03-actual-canvas.jpg) · [真 PNG 原件](live/provider-original.png) · [运行回执](live/receipt.json) · [最终复价](live/actual-price.json) · [实扣与次数](live/paid-fee.json) · [供应商事件](live/api-events.jsonl)

## 精确 1536×2048 导出

用共享 `create_frame`、`place_image` 和 `export_artboard` 工具，在独立画板保留实付原图并取居中的 1662×2216 区域，等比缩到 1536×2048。B 方向原图和供应商 1664×2224 原件保持可追溯。原生导出与冷重开工具栏的 1× PNG 同为 `326fc56e42eeb4c333d7b6a3f1794d90371d65863784c883e3fee1fe9a3e2240`。这个尺寸处理新增媒体费用为零。

![左起为 B 方向原图、供应商真图和 ComfyArt 精确画板](export/retained-B-native-artboard.jpg)

[交付 PNG](export/exact-delivery-1536x2048.png) · [精确画板回执](export/receipt.json) · [冷重开工具栏](export/cold-reopen-1x-control.jpg)

## Lovart 同阶段状态

原项目有三张已生成的方向板，页面仍停在未提交的方向卡。单张 QA 续作需要确认原项目选 B 与积分使用，同阶段竖封待生成。这轮只用已归档的方向原件核验 ComfyArt 的人物和视觉延续。

## 零媒体费用复跑

使用包含目标提交和应用构建树的本机 Git 仓库、Chromium、现有项目 Python 测试依赖、C 编译器及 Linux `/dev/shm`。脚本加载 app 原文件，将浏览器和运行环境限制为回环地址。替身模型固定验收计划，应用实际处理参考、报价与取消。

```sh
bash replay.sh /path/to/ComfyArt eeb3887955d1370b2a067c03f43f5b38f7113c69 \
  /path/to/turn2-03.png /path/to/new-output-directory

YEB_REPLAY_PHASE=export bash replay.sh /path/to/ComfyArt eeb3887955d1370b2a067c03f43f5b38f7113c69 \
  /path/to/turn2-03.png /path/to/new-export-output-directory
```

用 `COMFYART_QA_PYTHON`、`COMFYART_QA_PYTHONPATH` 和 `COMFYART_QA_CHROMIUM` 指定依赖路径。归档脚本的报价回归及尺寸回归各通过 1/1，后者的交付 PNG 与首次导出逐字节相同。回执保存分辨率、文件摘要、固定简报摘要、网络请求与 Chromium 截图。[尺寸复跑](export/archive-replay.xml) · [文件校验](SHA256SUMS)
