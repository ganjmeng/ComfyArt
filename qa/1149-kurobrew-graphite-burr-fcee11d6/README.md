# KuroBrew 石墨色双语长页原型 · 刀盘替换版

使用 `fcee11d6` 原生 Chromium 画布，将已有石墨色稿的磨豆机外壳细节换为新验收的磨豆机刀盘图，图注为「磨豆机刀盘细节 / Grinding burr detail」。画板尺寸和排版保留不变。其余三张图继续使用同一批已发布原件。回放从两个归档按路径读取 PNG，供应商未参与本次排版复核。

- [整页画布](native-01/01-long-scroll.jpg)
- [中英双语首屏](native-01/02-editable-hero.jpg)
- [新旧版式差值](layout-diff.json)
- [原生回执](native-01/receipt.json)
- [Chromium 测试记录](native-01/browser.xml)

回放复用石墨色稿的测试代码。两次重开验证 14 个可编辑文本对象和双语编辑，核对四个原件在画布上及重开后的 SHA-256 与像素。刀盘图为 1920×1920，SHA-256 为 `ecd2a2c97e3fffa97c0515f0f32bfdd3889bf4cc2a5699e716cd8589ac92a498`。供应商报价、提交、费用和外部调用均为 0。

本稿是使用共享工具的可编辑画布原型。技能自动编排、交互网页和移动端响应式均超出此次验收范围。

## 复跑

使用 `pin.json` 指定的干净产品检出、现成的 Chromium/Playwright QA Python、C 编译器及可写临时目录。脚本通过回环网络夹具隔离外部访问，默认使用 `/dev/shm`，并在运行目录用符号链接指向原件。

```bash
KURO_QA_PYTHON=/path/to/qa/python \
bash ./run.sh /path/to/clean/ComfyArt \
  /path/to/review-assets/qa/1149-kurobrew-four-paid-74cbd378 \
  /path/to/review-assets/qa/1149-kurobrew-burr-fcee11d6 \
  /path/to/new-results
```
