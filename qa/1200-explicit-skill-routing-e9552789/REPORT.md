# #1200 旧版路由修复后的精确浏览器回归

精确提交 `e955278984d0d2c6d0a2b4e24199f8f2d857852c`，tree `8d9bf1fa8444322e64af614408ef10c9224799ed`，dist `4268f209ddceedee519f6e6b474af5cb3c0cfaa3`。三项原生 Chromium 回放均通过。除提交标识外，三份回执均与先前的 `64dc1d4a` 一致，无外部调用或新增费用。

| 场景 | 观察结果 |
| --- | --- |
| 正常交付 | 一次 Start，一次 Sunburst 4K 提交，回执和画布实测 2480×3312，下一轮请求尺寸仍为 3072×4096。 |
| 模型禁用后确认 | Start 202，`approved_model_changed`，应用生成入口无调用，上传和回环生成均为 0。 |
| 价格上调后确认 | Start 202，本地生成接口 409，`approved_price_changed`，上传和回环生成均为 0。 |

画布下载原件 SHA-256 仍为 `5b4591a6d9eb72e5a1fec5532f8c003ac3ccdf7f7a524a48e4b488c4b31dac38`。本次归档使用新提交的回执和 JUnit，截图沿用 `64dc1d4a` 的相同前端构建。请求卡、尺寸收尾和交付画布的截图像素完全一致。两张拒绝截图的非主要区域差异低于 0.01% 像素，内容与结果一致。 [尺寸回执](dimensions/receipt.json) · [禁用回执](unavailable/receipt.json) · [涨价回执](price-rise/receipt.json) · [截图来源](screenshot-provenance.json)

用本目录 `PIN.json` 替换尺寸回放或原 #1198 两项回放的 `REPLAY_PIN` 可复跑相同步骤。 [尺寸及截图归档](../1200-measured-delivery-64dc1d4a/REPORT.md) · [原始 #1198 夹具](https://github.com/ganjmeng/ComfyArt/tree/7f779a84aaddf7d414a13f0a76239c9df971e040/qa/1198-approved-reference-edit/fixture)

上一轮 `070928f4` 原版托管门禁 E2E 268/268，发现 1 项共享路由单测失败。技能默认模型盖过了显式已注册编辑模型。恢复原共享选择规则后，Pose Fission 与 Clothing Swap 的同名编辑模型贯穿报价和派发，Auto 仍采用技能预设，既有 YouTube 固定模型特例保留。#1200 `e8580be4` 定向 365 项、标准 CI 通过，集成候选定向 580 项通过。 [旧失败日志](previous-hosted-unit-red.log) · [旧门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47764946896) · [最新 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/47767389316) · [最新原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47767433255)
