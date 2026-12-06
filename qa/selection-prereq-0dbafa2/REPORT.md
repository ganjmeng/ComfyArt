# 方向板提交后等待的 Continue 回放

独立本地候选 `0dbafa2e8f724723fcffc59ef0c8c9e35f5401ce`，父提交 `06e8233fe6474a6c243146cb7e75db42d067bf23`，源码树 `bc91681e69e7feee286bcdca0d34f0fa6196bfcd`，前端树 `6ff1e99614677786a2638de4f9c19b5ac4ffb541`。当前 #1100 Draft 仍为父提交。

真实 HTTP、SQLite 和本机 WaveSpeed 流程模拟供应商接收一张方向板后暂停。在父提交中，同项目稍后打开的页面会收到等待命令。候选从已结算的原任务与 holder、现有租约和已登记页面重新绑定，只把等待发给原页面。继续等待新增供应商 POST 为零，落图继续经过既有任务与原件摘要核对。 [父提交反例](continue-06e-red.log) · [76 项定向日志](continue-green.log) · [JUnit](continue-green.xml)

覆盖原页面、原页面关闭、其他账号、其他项目、旧记录缺少页面、无匹配结算、等待期间 Stop 与替换轮次。原页面仍在线且相同账号及项目有效时才可恢复。跨浏览器重载或后端重启的恢复仍需另行校验。
