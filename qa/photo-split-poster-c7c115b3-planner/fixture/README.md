# #46 官方 DeepSeek 首卡复跑

脚本只允许官方 DeepSeek 规划调用，会产生规划费用。它把 Chromium 和 ComfyArt 产品进程限制在回环，并用原生输入发送冻结 `CASE.json` 的简报。它检查第一张待答卡，退出前不提交答案、报价或媒体。共享 C 拦截器拦住产品进程的非回环套接字。应用 HTTP 路由额外拒绝供应商 POST，浏览器拦截外部请求。独立 broker 只可访问官方 DeepSeek 的 `/models` 和 `/chat/completions`，拒绝重定向，并限制一次运行最多四个规划 POST。每次运行的官方回执只保存 HTTP、路由与计费 token。

需要干净的 `ComfyArt` 精确检出、现有构建 `dist/`、`/usr/bin/chromium`、C 编译器、可运行项目 Chromium 测试的 Linux Python 环境，并允许打开回环套接字。`PHOTO_SPLIT_DEEPSEEK_AUTH_FILE` 指向当前用户持有的保护文件，权限 `0600`，含 `DEEPSEEK_API_KEY=…`。broker 仅在自身进程读取这一项，不把它传给产品、浏览器或测试日志。产品进程从空环境启动并使用占位凭据。可用 `PHOTO_SPLIT_TEST_PYTHONPATH` 追加本机测试依赖目录。若部署环境需要 HTTP 代理，可给 broker 设置 `HTTPS_PROXY`。

以下命令针对此次通过的 `c7c115b3`。用 `PIN-66b4b414.json` 和对应干净检出，可复验前一提交的冻结三题口径，实际问询结构由官方模型决定。无需下载媒体。

```bash
fixture=/path/to/review-assets/qa/photo-split-poster-c7c115b3-planner/fixture
shared=/path/to/review-assets/qa/product-packaging-native-befc01b/fixture
PHOTO_SPLIT_DEEPSEEK_AUTH_FILE=/path/to/protected/planner.env \
PHOTO_SPLIT_QA_PYTHON=/path/to/test-venv/bin/python \
PHOTO_SPLIT_LIVE_PLANNING_APPROVED=yes \
bash "$fixture/run.sh" /path/to/ComfyArt "$shared" "$fixture/CASE.json" \
  "$fixture/PIN-c7c115b3.json" /tmp/photo-split-c7c115b3-intake
```

结果目录含首卡截图、程序断言、官方 usage 白名单和浏览器日志。鉴于模型输出会变化，比较实际问题语义和题数，同时保留原始记录。发布包装支持在其他工作区指定保护文件与测试环境。归档的两次运行分别在当时的本机保护文件与测试环境完成。
