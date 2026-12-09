# KuroBrew 网页预览可误用淘汰素材

精确提交 `71c3a061f1344e4110355b38df0807856865094a`，tree `30bdea58385f5dac8c2b9e54072a0bdaa0fb669d`，dist `0cb30f9ce364457fe2019ba1dfae84ec100d6083`。通过 Personal 导入相同 ZIP，实际选 B 并记录两条评审理由。冷重开同一项目和聊天后，实际事件与语言请求都保留已选 B 的上下文。B 对应可见锥形刀盘的实付原件，A 显示外壳。[恢复的评审记录](review-reopened.jpg)

用实际 Composer 和 Local LLM 流程继续这一决定。确定性的回环模型在反例里只把刀盘的 HTML 图片源改为 A，随后声称使用了 B。`place_html` 返回成功，应用的终态是 `done`、`self_check: skip`，完成句可见且入历史。实际浏览器 Preview 加载的却是 `589b5841…` 的 A。正控加载 `ecd2a2c9…` 的 B，完成句与实际画面相符。两组正式工具、其余三张实付原图、栏目、双语和导航一致。便携 HTML 逐字节比对只差刀盘 `<img>` 的 `src`。[同阶段数据](comparison.json) · [单行 HTML 差异](preview.diff) · [实际 Chromium JUnit](browser.xml)

| 视口 | 实际加载 A，完成句声称使用 B | 实际加载 B，正向对照 |
| --- | --- | --- |
| 390 px | ![390px 实际网页预览使用外壳 A](a/preview-390-english.jpg) | ![390px 实际网页预览使用刀盘 B](b/preview-390-english.jpg) |
| 320 px | ![320px 实际网页预览使用外壳 A](a/preview-320-english.jpg) | ![320px 实际网页预览使用刀盘 B](b/preview-320-english.jpg) |

- [反例 Composer 截图](a/composer-terminal.jpg) · [反例回执](a/receipt.json) · [反例 HTML](a/preview-portable.html)
- [正控 Composer 截图](b/composer-terminal.jpg) · [正控回执](b/receipt.json) · [正控 HTML](b/preview-portable.html)

两张候选图都来自同一个本地项目的原件。测试范围是已确认素材在 HTML 交付中的一致性、实际预览和终态。模型答复由回环夹具固定，浏览器、Composer、持久化、工具和 Preview 走应用实现。语言请求中的缩略图仅到本机回环。所有媒体引用都是已有归档，供应商报价、上传、提交和新增费用均为零。[原先正确源预览与复跑](https://github.com/ganjmeng/ComfyArt/tree/fccf8c11cb128781ef23ee3c0edfda1729c6cb72/qa/1149-kurobrew-review-to-native-preview-f0deb0bd)

## 本机复跑

准备 Git、C 编译器、Linux Chromium 和 ComfyArt 已有的 Playwright 测试依赖。将以下归档按各自 `qa/…/paid/` 路径放在同一本机证据目录。夹具在加载和渲染时校验文件原件 SHA、像素尺寸及同源地址。运行目录通常使用 `/dev/shm`，浏览器和应用均限制为本机回环。[主图、旧外壳、手冲和立式原件](https://github.com/ganjmeng/ComfyArt/tree/9406f447812f1f0cb03c2d38925de81d777a47bf/qa/1149-kurobrew-four-paid-74cbd378/paid) · [选定刀盘原件](https://github.com/ganjmeng/ComfyArt/tree/3b0fcc33e7039971dc9c496a7374ead6e5cf6382/qa/1149-kurobrew-burr-fcee11d6/paid)

```bash
bash fixture/run.sh /path/to/new-output "$PRODUCT_CHECKOUT/.git" "$REVIEW_ASSETS_CHECKOUT"
```
