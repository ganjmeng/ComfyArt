# #39 AI 服装换装真实对照

同一人物图、同一宝蓝 T 恤图、同一冻结简报和整套上装替换答案 A。ComfyArt 在 `d3400216` 通过原生报价和一次 Start，按人物、服装顺序发送两个已校验的 PNG。WaveSpeed 只接受一项任务，官方价格、钱包扣款与 Usage 均为 US$0.117。画布下载与供应商原件逐字节一致。 [回执](receipt.json) · [原始 PNG](supplier-original.png)

![原人物、服装、Lovart 与 ComfyArt 真实结果](paired-comparison.jpg)

当前结果去掉了白色长袖和黑色背心，保留了人物侧向视线、双手插兜站姿、裤装鞋子、肩包、心形项链与柱廊光影。没有额外叠字。与 Lovart 相比，ComfyArt 衣摆更平直、掖入更整齐，印花略小和偏软，眼睛及剪影细节有所简化。皮带扣与裤袋褶皱有轻微变化。此处为单案例独立视觉检查。 [衣服细节](paired-clothing-detail.jpg)

Lovart 原件为 1536×2048。ComfyArt 原件为 1664×2224，实测相对 3:4 偏差 0.24%，符合此次画幅容差。原件保留供应商像素。公开 PR [#1119](https://github.com/ganjmeng/ComfyArt/pull/1119) 保持 Draft，正式产品、设计签收仍待。

![真实原生报价卡](02-live-quote.png)

![真实生成后的原生画布](03-live-canvas.png)

![已付费原件零成本重放](04-original-byte-replay.png)

## 回归证据

- 真实运行 `d3400216ed260967886c07f07c737093297e39a5` 在 #1119 精确 `bac1ee28` 上仅移植共用租约修复 #1207。前端构建保持 `6f2e4a1d2b6e27b4fa31f18a016f00dc2cbc5319`。独立长等待验证让供应商回环任务持续处理中 106.041 秒，60 秒租约成功续租六次，原件最终落板。 [移植补丁](fixture/agent-lease.patch)
- 原生回放使用同两张冻结 PNG、同规划步骤及当次真实供应商原件。一次本地报价、一次 Start、两张本地回环上传、一项本地任务，下载 SHA-256 保持 `6288ae5793193d4dd5172bfb04c50d50c78f69a26ea8905ae946b6d57a022192`，新增费用 US$0。精简归档凭证也已用本目录夹具单独回放并通过。 [真实浏览器 JUnit](live-browser.xml) · [回放 JUnit](replay-browser.xml) · [精简归档夹具 JUnit](published-fixture-browser.xml)

复跑使用同一精确候选和既有共享回环夹具。执行 `fixture/run.sh` 时，将 `CLOTHING_START_MODE` 设为 `simulate`，指定精确检出、冻结素材、归档提示词、共享包装回环夹具和既有报价及单图传输助手。将 `CLOTHING_CANCEL_RECEIPT` 和 `CLOTHING_PAID_RECEIPT` 分别指向本目录的回环报价凭证与已付费凭证，分别以 `CLOTHING_CANCEL_SHA256` 和 `CLOTHING_PAID_RECEIPT_SHA256` 固定文件哈希。夹具仅允许本机回环。 [回环报价凭证](fixture/loopback-cancel.json) · [候选锁](fixture/pins.json) · [启动脚本](fixture/run.sh)
