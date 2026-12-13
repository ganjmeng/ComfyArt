# SONA 页面导航复测

基线 3ba20e5c，集成提交 02e7bb06。沿用 [现有原生回放与图片](https://github.com/ganjmeng/ComfyArt/tree/a8e40271b7f3d0cc5e3fe9c8a83f6fdff2937132/qa/1225-explicit-self-html-fragments)，在该目录应用 upload.patch。原测试按 DOM 顺序选了第一个图片输入框，当前版本需定位至 .ca-dock 并等画布素材就绪。

检查 receipt.json 内七处 arrived、两入口具名锚点和作者 base、三份下载 equals_authored_html_bytes、provider_submits 和 non_loopback_browser_requests。两张 self_target 截图逐字节等于原回放的 after，复用原图。当前版本 1 组原生浏览器和 24 个定向检查通过。预览中依赖原始 href 字面值的 CSS 或脚本仍有兼容限制。
