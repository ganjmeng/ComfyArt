# 已批准图像任务与画布落图绑定

本地候选为 `48cb924cd8c21d04f86d7f0934ede8efc5942b69`，直接父提交 `218d965033bba321ce753c3409d9cbe2d51454ed`，源码树 `3b2df108fcedfefdab97360c5dadea2a4b0b9012`，构建树 `2be59ee38d4be7d57a5385239cb405d79ae049b1`。候选独立于 #1100 计数分支。

真实受管提交接受后，服务器仅将本次活动 turn 已验证的供应商任务和 holder 记入账簿。受保护等图命令关联该任务、同一浏览器与项目、实际落地形状与资源，以及供应商已完成的唯一原件位置。作用域使用宿主 `request_user` 得出的用户，绑定已登记浏览器，并在提交、回执与读取时复查。普通 MCP 回包延用原有字段。浏览器在受保护回执中携带的完成任务 ID 在服务端剥离后才允许回到模型。新接口 `placed_image_receipt(chat, project, holder, user=...)` 提供同一活动 turn 内的只读查找。

实际 HTTP 测试验证选中的用户收到命令、同名项目其他用户的提交及回执被拒、公开等待无保护记录、同项目另一页面、错任务、错文件、Stop 和换 turn 都不产生记录。浏览器声明多个结果时不产生记录，模仿只汇报一个而实际供应商给出两个也不产生记录。重复同一任务等图不会覆盖首次认证落图，同一活动 turn 的第二个 holder 不会再登记同一供应商任务。公共生成和已结算状态沿既有路径处理。[197 项定向日志](targeted-final.log) · [TypeScript 日志](typecheck.log) · [构建日志](build.log)

真实 Chromium 跑 #1138 固定 brief 和已批准静帧加四秒循环。服务端 `ws:task1` 记录匹配实际画布 shape、asset 和原件位置，公开等待结果保留原字段。两次 mock 供应商 POST，真实供应商费用为零。[实际报价截图](browser/full-one-quote.png) · [实际画布截图](browser/full-canvas.png) · [请求及回执](browser/full-wire.json) · [浏览器日志](browser/browser.log)

这个查找只保存活动 turn 的观察。#1100 仍需用有效租约持久化先前批准行、用户选项及落图，并在后续报价和上传时核对活画布及内容字节身份。候选未连接 Ask 或 Continue，因此不会影响数量、退款、重放或平行 Draft。用户隔离沿用宿主身份提供方式及现有命令信封。

在精确 `48cb924c` 工作树执行 `bash replay.sh /absolute/path/to/ComfyArt /absolute/path/to/new-results`。脚本校验源码及构建树，通过主动环回限制执行项目测试。解释器默认 `/workspace/.comfyart-test/bin/python`，可设置 `PLACEMENT_PYTHON`。
