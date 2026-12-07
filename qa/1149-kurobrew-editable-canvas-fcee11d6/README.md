# KuroBrew 中英双语长页原型

在固定 ComfyArt `fcee11d6` 的 Chromium 原生画布上排成一张 1120×2300 画板。布局使用已有 `create_frame`、`add_shape`、`add_text` 和 `update_shapes` 命令，包含产品主图、手冲场景和磨豆机视图。四张图片直接上传 #1149 已实付并发布的 PNG。每张的画布下载 SHA-256 和像素尺寸在编辑及重开后均与原件一致。

画板包含 14 个独立可编辑文本对象。测试使用正常保存流程两次重开项目，修改并验证中文「温控壶与磨豆机」和英文 “Kettle and grinder”。截图采集于第二次重开后。回环测试的报价、供应商提交和新增费用均为零。

- [整页画布](native-01/01-long-scroll.jpg)
- [首屏及中英文字细节](native-01/02-editable-hero.jpg)
- [结构化回执](native-01/receipt.json)
- [Chromium 测试](native-01/browser.xml)

本原型验证已有画布原语能够承载同源照片和可编辑双语长页。技能自动编排、网页发布以及移动端响应式均超出本次验收范围。

## 复跑

需要干净的固定产品检出、已安装 Chromium/Playwright 的 QA Python、C 编译器和可写测试临时目录。第二个参数指向发布证据中的 `qa/1149-kurobrew-four-paid-74cbd378`，其中含已发布 PNG 与共用回环夹具。启动时清空继承环境并限制网络到回环地址。默认临时目录为 `/dev/shm`，也可用 `KURO_QA_TEMP` 指定。

```bash
KURO_QA_PYTHON=/path/to/qa/python \
bash ./run.sh /path/to/clean/ComfyArt \
  /path/to/review-assets/qa/1149-kurobrew-four-paid-74cbd378 \
  /path/to/new-results
```
