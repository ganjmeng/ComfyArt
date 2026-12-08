# Pulse #1126 静帧对照

Lovart 真原件为已归档同案静帧，1152×2048。ComfyArt WaveSpeed 同案实付原件为 1440×2560，历史费用 US$0.09。两个原件均按 9:16 构图。Lovart 以更集中、尖锐的斜向银色轮廓和较紧的上下标题见长。ComfyArt 原件的金属枝状轮廓更伸展，蓝白反光和底部薄雾更明显。

| 文件 | 内容 |
| --- | --- |
| desktop-stage-comparison.jpg | 同尺度 Lovart 真原件、ComfyArt 实付真原件和 ComfyArt 原生修订 |
| mobile-390-comparison.jpg | 每张卡片实际宽 390 像素，依次为 Lovart、ComfyArt 原件等比画板、ComfyArt 原生修订 |
| native-canvas-reopened.jpg | 从项目快照恢复后，Chromium 里的原生画板 |
| native-static-576.jpg | 原生静帧 576×1024 审阅预览 |
| evidence.json、browser.xml | 共用工具、尺寸、零费用和重开导出回执 |

右侧修订沿用同一个资产 ID，将实付原件完整等比缩到 0.8×，无裁切。原生渐暗板覆盖旧标题，保留上方 1,651,968 个像素与等比基线一致。三层可编辑文字写作两行标题 `PULSE 09 · WINTER LIVE` 和独立日期地点 `2026.12.20 SHANGHAI`。日期地点是确认范围内的行动信息。390px 下标题与日期可读，字行和边距留在画板内。右侧保持实付原件更宽的金属轮廓。变更集中在标题区和日期区。

共享画布 Chromium 回放通过，尺寸为物理 1152×2048。使用独立新项目 ID 打开快照，恢复源 PNG 仍逐字节一致，原生导出 1× PNG SHA-256 与首次导出一致。渐变和字距由现有编辑器形状配置，放置、画板、文字、基础形状和导出使用共享 MCP。回放固定在共享画布候选 `cab4557f`，验证范围为零费静帧后期。实付原件的供应商尺寸差异与正式角色签收继续留档。标题、金属、背景三个动效参数仍待答，没有追加报价、上传或视频提交。

## 重跑

在精确 `cab4557f` checkout 上运行 `bash run.sh /path/to/ComfyArt /path/to/archived-paid-original.png /tmp/pulse-static-evidence`。脚本只用回环，`PULSE_QA_PYTHON`、`PULSE_QA_PYTHONPATH` 和 `PULSE_QA_CHROMIUM` 可指定本机已安装依赖。 [冻结参数](case.json) · [同案实付原件与账务](../1126-pulse09-real-static-3bd24bff/README.md)
