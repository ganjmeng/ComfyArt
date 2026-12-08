# #37 Alex Chen · 方向 C 的原生对照预览

Lovart 历史真实选卡截图的按钮 A 为语义「方向 C 差异化信号」，随后归档 JPEG 为 4128×1024。ComfyArt 当前 #1118 的实付方向板仍在 HOLD，实际方向卡仍未作答。此次只在独立本机项目中用已付右板的 C 区科技纹理作同方向预览。Lovart 真终稿只用于审图对照。

![Lovart C 真实终档与 ComfyArt 独立原生预览](lovart-c-and-native-preview.jpg)

右侧以同一实付 PNG `f1095f42…` 的 `[715,1046,1115,1334]` 裁片取点阵纹理，取样区域无肖像或原嵌入文字。深蓝底、渐变过渡和三层文字均用原生对象完成。截图中的 Lovart 方案有更强的蓝色波带动势，首词出现重影。此次右侧布局保留三行准确文案，点阵更静，左侧给头像留位。

| 检查 | 实测范围与结果 |
| --- | --- |
| 物理导出 | `1584×396` PNG，正好 4:1。原生 1× 初次和重开下载同 SHA-256 `b80d7e1aac9bf541f10cd96f7353684844dcda3610504291b321040bec46db00`。 |
| 左下头像区 | `[1,150,485,395)` 内 118,580 像素均为 RGB 7/27/49，三行文字绘制前后逐像素一致。头像仅在演示图中用灰色圆形模拟。 |
| 横向裁切与手机 | 保留 `[126,1458)` 的对称压力裁切，三行实测墨迹均在裁切边内。390 px 首行约 7 px、主张约 10 px，320 px 首行约 5.77 px，虽无截字仍偏小。此处的裁切和头像是假设预览，未实测 LinkedIn 的线上展示。 |
| 原生文字与真实背景 | 三层保留完整语义文案，实际改写恢复一层。声明墨色对文字下方最亮画素的比值分别约 11.57:1、7.90:1、13.37:1。源 PNG 重开仍逐字节相同。 |
| 生成与发布 | Chromium 定向 1/1，供应商报价、提交、新增费用均为零。此预览复用第一阶段实付原件；右侧真正选向、生成成片与发布角色签收仍待验。 |

![390 px 和 320 px 模拟头像及裁切](mobile-avatar-stress.jpg)

![重开可编辑画板](reopened-direction-c-artboard.jpg)

## 复跑

使用干净的 `cab4557f`、对应前端产物及已安装的 Python/Chromium 测试依赖。通过 `ALEX_PAID_ORIGINAL` 指定上述右侧实付 PNG，`ALEX_LOVART_ARCHIVE` 指向同时含 `question-card-2-selected.png` 和 `final-original.jpeg` 的左侧归档。回放清空进程环境，只允许本机回环。前端用已有原生工具创建画板、裁切、落字、编辑和导出，渐变与字重沿用通用画布属性。

```sh
ALEX_PAID_ORIGINAL=/path/to/supplier-original.png \
ALEX_LOVART_ARCHIVE=/path/to/lovart/linkedin-banner \
bash run.sh /tmp/alex-direction-c-qa /path/to/ComfyArt
```

可使用 `ALEX_PYTHON`、`ALEX_TEST_PYTHONPATH` 和 `ALEX_CHROMIUM` 指向已有依赖。 [机器回执](receipt.json) · [Chromium 回执](browser.xml) · [方案与来源哈希](layout.json)
