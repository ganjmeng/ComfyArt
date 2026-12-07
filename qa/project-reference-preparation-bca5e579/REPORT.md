# 项目参考图准备面板 · #41 原生回放

精确提交 `bca5e57918c28fb711b1069fa1884f64fb7d0d5a` 的桌面和 390×844 触屏 Chromium 测试均通过。Git tree 为 `be27816056443368daf7408a6a9d76ea1bc92762`，`dist` tree 为 `b6054dd78485c72025f73d800a164dc00e3fa741`。使用已归档 #41 蜡笔肖像案例和本机供应商响应，本轮新增外部请求和费用均为 0。 [机器回执](EVIDENCE.json) [#41 冻结简报和成片对照](../pr1132-f612bcb6/VISUAL-BASELINE.md)

## 桌面

- 从 Composer 上传原始人像后，项目参考面板自动展开。原图显示为选中状态，Composer 有一个附件，输入画布没有图形。卡片菜单可打开，用途备注可编辑保存。从 Composer 移除后，也可在 `@` 的「参考」分组找到同一个项目原件并重新附加。
- `/send` 使用 `loose:0` 和同一个原件 URL。用途备注「人物身份参考，保留眼镜、发型和神态。」随引用到达规划器。报价和生成使用同一 `content` 引用，供应商收到的 multipart PNG 与归档参考逐字节一致。
- 用户按冻结实答 A/A/A，点击一次 Start。回环收到一次 Flare Edit（3:4、2K），交付一张 `1664×2224` PNG，原件 SHA-256 为 `7a70828ca67ba8ba3dfb0a862041539be8495a47fb85403aef8ce6abc962586c`。自检为 `pass`，预期、生成和落图数各为 1。发送后参考仍保存在项目，刷新后原 URL、用途备注和同字节成片均可取回。刷新后重新附加的参考再次移除，再从卡片菜单调用「放到画布」，画布新增一张同 SHA 的原图，选中对象数和 Composer 附件数均保持为零。

![桌面上传后展开参考，原画布为空](01-desktop-reference-shelf.png)

![参考卡片菜单](01b-reference-card-menu.png)

![通过 @ 重新选用已经保存的项目参考](01c-composer-at-reference.png)

![批准一张历史成片回放](03-quote.png)

![桌面原生画布和保留的参考](04-canvas-output.png)

![刷新后重新附加原项目参考](05-shelf-after-reload.png)

![手动放到画布后 Composer 附件为空](05b-explicit-place-on-canvas.png)

## 报价与一次提交

应用在 Start 之前把 `loose:0` 解析为同一个已保存的原图 URL，并按单张 `content` 参考选择 Flare Edit。价格 HTTP 请求只携带 `ref-1` 计数占位，同时带 `3:4`、`2k`；此时上传和生成请求均为 0。

回环价格服务返回 US$0.1035，应用价格来源为 `quote/live`，确认卡显示 11 积分。浏览器批准 HTTP 202 后，应用为该次生成登记一个严格审批计划键。实际 HTTP 顺序为价格、上传、生成、读取结果，各一次。后续两个价格检查均命中本机价格缓存。这里使用本机确定价格夹具；应用未收到供应商签名报价 ID，费用为 $0。

## 触屏

在 390×844 视口，使用 Composer 的「添加 → 参考」打开面板。在面板上传原始参考并点击卡片上的「添加到对话」后，面板关闭，Composer 恢复可见并显示附件。此流程没有聊天、确认或媒体 POST，画布仍为空。

![触屏项目参考面板](06-mobile-reference-shelf.png)

![选择后返回 Composer](07-mobile-return-to-composer.png)

[复跑说明](fixture/README.md) [问询截图](02-intake.png) [浏览器测试摘要](browser.log)
