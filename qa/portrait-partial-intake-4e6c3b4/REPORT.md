# #31 人像询问的子集回归

候选 `4e6c3b446c8203ea7fceea72aa51e80264f3048c`，tree `54c62a627756e807244ba526e3980bda7eab55a9`，dist tree `454b0c4d05908157773ff5f2e085acc25d86dc40`。直系父提交 `e469dd63d826d86c780f192f4fca0a41c4071f64`。

- 继续使用已有 `ask_user` 结构，技能指令给出 `ps_shots`、`ps_outfit`、`ps_scene` 三个机器角色。问卡文案随用户语言和 brief，`page_count` 等于实际未决的题数。继续报价时保留已确定细节和所选文字。
- 仅当显式计数为一或二、与题目实际数量相同、角色都已知且不重复时，保留所提交题目和动态文案，允许自由输入，清除默认和推荐。其它完整或不可判定的请求用旧三题复原与分页处理。
- 父提交上的新用例先复现四项失败，均为 zh/en 单题或两题被强制扩回三题。原分页和参数恢复用例六项通过。修复提交的 581 项定向含 #805 资产全部通过。现有 6 条真实 Chromium 回放通过，包括 zh/en 旧问卡，无参考提示和缺参拒绝/有效后续。未运行冻结场景的完整三份交付。
- 两次构建后 148 件 dist 逐字节一致。 `api/auto_models.json` SHA-256 `30d65b166118787ca918d090c7cd510e4baa7cf931dc58e414cb1564f231a944`。共享测试更新的 `api/portrait_studio.py` SHA-256 为 `b0f4212fe677e5d7eda6f8737d78876c89b8137f0647a556a788fc032247d892`。
- 无远端写入，测试使用空环境和本机回环替身，未调用付费服务。资料在本目录的 `red.log/xml`、`unit.log/xml`、`browser.log/xml`、`build.log`、`build-repeat.log`。
