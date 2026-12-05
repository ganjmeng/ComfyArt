# #911 共用流程的完整离线门禁

主干 `9db927553255a86a232e4efd698da977db7cac9e`。两轮均在完整检出上运行仓库原版 `scripts/gate.sh`，TypeScript 与 Vite 构建通过。测试只使用本机连接和模拟响应，真实供应商调用及费用均为零。 [提交、父提交与打包检查](composition.txt)

| 候选 | UNIT 收集 | 通过 | 失败 | 设置错误 | 跳过 | E2E 收集 | 通过 | 失败 | 设置错误 | 门禁退出 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| #1154 历史 `d734580` | 6,547 | 6,441 | 20 | 56 | 30 | 214 | 198 | 12 | 4 | 1 |
| 首轮整合 `9acc73d` | 6,596 | 6,560 | 5 | 1 | 30 | 215 | 204 | 11 | 0 | 1 |
| 二轮整合 `fc27691` | 6,600 | 6,566 | 4 | 0 | 30 | 216 | 216 | 0 | 0 | 1 |

首轮整合 #1154、#1156、#1158、#1160 和 #1162。前端包从合并后的源码重建，同时保留已报价模型变动和供应商终态超时的各自提示。原先 92 个异常降到 17 个。71 个 Chromium 文件策略失败、共享审批在主干的 4 项异常、以及英文问询卡测量误报均转绿。首轮新暴露的 ACP Kit 校验在原 #1156 候选 `01b3ac9` 单独复现。 [首轮官方日志](first-gate-transcript.log) · [首轮统计](first-counts.json) · [首轮逐项结果](first-exceptions.tsv) · [整合功能 73 项定向](aggregate-targeted.log)

第二轮整合追加 #1156 `1870fce` 和 #1164 `e37b7e0`。应用层接入每轮 MCP 请求头并清理共享错误诊断，Kit 仍满足原始锁。离线媒体继续验证实际解码、播放和尺寸。标准 Playwright Chromium 恢复 SVG 画布三态。修复整合的中间候选 `323d30e` 通过 104 项定向，最终 `fc27691` 继续执行完整门禁。 [104 项日志](repaired-aggregate-targeted.log) · [当前官方日志](final-gate-transcript.log) · [当前统计](final-counts.json) · [当前逐项结果](final-exceptions.tsv) · [ACP 截图](https://github.com/ganjmeng/ComfyArt/blob/63fe8b658cb13b7deefc9fd5e9824c5f7025d1da/qa/offline1156-vendor-1870fce/REVIEW.md) · [离线媒体及 SVG 截图](https://github.com/ganjmeng/ComfyArt/blob/fa6aee329f3cebb5b0f838e8793b9fb1c6816459/qa/offline1163-media-svg-e37b7e0/REPORT.md)

216 项 E2E 全部通过。剩余 4 项均为 #826 的生产 SVG 隔离检查，逐项与当前主干上的失败一致。当前宿主的 `/proc/self/uid_map` 只读，Landlock ABI 查询返回 `ENOSYS`。实际生产 worker 以 `isolation_unavailable` 拒绝渲染，预览和下载都为空。完整门禁因此仍退出 1。 [宿主运行诊断](host-runtime-probes.log)

#990 的原始请求审计另在精确 `49e141e` 通过 133 项交叉回归。覆盖评论编辑裁剪、分镜尾帧、包装四图模型及同画幅分辨率下降。 [交叉回归日志](qa-990-cross-49e141e.log) · [分镜与包装定向证据](https://github.com/ganjmeng/ComfyArt/blob/92bb85942a41e2da72a4efc7e986ec3cf26b5e21/qa/offline990-storyboard-packaging-4037eff/REPORT.md) · [同画幅尺寸截图与实际请求](https://github.com/ganjmeng/ComfyArt/blob/2d2ee2b8586e1236c50a6e9660ac25d0cd184802/qa/offline990-typed-ratio-49e141e/REPORT.md)
