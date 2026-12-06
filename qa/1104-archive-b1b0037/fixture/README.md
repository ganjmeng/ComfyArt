# #28 使用历史原件复跑

夹具复用 #1104 的原生浏览器测试、真实应用服务器和回环供应商。它核对当前草稿的两题零预选问询，以及同一份历史右图经过实际下载和画布交付后的 MIME、像素与 SHA-256。

需要精确检出 `b1b0037cabe89286958577942dff4a9732f48c68` 及其已提交 `dist`，已有项目 pytest 依赖和 Playwright Python，以及可执行的 `/usr/bin/chromium`。以下命令从该检出的根目录运行。将 `artifact` 改为下载证据包的绝对路径。交付 PNG 已与历史原件逐字节校验，可直接作为替身返回图。

```bash
artifact=/absolute/path/to/ai-model-archive-replay
out=/tmp/ai-model-archive-fresh
shim=$(mktemp /tmp/ai-model-loopback.XXXXXX.so)
cc -shared -fPIC "$artifact/fixture/loopback.c" -o "$shim" -ldl
AIMODEL_PINS="$artifact/fixture/pins.json" \
AIMODEL_OUT="$out" \
AIMODEL_LOOPBACK_PRELOAD="$shim" \
AIMODEL_HISTORICAL_PNG="$artifact/delivered.png" \
AIMODEL_HISTORICAL_PROMPT="$artifact/fixture/historical-prompt.txt" \
bash "$artifact/fixture/run.sh" same-input
```

当 pytest 与 Playwright 安装在不同路径时，设置 `AIMODEL_PYTEST` 和 `AIMODEL_TEST_PYTHONPATH`。脚本采用独立 HOME，清空继承环境变量，在终止时移除临时测试链接。问询、报价、Start 与落图均走真正的本地应用路由，规划器和供应商由回环替身提供。
