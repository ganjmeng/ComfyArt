# #1195 普通项目原生剪贴板回测

测试使用精确 Draft `5c85bbb9` 和已编译的前端树 `b6054dd7`。从全新的 Chromium 浏览器上下文选择「新建」，通过普通 Agent 项目进入。使用项目既有的原始人像和本地回环数据。供应商报价、上传、生成均为零。 [确切运行回执](evidence.json) · [JUnit](browser.xml)

| 原生 Ctrl+V 后 | 刷新普通项目 | 用 `@` 重新引用 |
| --- | --- | --- |
| ![粘贴后图片与用途保存到参考栏，草稿已有附件，右侧画布为空](01-native-paste.png) | ![刷新后原图及用途仍在参考栏，未发送的普通草稿无临时附件](02-reloaded-project-reference.png) | ![使用 @ 重新引用后，草稿附了同一项目图片](03-reused-with-at.png) |

- 先粘贴普通文本，真实事件进入 Composer 并沿用浏览器文本粘贴，上传数为零。
- 以 Chromium Clipboard API 写入原始 PNG，真实 Ctrl+V 的 `paste.isTrusted` 为 true。浏览器将 PNG 从 1,061,953 字节重新编码为 1,191,616 字节。两图尺寸均为 864×1152，解码 RGBA 的 SHA-256 一致。应用恰好一次调用 `/api/upload/image`，保存字节的 SHA-256 与粘贴事件实际文件一致。
- 用途字段失焦后等待项目写入。刷新时同一原图 URL、SHA-256 和用途仍在。普通项目的临时草稿附件数由一变为零。用 `@` 选中项目参考后，附件数回到一，项目参考卡仍为一张。整个流程画布为空，聊天发送、报价、供应商上传和生成均为零。

图中 $10 为回环测试项目显示的额度。本回测覆盖 Chromium 剪贴板权限和真实键盘事件，平台范围限于独立 Linux Chromium 浏览器环境。 [已签收历史人像成品与 Lovart 对照](../1196-reference-acceptance-review/REPORT.md)

## 复跑

预备干净的精确产品检出、Linux Chromium、C 编译器和项目 Python 测试依赖。复用既有回环夹具和公开的人像原件。浏览器拒绝外网连接及聊天、批准、生成请求。无需供应商凭据。

```bash
qa=/path/to/review-assets/qa
REFERENCE_PANEL_CHECKOUT=/path/to/ComfyArt \
REFERENCE_PANEL_ARCHIVE="$qa/pr1132-f612bcb6" \
REFERENCE_PANEL_BASELINE="$qa/1132-current-main-9db92755/fixture" \
REFERENCE_PANEL_FIXTURE="$qa/project-reference-preparation-bca5e579/fixture" \
REFERENCE_PANEL_ISOLATION="$qa/project-reference-isolation-bca5e579/fixture" \
REFERENCE_PANEL_LOOPBACK="$qa/product-packaging-native-befc01b/fixture" \
REFERENCE_PANEL_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /tmp/comfyart-native-reference-paste
```

Playwright 单独安装时，可用 `REFERENCE_PANEL_PYTHONPATH` 指定测试依赖目录。输出为一份回执、三张截图和浏览器测试记录。 [夹具](fixture/native_clipboard.py) · [候选与前端树](fixture/pins.json) · [归档 SHA-256](SHA256SUMS)
