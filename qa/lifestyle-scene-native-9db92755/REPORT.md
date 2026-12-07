# #18 KAIRO Studio 生活场景同字节回放

公开主干 `9db927553255a86a232e4efd698da977db7cac9e` 的原生 Chromium 回放通过。Git tree 为 `6c5662f159610ab2b9987ed839bb383d95eea6c5`，`dist` tree 为 `74d0b8fd4e5b19d719248280999ebab5097191b7`。本次使用 #1085 历史实付的 Flare Edit 原件和完整提示词，本机回环模拟规划与供应商，新增费用 $0。历史单张供应商费用为 US$0.1035。 [机器回执](EVIDENCE.json) [历史设计及账务](../1085-lifestyle-originals/README.md)

- 原生问询包含场景时刻、质感/光线和交付节奏三题，显示时零预选且可输入自定义答案。按冻结实答 A/A/A 选择「清晨卧室床头」「哑光陶瓷微颗粒」「直接出最终成片」。
- 一张报价，点击一次 Start，HTTP 202。本机代理记录一次 Flare Edit POST，参数 `3:4`、`2k`。只有一张 `content` 参考，上传字节与冻结的 1024×1024 产品原图 SHA-256 一致。报价与生成使用归档中的同一提示词。
- 计划目标为一张 `1536×2048` 图。实际 `wait_generation` 返回 `done`、成功落图并交付 1 张。现有产品显示「已完成」，共享 `self_check` 记录为 `skip`。实际画布原件是 `1664×2224` PNG，未重采样，画布缩放显示约 `1536×2053`。等待原生存档并刷新后，图形仍在，浏览器重新解码并取得相同字节。原件 SHA-256 为 `62e60ea6e2aca3e05e13ddd1fae5353271180c75d46b163c8afbc0933319e34c`。 [已交付历史供应商原件](../pr1085-66ab777e/originals/ws_969f5eedeb30_0.png)
- 历史画面对照中，左右均保留奶油白鹅卵石外形、原木出雾环及暖黄底灯。Lovart 侧的水雾更明显，ComfyArt 侧用掠射晨光突出陶瓷微颗粒。本次回放覆盖单张清晨床头图、项目持久化与原件读取，流程结束后没有再次报价或继续请求。 [历史画面对照](../1085-lifestyle-originals/README.md)

![冻结问询](01-intake.png)

![单张成片报价](02-quote.png)

![当前主干交付画布](03-canvas-and-done.png)

![刷新后重新解码的画布](04-after-reload.png)

[复跑方式](fixture/README.md) [测试摘要](browser.log)
