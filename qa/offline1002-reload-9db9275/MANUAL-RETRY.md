# #1002 「重试」回放

在主干 `9db927553255a86a232e4efd698da977db7cac9e` 复现首张成片等待期间刷新。在真实 Chromium 的错误卡点击「重试」，后端从 SQLite 读取同一个已暂停的 Agent 运行，`/continue` 返回 HTTP 200。脚本规划模型向重开的页面发送针对原持有卡的只读 `wait_generation`，回执指向已放置的供应商任务 `ws:task2`。台账首张成片由已提交变为已交付，整个回放仍仅两次供应商夹具提交。真实费用为零。 [重试前](manual--in-flight--09-before-manual-retry.png) · [重试后](manual--in-flight--10-after-manual-retry.png) · [扁平请求](manual--flat-manual-retry.json)

本用例验证运营者主动重试、模型查询原持有卡时可补齐回执。回放只检查第一张成片的重新确认。本机测试 1 项通过，用时 32.78 秒。 [完整请求](manual--in-flight--manual-retry-wire.json) · [测试日志](manual--browser.log)
