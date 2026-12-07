# #28 第二次真实出图：电商头肩底图与上右留白

沿用 Lovart 冻结的无参考中文简报、单张 3:4、女性清冷东方与象牙白肤色、纯白背景。保留两题 A/A。原生同简报首轮真实模型过于居中且靠上，左侧留白可用，上方和右侧被头、发与肩侵入。当前候选通过共享 `visual_guidance` 字段补齐版式：优先用用户指定位置；要求给文案留空时明确连续空间；无明确位置的电商头肩底图让主体位于左下并完整保留头部。约束同时进入规划提示、报价和发送，同一条约束只添加一次。 [首次实际验收及 HOLD](../1104-ai-model-live-b1b0037/README.md)

| 核对项 | 结果 |
| --- | --- |
| Exact Draft 源码 | `4f0f78d2d0ff849795dea6493315913322ca86dc`，源码树 `ad9951fdafc31122fac028534e7de9f99b2dacd3`，保持同 `d2488ea759e30229cef65159c7ead0b3e43a9843` dist |
| 官方验证 | 新建冷目录、同一简报、两题 A/A、Sunburst 文生图 3:4 / 2K、无参考上传。单价 US$0.09；报价卡 Cancel 后零任务零费用 |
| 实付验证 | 一次 Start、一次实际任务 `87db87caf7614a7596831a3b17600990`、一张落图。报价、Usage 及钱包差为 US$0.09。两轮累计 US$0.18 |
| 原图与画布 | 实际 1664×2224，宽高比差 -0.24%；画布并未缩放或重编码下载，供应商原件与下载 SHA-256 均为 `d44523ce1b30f37d8d524dd8e4fb5cc4125ded79b67e65a2aa4c5e75f6c5dc77` |
| 回归 | 737 项定向测试。零付费的原件回放 1/1，仍是一次 Start、一个本机任务、同尺寸同 SHA。正式门禁另行记录 |
| 核验边界 | 问答与计划器回包由夹具冻结。官方报价、真实生成、账务及原件分别留有请求与原生画布回执。其他角度、换装和长期身份一致性待单独验 |

两位独立复核者通过**单张电商头肩排版底图**的视觉验收。新图头部完整，肩颈自然，质感柔和，背景肉眼近白，无字、标识、数字或价格。人物位于左下，头顶部约从画高 49% 起，Lovart 约 27%。右侧 28% × 上方 75% 的亮度 ≥250 像素从首轮 66.2% 升到 100%，与 Lovart 的相同测区一致。这张更适合加文案，独立肖像的视觉重心比 Lovart 偏低。实际文件仍有近白像素差和精确尺寸偏差。文案排版、多帧和发布签收仍待验。 [亮度和尺寸统计](review/pixel-measurements.json)

![Lovart、历史成图、当前原生首轮与改版原件](review/paid-original-comparison.jpg)

- [实付原件](live/supplier-original.png) · [真实生成后画布](live/03-canvas.png) · [实付回执](live/evidence.json) · [供应商流水](live/supplier-ledger.jsonl)
- [取消报价回执](quote/evidence.json) · [零费原件回放](replay/evidence.json) · [定向回归 JUnit](unit-4f0f78d2.xml) · [托管源码与产物固定值](hosted-copy-space-pins.json)

## 回放

在可监听本地回环、已装 Playwright Chromium 与测试依赖的环境中，使用干净的精确 ComfyArt 工作树。只读取归档真图，无供应商密钥。

```bash
AIMODEL_TEST_PYTHON=/path/to/test/python \
bash fixture/run-replay.sh /path/to/ComfyArt /path/to/new-evidence
```
