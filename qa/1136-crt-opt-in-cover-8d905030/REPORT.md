# PULSE-84 显式尺寸适配与已付任务恢复

全量门禁发现，比例裁切的初版会改变换装和人像的原件。`8d905030` 把裁切放到静态图的显式交付策略，由 CRT 配置启用。供应商可直接接受精确像素时仍走原有路径。PULSE-84 的 2224×1664 供应商原件逐字节保留，2048×1536 落板使用独立文件。后端回执记录两者尺寸、原图引用和裁去的 5 像素宽度。 [原件与导出回执](receipt.json) · [原生落板记录](fit/paid-original-replay-evidence.json)

| Lovart 冻结实付原图 | ComfyArt 同实付原件经可编辑网格修复 |
| --- | --- |
| ![Lovart PULSE-84 真图](../../911/lovart-ai/crt-interface/originals/final-01.png) | ![ComfyArt 16 步音序器成片](../1136-crt-editable-grid-1d9e4c86/edited.png) |

使用相同原件、同一冻结输入与实答复跑。一次原生批准关联一个回放任务，Done 1/1/1/0，未产生外部请求或费用。CRT 复跑另验证四轨 16 步的可编辑结构及 1x 导出，重新保存、重开和恢复编辑后成片 SHA 一致，改动区外像素一致。Lovart 的乐器造型与叠窗更丰富，ComfyArt 网格更易读，新网格的字体仍较规整。 [原生编辑回执](grid/evidence.json) · [双侧真图与独审说明](../1136-crt-editable-grid-1d9e4c86/REPORT.md)

定向回归 265 项通过，包含原版换装、人像、包装保护，中英文原生回放，以及精确适配、保留原图、过程重启恢复和尺寸不足。额外覆盖拟合副本写盘失败时同一任务照常交付原图与双语提示，供应商只收一次提交。已提交任务保存目标尺寸，恢复继续查同一任务。 [定向测试原始结果](recovery-pytest.xml)

原件引用保存在后端回执。画布恢复原图仍无界面入口。已完成并重启的任务仍依赖可用的供应商状态与下载地址。全量原版门禁运行中，正式产品设计签收与 Agent 对新构图的自主定位修复仍待验证。 [原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47776731292) · [独立 PNG/JPG 倍率修复 #1202](https://github.com/ganjmeng/ComfyArt/pull/1202)

回放命令沿用付费 CRT 冻结夹具，`fit-fixture` 含最终源、树及 dist 锁定。按原夹具设定 `CRT_ARCHIVE`、`CRT_SHARED_FIXTURE`、`CRT_LOVART_ORIGINAL` 和 Python 环境后，从干净检出运行 `bash fit-fixture/run.sh /path/to/ComfyArt /path/to/new-evidence`。编辑回放使用 [编辑夹具](../1136-crt-editable-grid-1d9e4c86/fixture/README.md) 和 [归档底图](../1136-crt-shared-fit-43ec71bc/canvas-delivered.png)。
