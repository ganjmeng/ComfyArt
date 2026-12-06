# #1100 两个同项目标签页中的恢复与封面验收

候选 `b3d848b0fc1c0135c50cb6928886a4a05e7b8baf`，源码树 `b23318c91d6745eaf1b7140f46c5c82a7a9f12e7`，打包树 `6ff1e99614677786a2638de4f9c19b5ac4ffb541`。通过实际 Chromium 页面、HTTP、MCP、SQLite 和画布复跑。模型、询价和生成使用本机替身，真实供应商调用或费用均为零。

原页批准三张方向板后暂停，三条任务接单回执均已保存，画布尚无成图。打开同一项目的新标签页，再在原页点 Continue。实际 HTTP 返回 200 并沿用同一 run，原浏览器处理已接单的等待和落图。三张方向板重新下载均为 2048×1152。 [原页暂停](03-paused-before-placement.png) · [新页注册时的空画布](03-peer-empty-canvas.png) · [原页恢复三板](06-resumed-original-placements.png)

较新页在加载项目时继承了待完成任务，并可能显示自己的落图。测试在三张原图恢复后清空较新页的测试画布，再继续。用户选择 B，原浏览器验证来源，实际呈现独立封面报价，用户完成第二次 Start。封面生成及任务等待均由原页回执，较新页保持空白。实际上传只包含方向 B 的 21,792 字节，封面重新下载为 1536×2048。 [新增封面报价](02-before-start-2.png) · [新页进入封面时仍为空](06-peer-empty-before-cover.png) · [原页封面](06-synthetic-cover.png)

恢复三张方向板的前后，报价、上传和供应商生成数完全相同。整条回放共两个实际 Start、四个本机生成请求和一个 B 源图上传。上一候选 `0624768c` 在同一操作安排中，原页提交并收到封面，封面的等待命令随后进入较新页，无法在原 run 收口。 [旧版路由轨迹](062-before-wait-routing.json) · [当前请求、页面路由与终态](evidence.json)

当前候选完成并报告生成、落图各 4 张。恢复后的两次普通自检 `get_canvas` 仍由服务器发往较新页，两个命令在浏览器 HTTP 记录里都没有匹配回执。自检等待后沿用工具落图记录收尾，恢复 turn 为 44.94 秒，整条 Chromium 回放为 61.48 秒。 [页面、回复和耗时](SUMMARY.json)

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./reproduce.sh /path/to/ComfyArt /path/to/new-results
```

Python 依赖来自额外目录时设置 `POSTER_EXTRA_PYTHONPATH`。复跑使用该提交的构建及匹配锁文件的 Node 依赖，限制网络在本机环回。公开请求记录中的短时凭证已清除，浏览器页和命令关联标识使用稳定别名。 [校验清单](SHA256SUMS)
