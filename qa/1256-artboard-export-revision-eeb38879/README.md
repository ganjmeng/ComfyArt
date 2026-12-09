# #1256 · 原生导出与当前画板内容版本

最终候选 `eeb3887955d1370b2a067c03f43f5b38f7113c69`，tree `5337dc4ef6b6a72abfe73065805bd2d7d178c17a`，dist `d97f6dc535852a6912faa0757e69d7127f85ca72`。

野白的三组实际 Chromium 回放验证修改后的 A 需要重导，B 可独立核验。仅改变参考 C 时 A+B 仍可正常交付。普通长画布读取 20,580 字符，六次真实定向核验各为 572 字符。 [回放、截图与实际原件索引](browser/README.md)

![野白长画布实测，旧版本 A 被标为过期](browser/screens/stale-a-terminal.jpg)

SONA 的真实 Composer 导出、聊天持久化、项目保存和冷重开使用相同内容版本。五次 WaveSpeed DeepSeek 请求完成，实报 US$0.011577480。首轮 4c944162 验证因长摘要截断和夹具步骤上限暂停，七次文字请求 US$0.013752048。两轮实报合计 US$0.025329528，媒体调用均为零。 [成功复验、版次与账本](sona-live/README.md) · [首轮截断及账本](https://github.com/ganjmeng/ComfyArt/tree/4710ca9271b7270b1fc9d7bb9e4e54542a890ef7/qa/1256-artboard-export-freshness-4c944162/sona-live-hold)

![真实 SONA 外部 ZIP 导出完成后展示的最终回复](sona-live/screens/after-canvas.jpg)
