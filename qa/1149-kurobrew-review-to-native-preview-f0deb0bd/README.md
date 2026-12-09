# KuroBrew · 重开素材决定后交接网页预览

使用 Personal 导入的外部 ZIP、两张实际实付磨豆机照片和三张已归档的实付配图。测试操作员在共享问答里拒绝仅露外壳的 A，选择可见磨齿的 B，提交两条评审理由。全新 Chromium context 打开同一项目及聊天，收到明确继续请求后才运行共享 `place_html`。脚本 Planner 读取真实 MCP `get_canvas` 和原生历史上下文，夹具通过本机资产 URL 验证被选图和其余三个角色的 PNG 原件。改用 A 原件的负控发生在夹具内。

页面复用冻结石墨排版和公开的本机 HTML 模板。验证范围是共享工作流、实际应用的沙盒 Preview 与图源持久性。该证据不测真实模型自主判断、运行时资产授权或网站上线。Lovart 在冻结案例中提供五张历史原件并停在 `Code ready`，没有同阶段运行网页对照。整个复跑通过 loopback，新增供应商费用 $0。 [Lovart 冻结记录](https://github.com/ganjmeng/ComfyArt/blob/c8aefa7e625d1d9c3aa3f282eaf23828660f1c27/911/lovart-ai/premium-website/notes.txt)

## 复跑

使用 Linux Chromium、现成测试 Python 与 Playwright、Git、C 编译器，并准备 `review-assets` 归档内的两个原生取证目录。文件与 SHA 见 `fixture/page/assets.json` 及 `fixture/test_kurobrew_review.py`。脚本从本机对象库提取源码和 dist，按三锁校验，临时文件放 `/dev/shm`。

```bash
bash fixture/run.sh /path/to/new-output "$PRODUCT_CHECKOUT/.git" "$REVIEW_ASSETS_CHECKOUT"
```

锁定提交 `f0deb0bde9b431d0f7d5b7d6b9c0cb4344470679`，树 `d5e3ace85cdf2da84a95cdda01882d93d053fec1`，dist `654de56285c3c2e002c545ac6ef3687eec26a50c`。全部五张原件来自 [四图历史归档](https://github.com/ganjmeng/ComfyArt/tree/9406f447812f1f0cb03c2d38925de81d777a47bf/qa/1149-kurobrew-four-paid-74cbd378/paid) 和 [后续刀盘历史归档](https://github.com/ganjmeng/ComfyArt/tree/3b0fcc33e7039971dc9c496a7374ead6e5cf6382/qa/1149-kurobrew-burr-fcee11d6/paid)。

## 实机预览与签名

- [Chrome 回执](browser.xml)和[结构化证据](receipt.json)记录四张预览图的角色、SHA 和实测像素。以相同历史里的明确继续指令触发共享 MCP `place_html`，其 HTML 原字节散列与实际 Preview iframe 的 `srcdoc` 一致。
- [便携 HTML](preview-portable.html)只把上述四个临时 loopback 图片地址替换为 `./assets/` 下的原件文件名。夹具另用模板构建器生成同内容，逐字节比对成功。配图清单见 [assets.json](fixture/page/assets.json)，完整 PNG 已在上游归档。
- 在本次 1280×800 编辑器几何，初次鼠标点击的工具条与底部 Dock 重合。通过聚焦实际应用的 Preview 按钮并按 Enter 打开沙盒。两张截图只取原生 iframe 区域。320px 以下和公开部署未纳入该用例。
- 本包延伸同一项目的[独立评审关口原件取证](https://github.com/ganjmeng/ComfyArt/tree/39f5ef32d72d93c55504991394fdb647c4ef9dd3/qa/1149-kurobrew-burr-review-checkpoint-f0deb0bd)。继续后的 B 选择属于同一 QA 记录。

| 320 px 原生 Preview | 390 px 原生 Preview |
|---|---|
| ![320 像素实际沙盒预览中的手冲图及所选刀盘原件](preview-320-english.jpg) | ![390 像素实际沙盒预览中的手冲图及所选刀盘原件](preview-390-english.jpg) |
