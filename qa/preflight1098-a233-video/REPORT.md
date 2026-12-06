# #1097 实拍视频转 2D 动画 · #1098 浏览器证据

候选 `a233ce675972d37cef605df1c98c8e246166491d`，整树 `2e773aa49f0930e1fd838360ad1ac9c2dc0d371b`，前端打包树 `4264ddcbe845a8ced443cac7be7216196e0a7036`。Chromium 实际操作上传、问询、确认与画布，经生产 HTTP MCP。模型回复由脚本提供，供应商只接本机回环。零真实供应商调用和费用。

## 已核对的问询和报价停点

| 轨迹 | 实际结果 | 证据 |
| --- | --- | --- |
| 缺视频 | 原始纯文进入一张两题零预选问询，提交按钮置灰。零价格调用、零报价卡、零生成。 | [问询画布](missing/02-missing-video.png) · [回执](missing/evidence.json) |
| A/B 后继续等待素材 | 选 A 沿用内置风格、B 静音。脚本自然回复「请上传源视频」。当前版正常完成该轮，`self_check=skip, reason=awaiting_input`，没有多余 LLM 重入或生成。 | [正常等待](answer-only/02-awaiting-source-video.png) · [当前回执](answer-only/evidence.json) |
| 旧版 A/B 等待提示 | `5e4968f` 对相同原文、答项和提示发出欠交视频的自检消息，要求模型继续生成。旧版严格断言失败，实际未调用供应商。 | [旧回执](before-natural/evidence.json) · [失败日志](before-natural/browser.log) |
| 上传 M21 后停在报价 | 同一对话通过浏览器上传原视频并发送冻结的第二句话。一次估算确认卡在等待，标注 MiniMax-H3，未调用价格端点，未提交任何生成请求。 | [确认卡及原视频](quote/02-source-and-frozen-quote.png) · [报价来源](quote/evidence.json) |

冻结源 `M21.mp4` 是 960×960、容器 5.056 秒、视频轨 5.041667 秒，含双声道音轨。原件 SHA-256 `cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb`，Git blob `6e7bacf3615f6326241735e2477f1a8b2bef520b`。浏览器上传后从画布原件地址下载，SHA-256 与冻结文件相同。5 秒是同 brief 的整数请求，原视频精确时长另行留证。Lovart 左侧冻结在报价，未点击继续。 [Lovart 缺视频问询](https://github.com/ganjmeng/ComfyArt/blob/6303825f898bd028b581c18d3fcb0373381a148d/911/anim-2d/lovart/04-turn1-result.png) · [Lovart 报价](https://github.com/ganjmeng/ComfyArt/blob/6303825f898bd028b581c18d3fcb0373381a148d/911/anim-2d/lovart/06-turn2-quote.png)

确认卡还显示了文案异常，约 4 积分低于测试设置的 10,000 积分确认线，卡片却写「达到了」。点击前保持待确认符合该技能的强制确认要求。 [卡片原文](quote/02-frozen-quote.png)

## 本机继续暴露的提交缺口

批准前仍是零生成。点击一次 Start 后，HTTP 返回 202。模型调用将真实 M21 shape 和 `generate_audio=false` 交给 MCP。浏览器请求使用 `feature=reference_to_video`、`reference_videos=["comfyart/M21.mp4 [input]"]`、1:1、5 秒，已经丢失结构化静音设置。

实际唯一一条本机供应商 POST 去往 Kling O3 参考视频端点，内容只有比例、时长和提示词。请求缺少视频字段，供应商素材上传计数为零，结构化静音字段也缺失。共享报价路由此前返回空，价格卡走 MiniMax 估算，与最终端点不能对账。严格 E2E 就此失败。右侧蓝色 MP4 由本机假供应商预制，本身没有音轨，不能用于证明源视频发生转绘或实际供应商遵守了静音。 [确认与原视频](mock-continue/02-source-and-frozen-quote.png) · [真实请求、shape 和字段](mock-continue/evidence.json) · [严格失败日志](mock-continue/browser.log) · [标记为本机替身的画布](mock-continue/03-mock-continuation-canvas.png)

## 重放

需仓库 Python 测试环境、Chromium、Playwright、FFprobe 和 C 编译器。脚本校验精确仓库版本和 M21 哈希。默认跑三条通过的验证，最后一条命令单独重现仍失败的请求契约。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./reproduce.sh /path/to/ComfyArt /path/to/M21.mp4 /path/to/new-results

POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./reproduce.sh /path/to/ComfyArt /path/to/M21.mp4 /path/to/new-results mock-continue
```

[机器摘要](SUMMARY.json) · [校验清单](SHA256SUMS)

本轮是隔离本地预验，正式 Draft 分支保持原提交。1193 条定向测试与中英文 #687 浏览器用例通过。下一步共用报价与提交的已登记视频路线，按供应商 schema 约束原视频引用和静音意图，并在签署的供应商原图上核对时长、画幅与音轨。若选中路线无法携带所需素材或参数，应停在确认前并提示。 [定向 JUnit](related-tests/unit.xml) · [双语 JUnit](related-tests/bilingual.xml) · [M21 和 Lovart 原件索引](frozen-m21.json) · [固定输入](../regression-cases/runs/a233ce6-1097.json)
