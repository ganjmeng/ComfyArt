# 原浏览器绑定验证和定向结果

对照 `d9a2021` 可把生成等待恢复到原浏览器，但随后在更新的同项目标签页验证方向板失败。当前 `0624768c` 将恢复等待和素材验证都发送到原注册页，结果通过。批准的生成继续使用验证到的页面。同一账户新开页面时，旧批准不会改发给新页面。原页面换项目、换用户或断开后，旧命令在供应商接收前被拦截。接收后的回执仍归原任务。 [对照输出](d9a-two-page-source-red.log) · [当前输出](062-two-page-source-green.log) · [独立脚本](two-page-restored-board-control.py) · [页面变动输出](062-page-handoff-control.log)

14 项 HTTP 恢复与页面绑定及 41 项落板、字节摘要和自检测试通过。继承的画布页面仍要重新验证源素材及字节摘要。回放覆盖原标签保持在线的恢复。刷新或重启后的无人值守恢复有独立记录。 [HTTP](062-focused-http-loopback.log) · [落板与自检](062-placement-selfcheck-loopback.log) · [窗口刷新 #1176](https://github.com/ganjmeng/ComfyArt/pull/1176)

当前提交的定向检查通过 380/381，唯一报错是主干与旧 Draft 均可复现的 `TestLoopGuard.test_identical_call_three_times_stops`。TypeScript 检查通过，Vite 重新打包的 148 个文件逐字节匹配当前 `dist`。测试的供应商请求限于本机替身。 [定向 JUnit](../focused/0624768-focused.xml) · [主干及旧提交差异](https://github.com/ganjmeng/ComfyArt/blob/a5a69227f38630b26725d7061b112b9be7f97a91/qa/hosted1100-06e8233/failure-comparison.json) · [当前原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47631573024)
