# #18 KAIRO Studio 原生画布回放

`CASE.json` 保存归档中的初始简报、产品身份分析、问询原文、A/A/A 答案、报价和生成提示词。脚本用既有回环夹具模拟规划模型，始终返回冻结交互；媒体夹具直接从已有档案读取同一个历史实付 PNG。浏览器实际上传参考文件、选择答案、点击报价 Start、等待落图、按应用项目存档刷新，并在刷新后重新下载并核对原始 PNG。它还等待浏览器解码恢复的画布图片，再截图。

需要 `pins.json` 指定的干净 `ComfyArt` 检出、构建好的 `dist/`、`/usr/bin/chromium`、C 编译器和可以运行项目既有 Local/Chromium 测试的 Python 环境。允许绑定回环地址。脚本用独立 HOME 和空环境运行，共享 `LD_PRELOAD` 夹具拦截非回环网络。生产检出不需要新增文件。

将证据目录放入 `review-assets/qa/` 后，脚本直接引用既有的相邻 `product-packaging-native-befc01b/fixture`、`pr1085-66ab777e/originals` 和 `review-assets/911/lifestyle-scene`。若分开存放，可用 `KAIRO_LOOPBACK_FIXTURE_DIR`、`KAIRO_REFERENCE`、`KAIRO_ORIGINAL` 指定。`KAIRO_TEST_PYTHONPATH` 可附加依赖路径。

```bash
KAIRO_CHECKOUT=/path/to/ComfyArt \
KAIRO_QA_PYTHON=/path/to/test-venv/bin/python \
bash /path/to/review-assets/qa/lifestyle-scene-native-9db92755/fixture/run.sh /tmp/kairo-native-replay
```

在全新输出目录保存截图和回执。发生失败时，保留诊断截图及浏览器日志。归档原件在内存中进行比较，输出目录无需再存一份媒体原件。
