# #1100 选板绑定验证

Draft `06e8233fe6474a6c243146cb7e75db42d067bf23` 与浏览器候选 `e3d773994beb8dd7889cc2e057bb40c83b20ebf7` 的 `api`、`bot`、`src` 和 `dist` Git 树完全相同。后续提交只同步 `tests/test_product_packaging_flow.py` 对共享技能表的 SHA-256 固定值。独立校验的头像与通用自检文件摘要沿用原值。 [生产源码一致性](source-match.json) · [正式提交包装检查 75 项](packaging-pin.xml)

七条真实 Chromium 回放使用已归档的「野白电台」brief 和本机供应商替身。选 B 后，A 在询价或提交前被拒绝。有效的下一份 Start 只上传长度为 21,792 字节、摘要为 `275beee07000008b37d4174be7d43bb30a0d66129e58e100aa3446b88e32283f` 的 B 原图。模型提供的错位缩略图和被过滤的备用报价项都未改变选卡来源。 [完整报告、截图与固定重放输入](../selected1100-e3d7739/REPORT.md)

模拟 B 的提交前价格从 `$0.04` 变为 `$0.06` 时，首次 Start 只在供应商收到 A、C。下一份 Start 单独为 B 报价，三张候选的展示顺序仍为 A、B、C。独立同一交付连续确认 5 和 9 积分的回放中，只有最新 9 积分限额有效。 [供应商替身过程](../selected1100-e3d7739/partial-price-drift/evidence.json) · [连续报价的独立复验](e3d-consumer-repeat-start-green.log)

Continue 从选板后的检查点恢复 B。删除 B 后，原 run 自检结束且未触发新询价、上传或提交。旧通用自检会重复统计已完成的 C，文案显示生成 4 张，请求记录有 3 次生成，实时画布剩 A、C 两张。供应商接收与选板回执的恢复分属两个阶段，本轮验证覆盖用户已经选板后的恢复。 [删除 B 的回放](../selected1100-e3d7739/continue-stale/evidence.json)

420 项定向测试通过，1 项跳过。迟到生成和退款回执不改写同聊天的下一轮。两次构建的 `dist` 树均为 `6ff1e99614677786a2638de4f9c19b5ac4ffb541`。测试中的 supplier POST 和上传都停留在本机替身，真实费用为零。 [420 项 JUnit](e3d7739-focused.xml) · [迟到回执测试](late-guard-6db.log)
