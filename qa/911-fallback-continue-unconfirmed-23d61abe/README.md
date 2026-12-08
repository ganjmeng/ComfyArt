# #1216 备用回执丢失后继续的同构建红绿对照

两次独立真实 Chromium 回放使用同一构建 `2596fc79cf66284b568688ebbb6df51a72150cae`。直接父提交 `2cfcd5d25a317514b172cef909010c1a451764cf` 与候选 `23d61abe038f981da2486fa30ced81802ceaa30b` 各运行同一冻结棋盘图、同一矩形编辑简报和同一无任务 ID 的 Flare 本机响应。每次初始 Sunburst 故障后均用真实 UI 二次确认备用 Flare。实际供应商请求、费用和交付图片均为 0。

![直接父提交接受继续并重新显示 9 积分报价，原占位仍待确认](baseline/fresh-quote-after-continue.jpg)

![候选仅显示结果待确认，保留原图与占位](candidate/pending-continue-blocked.jpg)

| 同阶段观察 | 直接父提交 `2cfcd5d25` | 候选 `23d61abe` |
| --- | --- | --- |
| 未确认回执的画布状态 | 保留原图与一个待确认占位 | 保留原图与一个待确认占位 |
| 「继续」 | 可见，点击返回 200 | 已隐藏，同一浏览器会话直接请求返回 409 `paid_unconfirmed` |
| 原价流程之后的 Planner 和报价 | 重新规划，出现 9 积分 Sunburst 报价 | 0 规划、0 供应商报价、0 新报价卡 |
| 新 POST | 新报价确认前 0，确认后同裁片 Sunburst 1 次 | 0 新浏览器上传、0 供应商裁片上传、0 生成 POST |
| 恢复后状态 | 进入另一个生成步骤 | 运行仍暂停，聊天消息数不变 |

直接父提交的新 POST 与悬而未决的 Flare POST 在同阶段使用相同裁片、比例、清晰度及提示。比较以每个供应商 URL 对应的上传字节 SHA-256 取代临时 URL，逐字段复算结果完全相同。旧 Flare 和复提 Sunburst 的模型 ID 不同。基线记录的是该行为可复现，属于回归证据。[直接父提交的结构化比对](baseline/normalized-comparison.json)

候选检查从原生画布初次发送，到结果待确认，再到同浏览器会话直接尝试继续。被拒后检查无新聊天、计划、报价、上传或生成。旧回执仍为 `unknown`、`possibly_billed: true`、`fallback_blocked: true`，无可追踪任务 ID。直接父提交 1/1 用时 5.69 秒，候选 1/1 用时 7.31 秒，两次原始退出码均为 0。

## 复跑

需要包含两个对象的 ComfyArt Git 检出、仓库测试依赖、Chromium 和 C 编译器。工作目录隔离于 `/dev/shm`。可以指定 `MASK_QA_PYTHON`、`MASK_QA_PYTHONPATH` 和 `MASK_QA_CHROMIUM`。同一份脚本可复跑两组。

```bash
bash baseline/run-proof.sh /path/to/ComfyArt 2cfcd5d25a317514b172cef909010c1a451764cf /path/to/new-baseline-output
CONTINUE_EXPECTATION=blocked bash baseline/run-proof.sh /path/to/ComfyArt 23d61abe038f981da2486fa30ced81802ceaa30b /path/to/new-candidate-output
```

包内截图来自本机合成输入。回执保留脱敏事件、报价及工具状态。运行 `sha256sum -c SHA256SUMS` 核对截图、回执与脚本。
