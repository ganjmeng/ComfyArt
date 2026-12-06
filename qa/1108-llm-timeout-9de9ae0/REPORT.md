# #31 Agent 英文超时重试复现

原版门禁在 `adf28ca065e8f88227a69006cf47f4aba075ab16` 的端到端测试完成 268/268，剩 `15-timeout-retry-en` 一项单测失败。日志显示正常的最终回复与两条故障请求共用 0.3 秒期限，负载下最终回复超时后脚本耗尽。 [原版日志](https://github.com/ganjmeng/ComfyArt/actions/runs/47699709779/artifacts/16009132643)

`9de9ae015623138f9b790e3c8d0cbfbe3f693e45` 只改测试夹具，将 0.3 秒期限限于两条脚本指定的故障请求。保留真实 HTTP 超时、重试计数、最终回复语言与模拟生成次数。前端树仍为 `7e5f477c05f87cb55f96e24d9cc36a1879f8e52e`。 [修复提交](https://github.com/ganjmeng/ComfyArt/commit/9de9ae015623138f9b790e3c8d0cbfbe3f693e45)

用 [慢回复探针](slow_final_probe.py) 对最后一条正常响应增加 450 毫秒延迟。修复前中英两例均复现空回复，修复后中英两例通过。无探针的整组 Agent 回归在四个并行 worker 下 57 项通过。 [修复前](before.log) · [修复后](after.log) · [并行回归](parallel.log)

从上述两个提交的独立工作树执行同一命令，使用项目测试环境的 Python。将 `case_probe` 指向此证据目录。测试自带网络拦截，原复现另在回环网络限制下运行。

```sh
case_probe=/path/to/review-assets/qa/1108-llm-timeout-9de9ae0
qa_python=$(command -v python)
test_state=$(mktemp -d)
mkdir "$test_state/home" "$test_state/tmp"
env -i PATH="$PATH" HOME="$test_state/home" TMPDIR="$test_state/tmp" \
  PYTHONPATH="$PWD/..:$PWD/tests/agent_regression:$case_probe" \
  PYTHONDONTWRITEBYTECODE=1 COMFYART_SKIP_NODE_TESTS=1 \
  "$qa_python" -m pytest -q -p no:cacheprovider -p slow_final_probe \
  tests/agent_regression/test_agent_regression.py -k '15-timeout-retry'
```

修复后全量原版门禁退出 0。源码树 `5a8707b0e106c4297e6fa0ade7584202ca45d4c4`，前端树与 #1188 一致。UNIT 主组及浏览器组 6,857 通过、26 跳过，串行补项 44 通过，E2E 268/268，Node 462，类型检查和生产构建通过。 [复跑](https://github.com/ganjmeng/ComfyArt/actions/runs/47702201240) · [日志归档](https://github.com/ganjmeng/ComfyArt/actions/runs/47702201240/artifacts/16010407207)
