# PULSE 09 动态海报静帧

同一中文提示、纯文输入与 A/A/A。先出静态主视觉，9:16 约六秒，静音。该证据完成范围为一张静帧和待回答的动效控制卡。

![Lovart 与 ComfyArt 真实同输入静帧对比](paired-originals.jpg)

Lovart 的银色尖刺与液滴更集中，两行大标题在缩览时更醒目。ComfyArt 用跨画面的银蓝金属和冷雾留白突出白色窄体主标题，完整显示「PULSE 09 · WINTER LIVE」与「2026.12.20 SHANGHAI」，画面只有指定两组文字。两张都是 9:16。ComfyArt 应用请求 1152×2048，Sunburst 的 `2k + 9:16` 实际返回 1440×2560，和 Lovart 原件的物理像素不同。 [ComfyArt 供应商原图](supplier-original.png)

| 原生正式报价 | 同一真实原图的原生回放 |
| --- | --- |
| ![原生静帧正式报价一行](01-official-quote.png) | ![原生画布保留同字节真实海报，动效卡尚未作答](03-native-replay.png) |

正式报价 US$0.09，首次 Cancel 无扣款。随后发起一次正式 Start。供应商接受一个静帧任务，钱包链核对扣款 US$0.09。本地 Usage 记录同一任务的 `generate_image` 与 `text_to_image` 两条已完成条目，每条 US$0.09，展示存在重复。

正式原生浏览器在等待动效卡 25 秒时超时。随后只读查询原任务取得 PNG。同一候选的零费回放用真原图验证了 1440×2560、源字节与画布字节一致，以及标题遮挡、主体幅度、背景运动三题均未回答。两个阶段均未发起视频任务。 [正式运行观察](native-paid-observation.json) · [真实运行红色 JUnit](live-native-red.xml) · [只读结果收据](supplier-result.json) · [原生回放](native-replay.json)

```bash
PULSE_REPO=/path/to/pinned/ComfyArt PULSE_FROZEN_ARCHIVE=/path/to/evidence-archive \
  bash fixture/run-offline.sh /path/to/new-replay-evidence
```

回放脚本只使用本地 Chromium、应用接口和回环供应商夹具。冻结 archive 可使用包含 `qa/1126-pulse09-static-original/receipt.json` 与 `911/lovart-ai/motion-poster-generator/originals/turn2-01.png` 的证据仓库。工作树必须与 `candidate-pins.txt` 一致。
