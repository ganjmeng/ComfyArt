# #39 AI 服装换装原生 Chromium 回放

精确 Draft [#1119](https://github.com/ganjmeng/ComfyArt/pull/1119) 在 `bded93d5aaaa010b87b368dc73a3e039fdce8791` 通过 1 项 Chromium 回放测试。Git tree 为 `01e32897e9c4e6f5ec1d4e2644328f774c898678`，`dist` tree 为 `15727f3ef2d8775ce89b0fd15254ed397de323bd`。规划模型和供应商均在本机回环运行，新增费用 $0。供应商夹具加载了 `88cbd358` 历史实付成品与完整提示词，历史供应商费用为 US$0.117。 [脱敏回执](EVIDENCE.json) [历史归档](../../911/ours/clothing-swap/main-88cbd358/notes.txt)

- 从 Skills wall 进入原生输入框，按人物、宝蓝 T 恤顺序分别上传冻结 PNG，使用 Lovart 冻结陈述。`88cbd358` 历史实付轮只发了技能和两张图。本轮复用其实际答案 A「整体换成蓝色T恤」，保留单题、零预选和可编辑的自定义输入。
- 报价前未调用供应商出图。Start 点击一次，HTTP 202；回环收到一次 Sunburst Edit POST，参数 `3:4`、`2k`。两张 multipart 上传按人物、服装的顺序进入 POST，分别与源 PNG SHA-256 相同，提示词也与历史 SHA-256 相同。
- `wait_generation` 返回 `done`，确认一张成品落到画布。画布原件为 PNG `1664×2224`，SHA-256 `3e585cf288da2b79b23a4941af1d13d29e53b5fb9a2f90001eaeace988db5f23`。历史 `88cbd358` 对同一原件触发过尺寸验收拒绝。本次保留像素和原字节，画布对象按宽度 1536 显示，高度约 2053。应用用文字结束，未追加问询或继续请求。

## Lovart 与 ComfyArt 历史成品对照

两张成品均保留人物发型、侧向视线、手插口袋的站姿、裤装及配饰，用图 2 宝蓝短袖替换白色长袖与黑色背心。两边都保留胸前矩形印花；ComfyArt 画面里的 T 恤下摆在画面左侧更松、更突出。Lovart 原件 `1536×2048`，ComfyArt 原件 `1664×2224`。当前画布内两张输入缩略图初始位置有重叠，聊天区仍可分别辨认两张引用。视觉对照来自两边的归档原件，当前回放验证交付行为。 [Lovart 问询与原件](../../911/lovart-ai/clothing-swap/notes.txt)

![Lovart 与 ComfyArt 的历史实付成品](../../911/ours/clothing-swap/main-88cbd358/lr.png)

## 当前 Draft 截图

![人物与服装引用](00-composer.png)

![零预选问询](01-intake.png)

![单张换装图报价](02-quote.png)

![原生画布交付](03-canvas.png)

[复跑说明](fixture/README.md) [测试输出](browser.log)
