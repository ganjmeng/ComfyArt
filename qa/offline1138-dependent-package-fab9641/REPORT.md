# #1138 动态海报整包确认

确切提交 `fab9641102d759ccc936f35e3479cf8b447bff85`。仓库树 `a0cc2000088b20c663061d62950f952e983f2058`，使用提交内的 `dist` 树 `dc70599da7de4e04cb7d4ec7e0a0f554edace14c`。

通过技能广场进入画布后，真实 Chromium 发送用户 brief。第一张问询无预选，回答前没有报价或模型提交。随后仅出现一张报价卡，静帧 12 分、静音短循环 18 分，总价 30 分。用户按一次“继续生成”，应用先放入 1536×2048 静帧，再使用该落图本身作为视频首尾帧。报价卡、完成步骤及回复均未显示模型名称。[问询](full-questions.png) · [整包报价](full-one-quote.png) · [完成后的画布与聊天](full-canvas.png)

本机 HTTP 记录显示按顺序各提交一次静帧和动画，且首尾帧 URL 指向同一静帧的上传字节。动画 POST 指定 4 秒、3:4、`generate_audio: false`。两行价格各读取两次，界面只确认一次。Chromium 测试通过，使用合成静帧和无音轨 MP4 验证传递与落图。[请求与回执](full-wire.json) · [测试日志](browser.log) · [合成视频检查](ffprobe.json)

## 复现

在确切提交的工作树根目录，将 `test_full_package.py` 临时链接到 `tests/test_qa_full_1138.py`，使用已安装 pytest、Playwright 和 Chromium 的测试环境运行 `GATE=1 python -u /path/to/publish/local_chromium.py -q -s tests/test_qa_full_1138.py`。脚本使用随附的本机测试资源输出截图和请求记录。

## 同 brief 对照与验证范围

Lovart 的冻结「桐灯 TONG」左侧原图为 1536×2048，问询后生成静帧扣 15 积分，随后出现 126 积分的未确认视频报价。本机右侧使用 1536×2048 合成静帧和 48×64、4 秒、无音轨的合成循环，验证一次确认和执行顺序。右侧真实供应商成片与账务留待现场验收，本轮实际费用为 $0。 [Lovart 问询](https://github.com/ganjmeng/ComfyArt/blob/4d91c0f200bd4b2e50d057f57942ac849da4706f/911/lovart-ai/animated-poster/03-turn1-top.png) · [Lovart 静帧与后续报价](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png) · [Lovart 静帧原文件](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/originals/Rs3FIhZJfiBn7gJO.png)

内置调度与 ACP 共用报价行授权和 SQLite 预留。测试覆盖错误来源、报价上浮、错页回执、取消及恢复重试。定向组合 436 项通过，另有 TypeScript 与 Vite 构建结果。旧候选的步骤行会显示模型名称，当前截图记录修正后的显示。 [定向套件](integration-targeted-final.log) · [ACP 续跑](acp-package-targeted.log) · [MCP 入口](acp-package-ingress.log) · [旧候选步骤行](model-label-before.png) · [TypeScript](typecheck.log) · [Vite](build.log)
