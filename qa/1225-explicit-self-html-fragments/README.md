# #1225 · 显式同窗 HTML 锚点

在同一 SONA 模板和同一供应商已付首屏 PNG 上，把规格 CTA 写成标准 `href="#spec-heading" target="_SeLf"`。两个原生入口都通过实际 Chromium 点击。首屏原件 SHA-256 为 `b3720f6077a18c3ab0c3a99b990e95837ced7dd59fa9a7cb8ccf90a32a549c6e`。 [首屏原件](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1109-sona-native-b53bd57/paid/supplier-hero.png)

| 入口 | 正式 Draft `9a160bdc` | 本地候选 `188c44db` |
| --- | --- | --- |
| Preview | iframe 导航到 `/comfyart/#spec-heading`，滚动 0 px，规格标题和首屏消失 | 保持 `about:srcdoc#spec-heading`，滚动 717 px，焦点到规格标题 |
| Interact | iframe 同样离开原文档，滚动 0 px | 保持 `about:srcdoc#spec-heading`，滚动 488 px，焦点到规格标题 |

| Preview 红例 | Preview 修复后 |
| --- | --- |
| ![显式同窗链接离开 iframe 内容](before/preview_self_target.png) | ![显式同窗链接定位规格标题](after/preview_self_target.png) |

| Interact 红例 | Interact 修复后 |
| --- | --- |
| ![画布内显式同窗链接离开 iframe 内容](before/inline_self_target.png) | ![画布内显式同窗链接定位规格标题](after/inline_self_target.png) |

共享 `HtmlEmbedFrame` 现在按大小写无关的浏览器关键字解释 `_self`，并沿用当前片段导航投影。原生回放同时覆盖普通链接、显式 `about:srcdoc`、命名目标、`_blank`、作者 `base`、下载字节和 `allow-scripts` 沙箱。两次下载各自逐字节等于该运行传入的作者 HTML。运行器每次分配独立的本机图片 URL，回执中的两套 HTML 哈希随地址变化。任意作者 CSS 或脚本依赖原始 `href` 字面值的已知限制仍待单独评审。 [源补丁](source.patch) · [红例回执](before/receipt.json) · [绿例回执](after/receipt.json)

- Draft `9a160bdc41a5462abba56b9007407e12e6888de6`，tree `917352af4d794eedffb490e1e799ab881182ade2`，dist `1b0ac5bb61edb68ec78cb68972990dc85e0c2f79`。
- 本地候选 `188c44db6a041af94aeb7a212316e967625c8467`，tree `c8c0914e23de8fc741f73e0a9a3c55ca0fc787a1`，dist `0d248bab881fdada9781853e3ab23c1dab390860`。
- 同一解析器检查旧头失败、候选通过。候选通过原生回放、35 项共享画布与 MCP 回归、TypeScript 和 Vite 构建。Chromium 156.0.8078.79。两个运行均为零供应商报价、任务和非回环浏览器请求。 [红例 JUnit](before/browser.xml) · [绿例 JUnit](after/browser.xml) · [定向 JUnit](unit.xml) · [构建摘要](build-summary.txt) · [dist 统计](dist-stat.txt)

## 重放

准备精确提交的干净工作树、其 dist、Node 24、Python 项目测试依赖、Chromium、C 编译器和上方首屏 PNG。`SONA_QA_TMP` 应指向可执行且路径短的临时目录。运行器清空环境并限制网络至本机回环。

```bash
node check-fragment-targets.cjs /path/to/ComfyArt
SONA_QA_HEAD=188c44db6a041af94aeb7a212316e967625c8467 \
SONA_QA_TMP=/dev/shm \
bash fixture/run.sh /path/to/ComfyArt /path/to/supplier-hero.png /tmp/new-sona-self-run
```
