# #1097 与 #1098 M21 视频同 brief 验收

精确候选 `ed06ea6400201ac1f04ad6a486614a62caa16c89`，树 `c352e52aa47c500edc082c164a5a7e6858d56388`，前端 `bd7f04ec71091a69c724d06eb642885e5afe6fce`。通过 Chromium、生产 HTTP MCP、WebSocket 及真实画布重放。LLM 由脚本提供，报价、上传和生成端点均使用本机回环替身。实际供应商调用与费用均为零。

## Lovart 冻结点和 ComfyArt 对照

| 阶段 | Lovart 冻结证据 | ComfyArt 浏览器证据 |
| --- | --- | --- |
| 源片缺失 | 问风格和音频，答 A 沿用内置风格、B 静音 | 一张两题零预选卡，保留自由输入。A/B 后自然回复请上传源视频，正常等待，零报价和生成。[缺片问询](missing/02-missing-video.png) · [等待](answer-only/02-awaiting-source-video.png) |
| 传入同一 M21 | 原片进引用栏，一张 Seedance 2.5 卡，界面报价 264 积分/视频，归档停在继续前 | 画布原片回读哈希相同，一张 Wan 3.0 确认卡，1:1、5 秒、480p、静音。31 积分来自测试替身。Start 前一次价格读取，零供应商素材上传与生成。[原片和报价](quote/02-source-and-frozen-quote.png) · [报价参数](quote/evidence.json) |
| 确认与交付 | 冻结归档未点击继续 | 一次 Start、一次原片上传、一次同模型提交。等候回执与画布交付相连。可见蓝色测试片。[测试成片画布](mock-continue/03-mock-continuation-canvas.png) · [请求和回执](mock-continue/evidence.json) |

归档对照使用同一句原始请求和同一份附件。两边积分数分别来自独立体系和本机替身，无法据此比较成本。M21 原片 960×960，容器 5.056 秒，视频轨 5.041667 秒，含双声道音轨。请求按 brief 使用整数 5 秒。原件 SHA-256 `cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb`。 [Lovart 问询](https://github.com/ganjmeng/ComfyArt/blob/6303825f898bd028b581c18d3fcb0373381a148d/911/anim-2d/lovart/04-turn1-result.png) · [Lovart 报价](https://github.com/ganjmeng/ComfyArt/blob/6303825f898bd028b581c18d3fcb0373381a148d/911/anim-2d/lovart/06-turn2-quote.png) · [冻结 M21](https://github.com/ganjmeng/ComfyArt/blob/6303825f898bd028b581c18d3fcb0373381a148d/qa/97-real-skills/M21.mp4)

## 报价、实际提交与拒绝证据

旧 `a233ce67` 使用 MiniMax-H3 目录估算，唯一提交走 Kling O3，供应商请求缺源片与结构化静音。当前共享路由按目录能力选择 `alibaba/wan-3.0/reference-to-video`，计价使用一个引用占位符，实际提交则绑定一次上传的 M21 原始字节。两端请求的模型、比例、时长、档位及 `generate_audio:false` 一致。浏览器 `mcp_command_result` 报告原 holder 和 `task1`，等待接口返回同一 holder 与画布输出 shape。 [旧证据](https://github.com/ganjmeng/ComfyArt/issues/1097#issuecomment-7452485582) · [当前请求及回执](mock-continue/evidence.json)

下载后 `ffprobe` 读到的蓝色样片为 960×960、5.000 秒、单视频轨。它是预制的本机替身。真实供应商接受报价、原片转绘质量、实际交付像素、音轨和费用均待实际生成验证。报价行的标题来自测试模型，标题已有时长和静音描述时会与系统追加的参数重复。 [替身文件](mock-continue/verified-mock-silent.mp4) · [实际确认卡](quote/02-frozen-quote.png)

- 缺引用但显式静音，或模型同时漏写引用和音频字段，均无原生目录读取、供应商价格调用、素材上传和提交。省略两个字段覆盖 quote 和 direct 两条实际入口。 [缺引用且显式静音](missing-ref-quote/evidence.json) · [quote 省略两字段](missing-both-controls/evidence.json) · [direct 省略两字段](missing-both-direct/evidence.json)
- 无效 shape 在创建报价卡前拒绝。批准后把 M21 改成另一份确实已上传且哈希不同的视频，或把静音改为生成音轨，均无额外报价、供应商素材上传或提交。改源截图的蓝色视频是用户测试上传的第二个原件，两张引用缩略图可见。 [无效引用](invalid-ref-quote/02-malformed-reference.png) · [改源](changed-ref/03-mismatched-submit.png) · [改音轨](changed-audio/03-mismatched-submit.png)
- 取消一次已展示的报价，保留原片和零素材上传、零生成。[取消](cancel/03-quote-cancelled.png) · [回执](cancel/evidence.json)

## 重放

需仓库测试依赖、Playwright、Chromium、FFprobe 和 C 编译器。脚本校验精确提交、Git 树、打包树和 M21 哈希，限制服务到本机回环。若测试和 Playwright 安装在不同 Python 环境，可用 `POSTER_EXTRA_PYTHONPATH` 提供 Playwright 的模块目录。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium ./run-suite.sh /path/to/ComfyArt /path/to/M21.mp4 /path/to/new-results ed06ea6400201ac1f04ad6a486614a62caa16c89 c352e52aa47c500edc082c164a5a7e6858d56388 bd7f04ec71091a69c724d06eb642885e5afe6fce
```

[机器摘要](SUMMARY.json) · [证据脱敏记录](SANITIZATION.txt) · [校验清单](SHA256SUMS)

[同提交定向测试和门禁](verification/REPORT.md)
