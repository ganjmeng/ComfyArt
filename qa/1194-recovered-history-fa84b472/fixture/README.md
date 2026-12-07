# #1194 Chromium 恢复历史对话验收

复用 #46 可追溯的 A／自填／B 及两次费用确认。第二个供应商任务的历史查询从 HTTP 400 开始，项目自动保存未决卡片，刷新后模拟查询同一任务返回 HTTP 200。两份媒体直接引用已有档案，无新媒体文件或服务费用。测试要求旧助手消息已完成，原文留存，恢复后追加恰好一份该任务的结构化回执。历史界面显示本地化恢复提示、`2/2` 计划和两个与原件同 SHA 的图片缩略图。并行重发两次同一已保存项目快照，再次刷新并打开同一对话，此任务仍只有一份恢复回执。回执保留未知费用。

安装项目测试依赖、Linux Chromium 和 C 编译器，使用可绑定回环地址的执行环境。运行时使用干净的产品候选和它的 HEAD、tree、dist pin，已有 #46 夹具目录在 `RECOVERY46_BASELINE` 指定。唯一成功截图等应用准备就绪后采集。测试故意返回的 400 仅发生在这个本机浏览器场景。

```bash
qa=/path/to/review-assets/qa
RECOVERY46_BASELINE="$qa/1192-photo-split-native-66b4b414" \
REPLAY_PYTHON=/path/to/test-venv/bin/python \
bash fixture/run.sh /path/to/ComfyArt /path/to/PIN.json \
  /path/to/review-assets/911/lovart-ai/photo-split-poster \
  "$qa/product-packaging-native-befc01b/fixture" /tmp/comfyart-1194-history-replay
```

`REPLAY_PYTHONPATH` 可以追加环境依赖。生成回执、JUnit、日志和一张成功历史截图。应用、模型和供应商都使用回环，不加载实时凭据。恢复前后分别核对供应商提交、价格查询、上传和规划请求计数。
