# #23 晨屿咖啡 B 案 21:9 终稿报价回测

此回测固定在 `a2f90b66`，包含 #1096 的 21:9 接续、主干 `9db92755` 和 #1207 的运行续租修复。使用的前端产物与历史实付方向板一致。#1208 处理 A 瓶标接缝，本次沿用纸面已独立通过的 B 瓶标。

原生画布使用同一张 1568×2352 三向板重建原件 `6a9e9877…`。回测逐字节核验画布图片，另外逐像素核对中段 B 与独立付费修补后的 B 图一致。Lovart 实付板 `43a16eb6…` 和 A/C/A 原答项已经核验。Lovart 停在方案选择卡。B 由隔离预检选择，历史项目的方向选择没有改动。

原生方向卡先保持空白，选择 B 后只为一张 Flare Edit 2K、21:9、一个内容参考的官网 Hero 终稿询价。取消同一张卡后，画布保留该原件。预检允许读取价格、余额与模型目录，供应商媒体调用被禁止。

本机和真实报价的 Chromium 回测各通过 1 项。WaveSpeed 的一笔真实询价返回 HTTP 200 和 US$0.1035，原生卡显示 11 积分。原生 Cancel 返回 HTTP 202，结束码 `user_stop:quote_declined`。供应商上传、生成和余额变化均为零。正式验收仍需核实真实交付的物理像素、B 构图、瓶标、文案及跨端裁切。

- [原生画布和实际报价卡](official-01/04-board-and-native-final-quote.png)
- [取消后保留同源画布](official-01/05-cancel-kept-paid-board.png)
- [脱敏回执](receipt.json)

原版 Gate 在 #1096 `3a03eb76` 上保留与当时主干相同的 17 个失败。相同前端的共享验证候选 `b87c295` 通过完整门禁。此处 `a2f90b66` 的定向单测结果为 109 项通过、4 项跳过。 [原版 Gate 报告](https://github.com/ganjmeng/ComfyArt/blob/a9abffd7a26debdb2be8ad9b4e811b08be0181c4/qa/hosted1096-3a03/REPORT.md)

```bash
./run.sh dry "$PWD/replay-dry"
```

`fixture/continuation.py` 固定 Lovart 参考、同源方向板、B 案裁片与原生接口契约。干跑不需要供应商凭据。正式审图仍需要由用户选向，然后取得可比较的双方终稿。
