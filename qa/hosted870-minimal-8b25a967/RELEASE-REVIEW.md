# #870 共享修复的合入复核

三条 Ready PR 以 `main@9db927553255a86a232e4efd698da977db7cac9e` 为基线，提交仍与门禁组合相符。共 23 个互不重叠的改动路径，生产改动只有 #1160 的 `bot/local_llm.py`，前端产物一致。普通 PR CI 已通过。 [#870](https://github.com/ganjmeng/ComfyArt/issues/870) · [改动与原版门禁](REPORT.md)

| PR 和精确提交 | 独立复核结论 |
| --- | --- |
| [#1160](https://github.com/ganjmeng/ComfyArt/pull/1160) · `88f3a1498be0cb06f8b7fa36528e3f1b99d2be60` | 新阶段重新报价和 Start、旧范围继续、同首帧别名拒绝及 SQLite 恢复均有回归。定价途中 Stop 的提交、预留和用量为零。退款后的重提限于新确认。合成的提交前取消和拒绝从完成数移除，保留工具事件。派发后回报 `submitted:false` 或传输错误的计数沿用既有路径，更晚到达的 HTTP 提交竞争在 [#1184](https://github.com/ganjmeng/ComfyArt/pull/1184) 追踪。 [源码、定向及 Chromium 记录](https://github.com/ganjmeng/ComfyArt/blob/bc9ae329621893e69338ef6cb2273ee6a8fd1744/qa/offline1160-presubmit-completion-88f3a14/REVIEW.md) |
| [#1162](https://github.com/ganjmeng/ComfyArt/pull/1162) · `734998cf43a1248d874c7afe1b3210683da48e81` | 英文选项最后一个实际字形止于 345.22 px，卡边界为 347 px，旧测量把尾随空格算到 348.84 px。截图前后同 SHA。关闭换行可触发原溢出断言，原间距、裁切及滚动条断言均保留。仅改测试。 |
| [#1164](https://github.com/ganjmeng/ComfyArt/pull/1164) · `e37b7e099410574ef5e6f8fbb4ed8ac72343d8ed` | Chromium 解码本机定格图，验证营造海报的自然尺寸、完整显示和居中；同一地址换错误横图会失败。两个 Motion 模板验证播放时间前进。SVG 验真实像素、下载原件和拒绝态。普通海报卡片覆盖媒体地址，远程 CDN 和原素材视觉需另测。仅改测试。 [截图与反例](../offline1163-media-svg-e37b7e0/REPORT.md) |

![离线 Chromium 中真正解码的 3:4 营造回归图](../offline1163-media-svg-e37b7e0/yingzao-portrait.png)

组合 `8b25a9675431bec62c420cb8263806a193969558` 原版门禁退出 0。UNIT 6,537 通过、26 跳过，E2E 215/215，Node 462，TypeScript 与构建通过。裸主干 17 条失败已逐条映射。 [精确托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47590661445/job/145896024076) · [主干失败映射](../hosted870-main-9db9275/failure-mapping.tsv)

独立工程、QA 与界面范围复核在上述提交完成。仓库同提交签收与 EL 合入确认待录。按 #870 的单一合入顺序推进，最终主干原版门禁退出 0 后关闭 #870。 [合入口径](https://github.com/ganjmeng/ComfyArt/issues/78#issuecomment-6856918869)
