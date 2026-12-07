# #41 最终后端提交回测

在精确提交 `5c85bbb9d6dd6eb23ae21efac69ed712351bf614` 运行既有 #41 桌面和触屏原生 Chromium 夹具。Git tree 为 `3016f2642f99938105c87a32abcdc87c07ad58eb`，已构建 `dist` tree 为 `b6054dd78485c72025f73d800a164dc00e3fa741`，与 `bca5e579` 相同。前一份浏览器截图和交互说明留在原证据包。 [脱敏回执](EVIDENCE.json) [JUnit](browser.xml) [既有截图与夹具](../project-reference-preparation-bca5e579/REPORT.md)

桌面确认 Composer 上传参考图后画布为空，`@` 可重新附加同一份参考，备注随 `loose:0` 发往规划器。产品在 Start 前按原参考 URL 路由，本机测试供应商的 HTTP 顺序为先定价，再上传、提交和读取结果，各一次。刷新后图片原字节、参考与用途备注仍可读取，单独「放到画布」只增加参考图，不选择图形或附加 Composer。触屏点击「添加到对话」回到可见的 Composer，未发起聊天或媒体 POST。本轮没有外部供应商调用，也没有新增费用。

跨项目 A/B 隔离补验已有前一提交回执。本轮范围为桌面和触屏主夹具。

## 复跑

使用 Linux、`/usr/bin/chromium`、C 编译器、项目现有 Python 浏览器测试环境及可绑定回环地址的执行环境。使用原封存夹具和这里的精确 `pins.json`；每次输出到一个全新目录。

```bash
reference=/path/to/review-assets/qa/project-reference-preparation-bca5e579
archive=/path/to/review-assets/qa
REFERENCE_PANEL_CHECKOUT=/path/to/ComfyArt \
REFERENCE_PANEL_ARCHIVE="$archive/pr1132-f612bcb6" \
REFERENCE_PANEL_BASELINE="$archive/1132-current-main-9db92755/fixture" \
REFERENCE_PANEL_LOOPBACK="$archive/product-packaging-native-befc01b/fixture" \
REFERENCE_PANEL_PIN=/path/to/this/pins.json \
REFERENCE_PANEL_PYTHON=/path/to/test-venv/bin/python \
bash "$reference/fixture/run.sh" /tmp/qa-41-exact-5c85bbb9
```

`REFERENCE_PANEL_PYTHONPATH` 可追加依赖路径，`REFERENCE_PANEL_TMP_ROOT` 可指定浏览器与 pytest 的临时目录。程序仅使用本机回环夹具。浏览器日志与截图可在本地输出目录核对，本回执包保留测试摘要而非重复图档。

同一精确候选另验可信的桌面双文件拖放、取消、刷新、删除及从画布复用。人物与服装两份原件保留同 SHA，用户可以独立管理草稿引用和项目参考。 [拖放生命周期回执、截图与复跑](../project-reference-drop-5c85bbb9/REPORT.md)
