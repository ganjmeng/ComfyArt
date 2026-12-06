# #1100 两个同项目标签页中的恢复与封面验收

候选 `331059cb5862e6c28a9d94999e15cb4fdf378ad6`，源码树 `f068c661a0a58ec83915406e36eb38b63badb4fb`，打包树 `6ff1e99614677786a2638de4f9c19b5ac4ffb541`。通过实际 Chromium 页面、HTTP、MCP、SQLite 和画布复跑。模型、询价和生成使用本机替身，真实供应商调用或费用均为零。

原页批准三张方向板后暂停，三条任务接单回执均已保存，画布尚无成图。打开同一项目的新标签页，再在原页点 Continue。实际 HTTP 返回 200 并沿用同一 run，原浏览器处理已接单的等待和落图。三张方向板重新下载均为 2048×1152。 [原页暂停](03-paused-before-placement.png) · [新页注册时的空画布](03-peer-empty-canvas.png) · [原页恢复三板](06-resumed-original-placements.png)

较新页在加载项目时继承了待完成任务，并可能显示自己的落图。测试在三张原图恢复后清空较新页的测试画布，再继续。用户选择 B，原浏览器验证来源，实际呈现独立封面报价，用户完成第二次 Start。封面生成及任务等待均由原页回执，较新页保持空白。实际上传只包含方向 B 的 21,792 字节，封面重新下载为 1536×2048。 [新增封面报价](02-before-start-2.png) · [新页进入封面时仍为空](06-peer-empty-before-cover.png) · [原页封面](06-synthetic-cover.png)

恢复三张方向板的前后，报价、上传和供应商生成数完全相同。整条回放共两个实际 Start、四个本机生成请求和一个 B 源图上传。上一候选 `0624768c` 在同一操作安排中，原页提交并收到封面，封面的等待命令随后进入较新页，无法在原 run 收口。 [当前请求、页面路由与终态](evidence.json)

当前候选的两次内部自检均向原页发送 `get_canvas`。原页都返回 HTTP 200，每次返回的列表包含四个已核对的图形 ID。最终状态为 `done`，生成和落图各 4 张。恢复 turn 为 4.84 秒，整条 Chromium 回放为 21.52 秒。上一候选 `b3d848b` 两次核对落到较新页，在两个请求都没有匹配回执后按工具落图记录完成，恢复 turn 为 44.94 秒，整条回放为 61.48 秒。 [当前页面及耗时](SUMMARY.json) · [旧版自检路由与耗时](b3d-audit-before.json)

删除已选 B 的控制用例同版本另跑一次。终态报告生成 3 张、画布现存 2 张、缺 1 张，保留三次已批准的本机生成，无额外报价或提交。 [终态截图](../continue-stale/05-terminal-self-check.png) · [实际请求](../continue-stale/evidence.json)

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./reproduce.sh /path/to/ComfyArt /path/to/new-results
```

Python 依赖来自额外目录时设置 `POSTER_EXTRA_PYTHONPATH`。复跑使用该提交的构建及匹配锁文件的 Node 依赖，限制网络在本机环回。公开请求记录中的短时凭证已清除，浏览器页和命令关联标识使用稳定别名。 [校验清单](SHA256SUMS)
