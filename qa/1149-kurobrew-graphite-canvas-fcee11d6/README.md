# KuroBrew 石墨色中英双语长页原型

在 ComfyArt `fcee11d6` 的原生 Chromium 画布上复跑。1120×2300 画板保留产品主图、手冲场景和磨豆机视图。底色改为石墨灰，氧化铜强调首屏，冷金属灰用于次级文字及图像外框。四张 #1149 已实付 PNG 均来自发布证据，按各自原比例放置。图片外侧的 2px 描边单独绘制，保留图像本身的像素与字节。已发布浅色对照保留原样。

两次通过正常保存流程重开项目，确认 14 个文本对象可编辑，中英文修改和指定颜色均保存。四张画布 PNG 的像素和 SHA-256 与发布原件一致。按 WCAG 相对亮度计算，底色与高亮文字、氧化铜文字、冷钢文字的静态对比分别为 14.00∶1、6.18∶1、8.78∶1。供应商报价、任务及新增费用均为 0。

- [原生整页截图](native-02/01-long-scroll.jpg)
- [原生首屏截图](native-02/02-editable-hero.jpg)
- [结构化回执](native-02/receipt.json)
- [Chromium 测试记录](native-02/browser.xml)

本回放验证已有画布工具和归档素材可承载石墨色双语布局。技能自动编排、交互网页和移动端响应式均超出本次验证范围。

## 复跑

使用 `pin.json` 中的固定干净工作树、已有 Chromium/Playwright 的 QA Python、C 编译器和可写临时目录。第二个参数指向发布证据中的 `qa/1149-kurobrew-four-paid-74cbd378`。脚本清空继承环境，使用共用回环网络夹具。默认临时目录为 `/dev/shm`。

```bash
KURO_QA_PYTHON=/path/to/qa/python \
bash ./run.sh /path/to/clean/ComfyArt \
  /path/to/review-assets/qa/1149-kurobrew-four-paid-74cbd378 \
  /path/to/new-results
```
