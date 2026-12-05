# #1165 在具备隔离能力的 Linux 上运行 SVG 测试

PR #1167 提交 `81725b6` 只增加独立的严格 SVG CI。GitHub Actions 使用 Ubuntu 22.04 和内核 `6.8.0-1073-azure`，测试时检出 `2cf28cfe4cfb512c19430753a2b9d3beb38d389a`。检出树与 PR 提交的 Git 树 `5cfad35236b9e697fac776146472934a77998274` 一致。 [GitHub Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47571113668/job/145833907078) · [日志摘录](hosted-job.log)

5 项测试在 0.96 秒内通过。覆盖生产 worker 确认网络与文件隔离后生成 PNG、SVG 原文件与预览保存、缩略图拒绝脚本、缩略图失败响应，以及隔离能力缺失时保持拒绝。使用原仓库断言和本机测试数据。

先前完整离线门禁 `fc27691` 在当前 Cloud 执行器上的记录仍为 216 项 E2E 通过，4 项生产 SVG 隔离测试因宿主能力失败。托管 CI 在同一主干基线的独立任务上验证了这四条生产路径。 [先前门禁和宿主诊断](https://github.com/ganjmeng/ComfyArt/blob/1f27b23236a0d9d1b2c5b931d2fc01e97c677f9d/qa/offline911-aggregate-fc27691/REPORT.md) · [既有 SVG 界面三态截图](https://github.com/ganjmeng/ComfyArt/blob/fa6aee329f3cebb5b0f838e8793b9fb1c6816459/qa/offline1163-media-svg-e37b7e0/REPORT.md)
