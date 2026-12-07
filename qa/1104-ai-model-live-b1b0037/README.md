# #28 电商头肩底图实付复测

固定简报「帮我做一张电商详情页用的模特头肩底图，3:4竖版。不要编品牌名、价格和数字。」没有参考图。Lovart 原卡选 A/A/A，依次为「女 · 清冷东方 · 中国 · 象牙白」、「纯白」和「直接出 1 张 3:4 成品」。ComfyArt 原生两题 A/A 补齐人物方向和背景。简报已给定单张和画幅，流程继续沿用。固定计划器回包使两次官方报价和付费用到同一提示词。供应商报价、生成、账务和媒体是实时的。 [Lovart 确认页](https://github.com/ganjmeng/ComfyArt/blob/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/ai-model/qa/qa-01-submitted.png)

| 核对项 | 结果 |
| --- | --- |
| 精确 Draft | 源码 `b1b0037cabe89286958577942dff4a9732f48c68`，tree `5c1cc40f4b7e7c09262d5035111917c28cb197c5`，dist `d2488ea759e30229cef65159c7ead0b3e43a9843` |
| 官方报价 | Sunburst 文生图，3:4 / 2K，US$0.09 一张。首次点 Cancel，供应商任务、上传和钱包变化为零 |
| 当前实际出图 | 独立原生 Start 一次，WaveSpeed HTTP 200 任务 `a0ba048b9f3a449191f843239dfb0210`，无参考、无上传，落图一张。报价、Usage 账与钱包差均为 US$0.09 |
| 文件 | 请求的画布规格 1536×2048，供应商按 3:4 / 2K 档位实际返回 1664×2224（宽高比差 -0.24%，长边 2224 px）。画布下载保留返回尺寸和 PNG 原字节，SHA-256 为 `5ae43a7fb98a556c58f16fe2fa420f5cb30146888ab9d3c1fa4932a49e2bdce4` |
| 两位独立视觉复核 | 白底、柔光、完整头顶、自然肩颈和无字无标通过。人物高且偏右，右肩贴边，肤质比 Lovart 更精修。左边有排版区，上方和右侧连续留白不足，冻结电商版式 HOLD |
| 公开签收 | 这是一次真实原生出图证明。当前构图、精确像素要求和发布签收仍待验 |

Lovart 以 15 积分交付 1536×2048，人物较低且偏左，散发侧望，右上可直接排字。历史 ComfyArt 以 US$0.045 经直接供应商调用交付 880×1184，同样提供右上留白，人物相对更小。当前实际文件右侧 28% × 上方 75% 范围内约 66.2% 像素亮度 ≥250，两张冻结真图均为 100%。区域统计可复跑，用于说明内容占位，不是自然人像质量评估。 [Lovart 原件](https://github.com/ganjmeng/ComfyArt/blob/34417ff33b0e72312b7ca22f55dd282d85ff477f/911/lovart-ai/ai-model/result-original.png) · [历史 ComfyArt 原件与记录](https://github.com/ganjmeng/ComfyArt/blob/a6518c3420dc7cbe1293c6f7b6d30159d0473fe4/qa/911-historical-portraits/REPORT.md#28-电商模特底图)

![Lovart、历史 ComfyArt 和当前 ComfyArt 三张付费原图](review/paid-original-comparison.jpg)

- [取消报价回执](quote/evidence.json) · [原生真实生成回执](live/evidence.json) · [供应商请求流水](live/supplier-ledger.jsonl)
- [真实 PNG](live/supplier-original.png) · [原生画布截图](live/03-canvas.png) · [图像区域测量](review/pixel-measurements.json)

## 零费用原件回放

测试把这次真实原件固定为回环供应商的唯一响应，浏览器走同一简报、两题 A/A、一次 Start、一个本机生成任务和一张画布下载。回环拦截不读取供应商密钥。脚本在下载时校验原件哈希、实际像素和标准比例档位。准备固定源码的 ComfyArt 工作树、测试依赖、Playwright Chromium 和 C 编译器，运行下面的命令。

```bash
AIMODEL_TEST_PYTHON=/path/to/test/python \
bash fixture/run-replay.sh /path/to/ComfyArt /path/to/fresh-evidence
```

如环境将测试依赖安装在独立目录，可通过 `AIMODEL_TEST_PYTHONPATH` 补充路径。运行环境需允许本机回环端口。图像三版对照及亮度统计由 `fixture/compare.py` 读取三个原始 PNG 生成。

该回放在同一固定版本的 Chromium 实测通过 1/1，原画布下载保留 `1664×2224` 和 `5ae43a7f…bdce4`，零新增供应商费用。 [回放截图](replay/03-canvas.png) · [测试报告](replay/browser.xml) · [回放回执](replay/evidence.json)
