# #990 固定模拟图与实际请求尺寸

候选 `ca8bf2bbee05e6450d352cdf65af346c8967e2cd` 基于 `7635034e8d47d51d294339f7ffb8b7451544c5ec`。Chromium 创建锁定 1024×1280 的生成卡，检查 Qwen 模拟供应商收到的原始 POST 和实际放入画布的 PNG。

| 回放 | 模拟端收到 | Chromium 解码落图 | 尺寸提示 |
| --- | --- | --- | --- |
| 验证正常 POST | `size=1024*1280` | 2048×682 | 显示实际 2048×682，按原图交付 |
| 仅替换 POST 尺寸 | `size=768*960` | 2048×682 | 相同 |

负例在供应商请求构建后只替换尺寸，保持相同 4:5 比例、模拟返回图和 UI。原来的交付提示在两例均出现，新增的请求断言准确检出尺寸漂移。两项 Chromium 验证均通过。真实供应商调用和费用为零。

![两次回放里相同的尺寸提示](size-locked-size-notice.png)

[真实模拟 POST 正例](size-locked.json) · [实际模拟 POST 负例](wrong-provider-size.json) · [Chromium 日志](chromium-evidence.log)
