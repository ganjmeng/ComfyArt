# #31 缺图提示与授权参考交付

候选 `57d9fb066a41ba61161f0e94cee0c977d250b7bb`，前端产物保持 `7e5f477c05f87cb55f96e24d9cc36a1879f8e52e`。上次 `663690b1` 同产物原版集成的确切失败为 1 个 UNIT 和 4 个 E2E。旧文案检查要求两个位置持有同字面参数，当前跟进工具自行绑定已保存照片。两条上传展示 E2E 被凭据检查提前截断，另两条旧测试试图在未经审批时直达有效提交。

明确选了人像技能且未附照片时，工具和原生 Local 先给中英文零成本上传提示。已上传的参考图仍经过同一套参数检查、原图校验和原生批准。新 Full App 在一次授权前检查缺景别和未随消息提交的画布图片，两者零报价零提交。正确参考只生成并落板一张。5 个后续人像重做与横版用例保持通过。

397 项 Python、同提交 9 项 Chromium、标准 CI 均通过。当前浏览器仅访问本机替身，新增费用 US$0。历史付费成品的视觉缺口等待真实对照。

[上轮准确失败名](predecessor-cases.txt) · [当前测试结果](browser.xml) · [定向结果](targeted-unit.xml) · [标准 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/47699713820) · [当前原版集成门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47699709779)

## 2026-12-06 原版全量门禁

测试源码 `adf28ca065e8f88227a69006cf47f4aba075ab16`，源码树 `6d8ae90ccaee2edbd376b61503c05c51321ebab3`。前端树 `7e5f477c05f87cb55f96e24d9cc36a1879f8e52e` 与 #1188 正式候选一致。E2E 268/268，Node 462，UNIT 主组及浏览器组 6,856 通过、26 跳过，串行补项 44 通过。全量门禁退出 1。

剩余失败为 `tests/agent_regression/test_agent_regression.py::test_agent_regression[15-timeout-retry-en]`。英文超时重试场景最终回复为空，失败发生在回复语言断言。产品真图仍待复核七分身裁切与配饰。 [工作流](https://github.com/ganjmeng/ComfyArt/actions/runs/47699709779) · [日志归档](https://github.com/ganjmeng/ComfyArt/actions/runs/47699709779/artifacts/16009132643)

已用 450 毫秒慢回复探针在中英文复现同一空回复。测试夹具将短期限限定到故障请求后，探针中英 2/2、Agent 并行回归 57/57。 [复现与修复](../1108-llm-timeout-9de9ae0/REPORT.md) · [同产物原版复跑](https://github.com/ganjmeng/ComfyArt/actions/runs/47702201240)

修复后同产物全量验证 `9de9ae0` 退出 0，UNIT 6,857/26 跳过、串行补项 44、E2E 268/268、Node 462。门禁绑定集成源码。正式 #1188 的实图和三签仍待确认。 [全量通过](https://github.com/ganjmeng/ComfyArt/actions/runs/47702201240)
