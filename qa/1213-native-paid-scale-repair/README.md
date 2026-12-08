# #1213 今日续命 · 原生尺度修正

基于具名 Flare 已实付的 1024×1024 右图。原图 SHA-256 为 `7afb9e7d6ebb198c53b552a3db1a0fd77570bb035bd323e0c8b8aee1def0cbf1`，保留为独立原始资产。同一资产的三层引用分别承载原始画面、纸面遮盖和缩小后的人物与方糖，使用公开 `create_frame`、`place_image` 和 `export_artboard`。调整只作用于人物方糖及背景局部。

在灰度低于 75 的相同墨迹阈值下，杯高维持 388 px，人高由 193 px 调整为 121 px，比例从 2.01 提升到 3.21。杯子和四字区域逐像素不变。原生保存经项目接口确认五个形状进入文档存储，重开后仍引用同一个原件，1× 导出再次得到相同 PNG，SHA-256 为 `a269ebe3d9febbd6cf84980ebc4fe767aac499fb9bad164bc4d5209079e7caba`。实际 Chromium 1/1，供应商报价、提交和新增费用均为零。

![重开的原生画布，左原件右比例修正](reopened-native-scale.png)

![原生 1× PNG](native-size-study.png)

两个版本都仅有一只可辨的手，双手搬糖继续 HOLD。左侧当前只确认了有范围交集的技能卡。右侧付费任务、画布派生和 Lovart 同案产物分别验收。

[原始实付与右侧验收](https://github.com/ganjmeng/ComfyArt/issues/1213) · [尺寸、裁切与导出的机器回执](receipt.json) · [真实浏览器回执](browser.xml) · [项目快照](project-snapshot.json)

以 `NATIVE_SCALE_SOURCE` 指向上述原始文件，使用 `run.sh <本包目录下的空输出路径>`，复用本 Cloud 的已钉版本及回环测试依赖。脚本对精确代码树、前端产物、实际输入尺寸和哈希失败即停。
