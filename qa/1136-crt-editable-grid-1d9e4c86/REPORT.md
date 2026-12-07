# PULSE-84 音序器可编辑修复与实测导出

在之前的 WaveSpeed 实付图上，使用已归档的精确 2048×1536 拟合文件作底层。现有画板、矢量、文本和批量更新工具重建音序器内部。编辑后可在原生画布数出 16 列、4 轨和 12 个亮格。所有步号都在对应列中。播放头与同一根轨线重合。原生保存后重开，能分别修改并还原一个编号和一个亮格。共享画布能力由脚本回放验证。 [配置与复跑](fixture/README.md) · [项目快照](project-snapshot.json)

| Lovart 冻结实付画面 | ComfyArt 同实付原件经画布编辑 |
| --- | --- |
| ![Lovart CRT 图](https://raw.githubusercontent.com/ganjmeng/ComfyArt/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface/originals/final-01.png) | ![ComfyArt 16 步编辑成片](edited.png) |

同一导出路径下，变化限于像素范围 `x=82…1314, y=906…1204`。其余像素逐一相同。保留了 CRT 扫描线总体效果、品牌、示波器和振荡器。Lovart 的实物合成器与叠窗层次更丰富，ComfyArt 的音序器列号和格线结合更清楚。新网格比周围生成像素更规整，仍可观察到叠层质感差异。此次验证为静态视觉和编辑状态。 [像素与原生验收回执](evidence.json) · [实付原件](../1136-crt-paid-e2bfeb6/REPORT.md)

![重开项目后的原生可编辑画布](native-canvas.png)

共享导出发现额外缺陷。原精确候选的 2048×1536 画板选择 PNG 1x 后下载为 4096×3072，因为 tldraw 对栅格另套了一层 2 倍像素比。共享修复显式锁定 PNG、JPG 的像素比，保留用户选择的倍率。原生 1x 下载核对为 2048×1536，修复前复现 5 项失败，修复后 11 项格式与倍率回归通过。 [原生失败回执](export-scale/export-1x-red.json) · [修复后回归](export-scale/regression-green.log)

![实际导出时选择了 PNG 1x](native-export-1x.png)

零新增费用，外部供应商生成与询价均为 0。脚本输入区域和音符位置来自独立审查测量。自动 Agent 对任意 CRT 新构图定位和执行网格修复、正式产品设计签收及合并后主干验收仍待验证。

共享尺寸适配与之前的释放前置采用合并验证提交 `107a1362`。加入栅格倍率修复的整合提交为 `1d9e4c86`，使用原版脚本分别托管验证。共享倍率修复独立置于 `873c6342`。 [适配门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47773026783) · [最终集成门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47774178828) · [共享倍率提交](https://github.com/ganjmeng/ComfyArt/commit/873c63426a876828dde18b9aa5f834bbb4743191)
