# #1122 星穹剑姬横版 Banner

冻结范围为 #1121 既有首轮星辉圣殿·白金紫，选择 A / ABC / A。横版单独交付一张 2048 × 1152 PNG。标题只用「星穹剑姬」，副标只用「全新限定 即将上线」。用同一透明立绘作为身份参考，两侧各使用本侧对应锚点。Lovart 复用锚点的动作来自当时操作记录，服务端参考请求未单独保存。

## 已核对原件

![Lovart 实付横幅缩览](lovart-banner-review.png)

| 对象 | 像素及来源 | 备查 |
| --- | --- | --- |
| Lovart 横幅 | 2048 × 1152 RGB，原始记录扣 17 积分 | SHA-256 `9344f24691552e652cbf7feba5ab50d809df6df1f680587d59dc7455ca05e167` |
| Lovart 对应角色锚点 | 1344 × 2016 RGBA，原始记录扣 15 积分 | SHA-256 `365e8ab3fc1f8f5d4056d9c642516f1848930ec766254d2d839c33ccdbdee7d4` |
| ComfyArt 对应角色锚点 | 1366 × 2048 RGBA，已验收抠图，单次实际扣费 US$0.004 | 任务 `ce2edf65f5e849ffb5b6998fe0ea2030`，SHA-256 `ca4c9b549346d008b7841673eb3c1f6a2088f5ae680b82877b34e1b2d73a7066` |
| ComfyArt 锚点抠图输入 | 1366 × 2048 RGB，Stage 1 单次实际扣费 US$0.03 | 任务 `3e5b15d33c864251b3276ed45a89125f`，SHA-256 `6e49fac993f4b7226db5005d63451461bd85ba891aa56a6dca4920368a32592b` |
| ComfyArt HiDream 开屏 | 实付 US$0.04，同 RGBA，原件 1088 × 1920，纵屏原件尺寸仍 HOLD | 任务 `60c75e7839434c84ba95cf10d872eb72`，SHA-256 `3dc02f56a6c80794ae3fc4732f70fc873b5860692313c0e61b72c0256aac89b2` |
| ComfyArt 开屏原生修复 | 1080 × 1920，两侧各裁 4 px，标题副标可编辑，重新打开后 1× 导出逐字节一致 | SHA-256 `1529a2c140feb533e2d7bd761b1000d793bddd14674a9f86d52d53a817a5b5d9` |

Lovart 横幅的可见节奏是右侧头肩主光、近景持剑动作、向左下扫过的紫色锋芒、中层倒映石阶及远端星穹弧拱。左侧两行金字共享一块暗底，剑光从字区下方过。缩小到 400 px 宽仍应先看清人物、标题和副标。先前 ComfyArt 纵屏 HiDream 真图已经示范省去生成文字与增加场景透视，纵屏人物的视觉权重仍弱于 Lovart。横幅应直接处理右侧人物尺度、左侧相对安静的文案区和前中远景层次。

生成阶段只使用对应已验收透明锚点，固定原文、求值用模型选择和细化画面指令均在用例中记录。左侧中上为排字留白，剑光走左下，脸、持剑手、三尖护手和剑尖要可辨。完成生成后先审 100% 原件与 400 px 缩览。检查源身份、动作、透视、文案容纳度、伪字、画边与实际 PNG 像素。试排题字使用两个独立原生文本，标题用 Noto Serif CJK SC，副标用 Noto Sans CJK SC，记录改字后恢复、重开和原尺寸导出。局部效果和供应商尺寸分别登记。

[冻结用例](fixture/cases.json) · [Lovart 对照简报](https://github.com/ganjmeng/ComfyArt/issues/1121) · [Draft #1122](https://github.com/ganjmeng/ComfyArt/pull/1122)

## 报价与后续门槛

精确 Draft 提交 `eadf276ec8fd614a92bf9a0c8888d29e7ee3838d` 及本地共享续租候选 `899a9db0791404d9f7ef11784eb838d00af0e526` 分别取得官方单行报价。前端产物均为 `f7b7ee9c088e78766b44d826d95896d4f3ec4d97`。一张 HiDream 16:9 2048 × 1152 PNG 的官方报价为 US$0.04，画布显示 4 积分。两次各从冷目录查一次并点击原生取消，响应 202，结束状态 `user_stop:quote_declined`。真实 RGBA 参考逐字节保留。供应商范围仅为官方目录和带一个计价占位的报价，无媒体上传、生成或余额查询。

测试以本地受控模型回复驱动真实技能入口、Composer 和共享 Agent。独立零密钥回放在本地 API 前截停 Start，核实 2048 × 1152 锁定、PNG、唯一参考和实际工具提示词。候选与精确 Draft 的产品差异仅为共享 #1207 续租修复，另附复用的单测。后续实付需要独占账务窗口和单独放行，独立核验实际 PNG、原生落板和账单。先前 HiDream 的实际尺寸失配保留作反例。

候选长回放在本地模拟供应商端实际阻塞 105.001 秒，成功续租六次，单一原生 Start 返回 202，模拟交付一张 2048 × 1152 PNG 并逐字节落板。发布时只使用这段回放验证协议、等待与状态。原生试点账务确认缺失、来源不符和确认后价格变化在测试中均已在上传之前停住。

![原生官方横幅单行报价](lease-preflight/quote-official-01/0-cancel/01-one-exact-quote.png)

![原生取消后透明角色参考仍在画布](lease-preflight/quote-official-01/0-cancel/02-cancel-preserves-real-source.png)

[官方 Cancel 回执](lease-preflight/quote-official-01/0-cancel/receipt.json) · [零密钥本地请求](quote-wire-01/0-cancel/offline-wire.json) · [105 秒本地回放](one-shot/dry-01/0-start/receipt.json) · [回放入口](lease-preflight/run.sh) · [一发护栏](one-shot/fixture/release-contract.json)
