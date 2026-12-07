# #1184 原生 Run → Stop 回放

运行时使用干净的 HEAD、tree 和 dist，具体值见 `PIN.json`。需要 Linux、`/usr/bin/chromium`、C 编译器、项目原生浏览器测试依赖，以及可绑定本机回环地址的环境。夹具复用本地模型与供应商测试装置的 HTTP 应用，程序以空环境启动，现有回环拦截器限制网络。

```bash
qa=/path/to/review-assets/qa
STOP_REPLAY_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /path/to/ComfyArt \
  "$qa/product-packaging-native-befc01b/fixture" /tmp/comfyart-1184-native
```

`STOP_REPLAY_PYTHONPATH` 可添加环境依赖路径。`STOP_REPLAY_TMP_ROOT` 可指定临时目录。全程不读取实时供应商凭据。夹具模拟规划器仅用于提供确定性的生成命令；实际问询、批准、Stop、付费守卫与潜在浏览器命令处理都走产品路径。审批函数只在返回真实批准后暂停，观察器仅记录付费转发，若到达转发则继续执行原函数。测试预期付费转发不可达。
