# #24 M21 同源实付转绘

冻结原片 SHA-256 为 `cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb`，A/B 选择为内置扁平 2D 赛璐璐与静音。实拍是咖啡馆里手持白杯的人物，与冻结简报的海边手冲字样有出入。按双方同一原片核对人物、杯子、背景、推近节奏与风格。

![归档源片和真实供应商成片的五个采样点](source-and-output.png)

保留人物、白杯、窗边背景和 OPEN 字样。暖色哑光色块与黑描边稳定，脸部光影、衣物纹理和窗景简化。右侧同源技术与画面阶段通过。Lovart 仍在 264 积分的视频报价，双侧成片验收待补。 [历史同源归档](../1098-anim-2d-originals/README.md)

## 单次真实提交

共享工具使用供应商声明的计价公式和本地源时长显示 US$1.10 上限。确认后上传同源一次，对实际参数发起一次精确询价。报价、Usage 和唯一账单一致，实付 US$0.99。Usage 分别展示 Agent 工具与供应商工具，账单只出现一笔扣款。 [确认截图](live-price-quote.png) · [脱敏传输记录](supplier-safe-ledger.jsonl) · [终态回执](receipt.json)

唯一任务 `4512a0f3eade49648dbb3f5af9be1618` 返回 960×960、H.264、30 fps、5.000000 秒、单视频轨。 [供应商原始 MP4](supplier-original.mp4)

实时原生回合已 Done 且落了一个视频形状，浏览器夹具在读取前因多条等待结果报错。同任务原件随后在精确构建上零费回放，画布读取 SHA 与供应商原件一致，Chromium 已解码并播放。 [实时夹具反例](live-harness-red.xml) · [原生回放通过](native-archive-replay.xml)

![实际供应商原片在 ComfyArt 原生画布播放](native-playback.png)

实测产品提交 `5072e1d7`。Draft `c69199cc` 仅同步定价配置的回归摘要锁，前端产物保持同树。194 项定向通过、4 项按已有配置跳过。 [定向回执](formal-focused.xml) · [正式精确 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/47973395465)
