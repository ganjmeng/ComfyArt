# #1195 参考图拖放生命周期复跑

需要与 `pins.json` 一致的干净 ComfyArt 检出、Linux Chromium、C 编译器和项目浏览器测试环境。使用 #41 原生浏览器夹具启动应用，只在本机回环运行。Chromium 通过 CDP 分发真实的 `DragEvent`。`DROP_REFERENCE_ARCHIVE` 指向包含人物与服装两张归档 PNG 的 #39 目录，测试逐文件核对 SHA-256。

```bash
qa=/path/to/review-assets/qa
REFERENCE_PANEL_CHECKOUT=/path/to/ComfyArt \
REFERENCE_PANEL_ARCHIVE="$qa/pr1132-f612bcb6" \
REFERENCE_PANEL_BASELINE="$qa/1132-current-main-9db92755/fixture" \
REFERENCE_PANEL_FIXTURE="$qa/project-reference-preparation-bca5e579/fixture" \
REFERENCE_PANEL_LOOPBACK="$qa/product-packaging-native-befc01b/fixture" \
REFERENCE_PANEL_PYTHON=/path/to/test-venv/bin/python \
DROP_REFERENCE_ARCHIVE=/path/to/review-assets/911/lovart-ai/clothing-swap \
bash fixture/run.sh /tmp/comfyart-reference-drop
```

输出目录应全新且位于产品检出之外。`REFERENCE_PANEL_PYTHONPATH` 可指定额外依赖路径。`REFERENCE_PANEL_TMP_ROOT` 可指定可写临时目录。输出包含两张截图、JSON 回执、日志及 JUnit。聊天、审批和生成请求已拦截，无供应商凭据。
