# #38 AURA·K 本机回放夹具

`CASE.json` 保存冻结简报、已选答案、问询结构、定帧提示词和历史 PNG 的校验值。历史供应商提示词在存档中不完整，本夹具按冻结简报与选择重建提示词。脚本对两份问询提交、一次 Start、原图交付和第三份问询等待确认逐项断言。

从 `pins.json` 指定的干净 ComfyArt 检出执行。需要 Linux、`/usr/bin/chromium`、C 编译器，以及可运行该检出既有 Local/Chromium 测试的 Python 环境与依赖，包括 pytest、Playwright、aiohttp 和 Pillow。以 `ComfyArt` 为目录名检出，保留 `tests/` 和构建好的 `dist/`。测试通过临时链接进入检出的 pytest 作用域，退出时自动清掉链接。共享 `loopback.c` 的 `LD_PRELOAD` 保证仅允许回环连接。脚本创建新 HOME，使用空环境启动，按校验值载入归档图片。

在 `review-assets/qa/` 下安装证据目录后，脚本默认使用相邻的 `product-packaging-native-befc01b/fixture/` 和 `pr1128-1836cfff/ws_30d981dfb0e4_0.png`。分开保存时可以用 `LOGO_LOOPBACK_FIXTURE_DIR` 和 `LOGO_ARCHIVED_PNG` 指定。`LOGO_QA_PYTHON` 可指定 Python，`LOGO_TEST_PYTHONPATH` 可附加测试依赖路径。输出目录必须全新且位于产品检出外。

```bash
LOGO_CHECKOUT=/path/to/ComfyArt \
LOGO_QA_PYTHON=/path/to/test-venv/bin/python \
bash /path/to/review-assets/qa/logo-keyframe-native-9db92755/fixture/run.sh /tmp/logo-keyframe-replay
```

输出包括 pytest 摘要和 XML、浏览器证据、两张录入卡、静帧报价、未答锁帧卡、画布和交付原件。`../EVIDENCE.json` 是经过脱敏的发布摘要。
