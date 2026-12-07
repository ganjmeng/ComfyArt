# #21 Before 原生来源与确认回测

隔离用例在 `649c5773c75cde94c3f22bdfc01a96ad95278f38` 上使用明确标记的 2048×2048 模拟 After。待导入源仍是效果示意，沿用 B/B/A。Chromium 通过文件输入导入，核对新会话内的真实画布 shape、asset、挂载地址与字节。报价前和确认前均读取同一原件，唯一的供应商替身上传再次核对了该 SHA-256。 [替身计划](scenario.json) · [导入截图](dry-synthetic-02/00-imported-mock-after.png)

原生报价一行，实际路由为 `openai/gpt-image-2.6-flare/edit`、1:1、2K、一个引用占位。一次 Start 202 后仅上传一次模拟 After，只派生一张左侧 Before。两图均可从画布下载，未出现最终合成报价。实际费用为零。 [回执](dry-synthetic-02/evidence.json) · [原生画布](dry-synthetic-02/03-before-and-imported-after.png)

精确像素候选 `bytedance/seedream-v4.5/edit` 的归档 schema 支持 `size=2048*2048` 与一个图源。当前候选的通用 `generate_image` 带参考图时用默认编辑路由；指定该编辑型号会被生图登记校验清掉。另一个原生 `edit_image` 虽有通用 `model` 字段，前端快速编辑入口没有传递该字段。精确型号、固定像素及一引用的同档价格，仍须同一共享模型选择器同时用于报价和执行。 [路由验证](exact-edit-boundary.xml)

原付费任务退出后清理 Chromium 及其临时应用存储，历史项目的原生形状 ID 无法从 PNG 恢复。将来在新项目导入经过验收的 After 时，记录源供应商任务及收据、原件 SHA、新项目的 shape 和 asset、报价和确认 ask、实际唯一上传 SHA。这样可证明原件连续性。需要验证原生生成后的放置身份时，可在一个新回放内先用归档原件走原生落图，再延续同一项目，并归档为同一回放内的继续。此次真实首张原件均未作为派生输入。 [留存的首轮偏差来源](held-after-provenance.json) · [待复测的 After 提示建议](after-corrective-prompt-proposal.json)

无凭据复跑 `./run.sh <新结果目录>`。
