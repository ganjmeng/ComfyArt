# #1109 SONA · 原生 HTML 页内锚点兼容性

按相同已付首屏原件、HTML、CSP 和 Chromium 测试了独立页面、ComfyArt Preview、画布内 Interact。独立页面是回环 QA 路由。两个原生 iframe 的 `sandbox` 都是 `allow-scripts`。测试只替换 CTA 的 `href`，点击前后记录实际文档地址、base、目标元素、滚动及焦点。

| 环境 | CTA href | 点击实测 |
|---|---|---|
| 独立页 | `#spec-heading` | 原页面仍加载，滚动 717 px，焦点到规格标题 |
| 原生 Preview | `#spec-heading` | iframe 加载外层 `/comfyart/#spec-heading`，Hero 和标题消失，滚动 0 |
| 画布内 Interact | `#spec-heading` | iframe 加载外层 `/comfyart/#spec-heading`，Hero 和标题消失，滚动 0 |
| 原生 Preview | `about:srcdoc#spec-heading` | 保留原页面，滚动 717 px，焦点到规格标题 |
| 画布内 Interact | `about:srcdoc#spec-heading` | 保留原页面，滚动 488 px，焦点到规格标题 |

普通锚点在两个原生容器中的点击后的确带着 `#spec-heading`。真正失败的是导航离开当前文档，所以单独检查 URL 片段会误判。已有的原生回测保留明确的 srcdoc 链接。独立 HTML 保留标准片段链接。在当前实现中，二者是同份原件和结构的两个预览产物。

[机器回执](run-02/receipt.json) · [失败的 Preview 画面](run-02/preview_standard.png) · [成功的 Preview](run-02/preview_explicit_srcdoc.png) · [成功的画布内 Interact](run-02/inline_explicit_srcdoc.png) · [成功的独立页](run-02/standalone_standard.png)

## 可合入的下一步边界

保持原版 HTML 和下载字节，保持既有沙箱与 CSP。若要提供共享能力，可从作者显式选择的静态本页锚点模式开始。两个 iframe 共用一个只供渲染的 HTML 投影。用惰性 HTML 解析器定位可安全改写的普通同窗片段链接，只替换这些 `href` 属性的源位置。遇到自定义 `base`、链接目标、下载链接或依赖原始片段属性的脚本与样式时保留作者行为。该模式应单独覆盖实体、查询片段、注释、脚本内 HTML 字符串、相对图像和样式、CSP 违规及独立导出。

默认适配所有用户 HTML 尚缺兼容性条件。添加 `base` 会改变相对资源解析，注入事件脚本会受到作者 CSP 约束，全面改写 `href` 也会影响已有选择器如 `a[href^="#"]`。因此没有修改产品源码、HTML 下载行为或 sandbox。

## 复验

使用干净的共享工具构建 `cab4557fec223042f625e2ec28fa5f4b2fe2d815`。测试使用本地 Chromium 和临时 HOME，浏览器访问仅回环。供应商报价、任务及非回环浏览器请求均为 0。

```bash
SONA_QA_PYTHON=/workspace/.comfyart-test/bin/python \
SONA_QA_PYTHONPATH=/opt/codex/runtimes/codex-primary-runtime/dependencies/python/lib/python3.12/site-packages \
bash fixture/run.sh /path/to/ComfyArt /path/to/supplier-hero.png /tmp/new-sona-anchor-run
```

首屏文件 SHA-256 为 `b3720f6077a18c3ab0c3a99b990e95837ced7dd59fa9a7cb8ccf90a32a549c6e`。[实际原件](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1109-sona-native-b53bd57/paid/supplier-hero.png) · [同案追踪 #1103](https://github.com/ganjmeng/ComfyArt/issues/1103) · [打开的功能 PR #1109](https://github.com/ganjmeng/ComfyArt/pull/1109)
