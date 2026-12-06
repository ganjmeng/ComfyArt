# #1138 与 #1156 Chromium 联合复验

候选 `fe87574a16dcd02151bc74118fd7eb66b86941a2`，源码树 `6c9de0eb8360fc779cf71460054dee529c1bdbcd`，前端打包树 `b71839828cf2ca18b1b480c53ac42d7f19a06246`。Chromium 156 在原构建上执行。模型输出与供应商端点均为本机替身，未发真实请求，实际费用为零。

## 桐灯静帧与短循环

| 轨迹 | Chromium | 确认卡与提交 | 画布结果 |
| --- | --- | --- | --- |
| #1138 固定 4 秒 | 6 项通过，34.94 秒 | 一个双行套餐，12 + 18 = 30 测试积分，确认前零生成、确认后两次替身 POST | 1536×2048 静帧，48×64 的 4 秒静音循环替身，两者 3:4 |
| Lovart 同答项 6 秒 | 1 项通过，7.49 秒 | 一个双行套餐，12 + 18 = 30 测试积分，确认前零生成、确认后两次替身 POST | 1536×2048 静帧，48×64 的 6 秒静音循环替身，两者 3:4 |

两条轨迹由三步、零预选的单张问询卡进入报价。报价以 `source_step=1` 标记依赖，后续动画从 `wait_generation.placed_output` 读取真实画布 shape。提交的首尾帧引用同一张静帧原件，主产物计数始终为一。SQLite 中只产生一条已批准的静帧估算，金额是替身的 0.12 美元。账务事件记录生成时的 holder，动画参数记录等待成功后实际落图的 shape。首跑额外断言混用了这两个 ID，修正临时脚本后复跑了整组。产品 checkout 与归档原件均保持原样。

Lovart 冻结对照使用相同的 6 秒自填、中轴构图、暖雾、瓶身反光、文字呼吸、3:4、静音及限制项。Lovart 首帧原图也是 1536×2048。视频报价未确认，冻结路径没有 MP4。ComfyArt 两个纯色替身只验证询问、确认、请求依赖、画布、媒体解码与账务行为，视觉质量与真实费用仍待实图验证。 [Lovart 画布](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/06-turn2-canvas.png) · [原件](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/Rs3FIhZJfiBn7gJO.png) · [冻结笔记](https://github.com/ganjmeng/ComfyArt/blob/d99f4ac967559464314d2e89f18bc36a2f7c4af1/911/lovart-ai/animated-poster/turn2-notes.txt)

[4 秒确认卡](4s/full-one-quote.png) · [4 秒画布](4s/full-canvas.png) · [4 秒原始请求与账务估算](4s/full-wire.json)

[6 秒确认卡](6s/full-one-quote.png) · [6 秒画布](6s/full-canvas.png) · [6 秒原始请求与账务估算](6s/full-wire.json)

## 收据边界

- 附加动效参考触发一条可见的能力拒绝。对话没有重试按钮，零价格请求、卡或提交。旧 run 为 `stopped`，Continue 返回 409，修改输入后可发起新 turn。 [拒绝截图](4s/reference-refusal.png) · [原始回执](4s/reference-wire.json)
- Managed 普通图片的刷新价格持平时提交一次，浏览器回执带回同一个任务及 holder。涨价与 Stop 发生在提交前，两例均 HTTP 409、零替身 POST。丢失已成功的浏览器回执后，账务为 `unknown` 且金额为空，重放未重复提交。 [持平](4s/managed-same-price.json) · [涨价](4s/managed-price-increased.json) · [Stop](4s/managed-stop-during-reprice.json) · [回执丢失](4s/managed-missing-browser-receipt.json)
- 同一候选的独立 managed 关联静帧本机 HTTP 探针以已批准行的 reservation id 关联 0.04 美元估算与 0.03 美元替身收据，Usage 只显示 0.03 美元的一条记录。该探针单独运行。 [原始 Usage 行](linked-usage-receipt.json) · [探针](linked_usage_replay.py)

## 重放与校验

用 Python 3.12、Playwright、候选仓库测试依赖、Chromium、FFmpeg、C 编译器和中文字体。脚本验证 HEAD、源码树和打包树，编译本机回环限制，以清洁环境运行。结尾回收临时测试链接。

```bash
POSTER_PYTHON=/path/to/python POSTER_CHROMIUM=/path/to/chromium \
  ./replay/replay.sh /path/to/ComfyArt 4
POSTER_PYTHON=/path/to/python POSTER_CHROMIUM=/path/to/chromium \
  ./replay/replay.sh /path/to/ComfyArt 6
```

[4 秒 JUnit](4s/browser.xml) · [6 秒 JUnit](6s/browser.xml) · [机器摘要](SUMMARY.json) · [临时测试改动](harness.patch) · [凭据扫描](SANITIZATION.txt) · [SHA256SUMS](SHA256SUMS)

这两次回放复用固定输入 `animated-poster-tong-dependent-package`。发布包保留可执行输入和同提交观察，历史实付数据留在原冻结记录。 [固定用例](https://github.com/ganjmeng/ComfyArt/blob/1613307b7119c5779e2827f53d19b4d5b83a9897/qa/regression-cases/cases.json)

## 托管完整门禁

原版门禁在 Ubuntu 22.04 上以回环网络和干净环境运行，验证同一提交、源码树和 dist 树。UNIT 6,699/6,725，26 跳过，零失败和设置错误。E2E 217/217，462 项 Node 测试、TypeScript、Vite 均通过，门禁退出 0。正式 PR #1174 的评审头仍为 `361578e`，这份门禁绑定精简候选 `fe87574`。 [托管作业](https://github.com/ganjmeng/ComfyArt/actions/runs/47604855048/job/145941039893) · [原版 stdout](hosted-gate/stdout.log) · [统计](hosted-gate/gate-counts.json) · [提交和环境](hosted-gate/runtime.txt)
