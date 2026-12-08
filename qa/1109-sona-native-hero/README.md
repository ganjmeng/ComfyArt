# SONA Mini 2 · 同款实付产品的可编辑首屏

沿用 #1109 的冻结产品与右侧实付首屏 SHA `b3720f60…`。正中是右侧实付的 2560×1440 完整原件，左侧是 Lovart 同案历史 2048×1152 首屏，右侧是本轮在共享画布制作的 1440×840 桌面首屏。对照分开显示两侧产品各自的锚点血统。既有真图文件不变。 [四件套原件与历史签收](../1109-sona-four-native-artboards/README.md)

![Lovart 历史首屏、ComfyArt 实付原件与 ComfyArt 原生桌面首屏](lovart-paid-native-hero.jpg)

Lovart 的导航与主要操作入口构成完整页面层级，浅石台和工业线条突出声学产品。右侧原件维持银灰、网罩、旋钮和 SONA 标识，但只含大标题与短句。本次在原件的 `[1328,96,2488,1256)` 复用纯产品画面，保留实付产品像素来源，单独做清楚的品牌、导航、主要操作和已知三项产品规格。比较稿采用浅灰布局与深蓝方形操作区，锚图和其他分区保持原范围。

![390×836 手机首屏 PNG](sona-hero-mobile.png)

| 验收项 | 本机结果 |
| --- | --- |
| 桌面和手机原生交付 | 1440×840 与 390×836，分别 13、12 个原生可编辑文字对象。两种画板均编辑并恢复 CTA，关页重开、第二次独立跑完整流程，两张 PNG 各自逐字节一致。 |
| 文字规格 | 手机两个导航标签墨高 14、15 px，主 CTA 为 16 px，短句为 17 px。主 CTA 的前景和背景声明颜色对比度为 12.87:1。桌面主 CTA 墨高 19 px。 |
| 原件及限制 | 只用同一张实付首屏。原件重开后按下载字节复验，两个原生图层共享这一引用。文字与照片范围不相交。导航和 CTA 是可编辑的静态视觉对象。真实网站交互、Agent 默认产出及产品签收仍待验。本轮无供应商报价、提交或新增费用。 |

![重开后的两张原生独立画板](sona-reopened-native-artboards.jpg)

[桌面原生导出](sona-hero-desktop.png) · [结构化回执与来源哈希](hero-receipt.json) · [两次 Chromium 回执](chromium-6.xml) · [复跑](chromium-7.xml)

## 复跑

使用 `cab4557fec223042f625e2ec28fa5f4b2fe2d815` 的干净 checkout，保留该提交内已构建的前端。运行器使用已安装的 Python QA 依赖及 Chromium，仅放行本机回环。第三项是含 Lovart `turn2-02.png` 的目录，第四项是含右侧 `supplier-hero.png` 的目录。

```sh
bash fixture/run.sh /path/to/ComfyArt /tmp/sona-hero-review \
  /path/to/lovart/originals /path/to/comfyart/paid \
  cab4557fec223042f625e2ec28fa5f4b2fe2d815
```

可用 `SONA_PYTHON`、`SONA_EXTRA_PYTHONPATH` 指定现有依赖。首次用早期 SONA 同步树时缺相应原生裁切和导出工具，复验固定在已有的共享工具版本。
