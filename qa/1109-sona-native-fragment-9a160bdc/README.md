# #1109 SONA 原生 HTML 页内跳转回归

以相同的已付 SONA 首屏原件和作者标准链接 `href="#spec-heading"` 在 Chromium 内点击「查看规格」。两版导出下载均逐字节等于各自的作者 HTML。首屏原件 SHA-256 为 `b3720f6077a18c3ab0c3a99b990e95837ced7dd59fa9a7cb8ccf90a32a549c6e`。 [供应商原件](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1109-sona-native-b53bd57/paid/supplier-hero.png)

| 路径 | 主干 9db92755 | 候选 9a160bdc |
| --- | --- | --- |
| Preview | 跳至外层应用地址，规格目标与首屏消失，滚动 0 px | 留在 iframe，滚动 717 px，焦点到规格标题 |
| 画布内 Interact | 跳至外层应用地址，规格目标与首屏消失，滚动 0 px | 留在 iframe，滚动 488 px，焦点到规格标题 |
| 独立页面 | 打开规格区 | 打开规格区 |

![主干 Preview 点击后](before/preview_standard.png)

![候选 Preview 点击后](after/preview_standard.png)

![候选画布内 Interact 点击后](after/inline_standard.png)

命名锚点 `<a name="legacy">` 在候选上通过 Preview 和 Interact 各一次，使用了写成实体 `&num;` 的普通片段链接。作者自带的 `<base>` 在两路均按原 HTML 字节传入，示例链接继续使用 `/sona-authored/#legacy`。带查询的相对链接、相对图像源、明确的 `about:srcdoc` 链接、指定 target 的链接、下载链接和已有内联点击处理器的 href 均按作者原值评估。两路 iframe 的沙箱属性为 `allow-scripts`。SONA 的 CSP 保留原始内容。

仅渲染 HTML 内可适配的片段属性会改成 `about:srcdoc#...`。在 iframe 内，针对这些属性的字面 CSS 选择器或脚本读取会观察到新 href，例如 `a[href^="#"]`。原 HTML 的链接值可从独立下载获得。测试夹具通过实际画布缩放后的坐标投递鼠标点击。

- 主干 `9db927553255a86a232e4efd698da977db7cac9e`，tree `6c5662f159610ab2b9987ed839bb383d95eea6c5`，dist `74d0b8fd4e5b19d719248280999ebab5097191b7`。浏览器用例取得完整回执，在标准页内跳转断言处按预期失败。
- 候选 `9a160bdc41a5462abba56b9007407e12e6888de6`，tree `917352af4d794eedffb490e1e799ab881182ade2`，dist `1b0ac5bb61edb68ec78cb68972990dc85e0c2f79`。生产构建、浏览器用例和 35 项 MCP 及局部画布回归通过。
- 供应商报价、任务和非回环浏览器请求均为 0。运行环境为 Chromium 156.0.8078.79。

在相应干净工作树和已安装的测试依赖中回放。命令使用已归档的首屏 PNG 和新输出目录。

```bash
SONA_QA_HEAD=9a160bdc41a5462abba56b9007407e12e6888de6 \
bash fixture/run.sh /path/to/ComfyArt /path/to/supplier-hero.png /tmp/new-sona-fragment-run
```
