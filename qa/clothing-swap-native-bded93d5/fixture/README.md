# #39 换装历史实付原件回放夹具

`CASE.json` 固定冻结陈述、原问询文本和选项、选择 A，以及两张输入和历史成品的 SHA-256。脚本按现行契约把人物作为图 1、衣服作为图 2，通过真实 Skills wall、原生问询、报价和 Start 走到换装成品落图。规划模型按冻结交互由本机脚本提供，供应商响应使用历史实付原件。历史 prompt 从归档精确加载并校验。

在 `pins.json` 指定的干净 ComfyArt 检出执行。需要 Linux、`/usr/bin/chromium`、C 编译器、可运行该检出既有 Local/Chromium 测试的 Python 环境与依赖。以 `ComfyArt` 为检出目录名，保留 `tests/` 和已构建 `dist/`。脚本在 `tests/` 里创建临时测试链接，退出时清掉。`LD_PRELOAD` 复用共享回环夹具，进程从空环境和干净 HOME 启动。运行时需要系统允许绑定回环地址。

把证据目录放入 `review-assets/qa/` 后，脚本直接引用相邻 `product-packaging-native-befc01b/fixture/` 与该分支中既有归档 `911/lovart-ai/clothing-swap/`、`911/ours/clothing-swap/main-88cbd358/`。分开保存时用下面的变量指定路径。输出目录必须全新且位于产品检出之外。

```bash
CLOTHING_CHECKOUT=/path/to/ComfyArt \
CLOTHING_QA_PYTHON=/path/to/venv/bin/python \
CLOTHING_LOOPBACK_FIXTURE_DIR=/path/to/shared/fixture \
CLOTHING_REFERENCES=/path/to/review-assets/911/lovart-ai/clothing-swap \
CLOTHING_HISTORICAL=/path/to/review-assets/911/ours/clothing-swap/main-88cbd358 \
bash /path/to/review-assets/qa/clothing-swap-native-bded93d5/fixture/run.sh /tmp/clothing-swap-replay
```

`CLOTHING_TEST_PYTHONPATH` 可追加测试依赖路径。输出包括浏览器证据、JUnit、截图和下载的交付原件。发布摘要对本机路径和运行 ID 脱敏，原始回执宜保存在本地供复查。
