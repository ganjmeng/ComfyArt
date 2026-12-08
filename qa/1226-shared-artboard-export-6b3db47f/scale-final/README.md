# #1226 · 最终候选的原生画板交付

组合源码 `5688c56103d6388a81ae0fdb6419568218dfa175`，树 `e35d0b5eaf8aba0170a58c98fe07ea36bc63201c`，成品树 `c7a39b9c4fd499ae46f86c6a9ba21cbec3f531da`。独立 Draft 238 项、组合 274 项定向回归通过。

再次用同名外部 ZIP 从实际 Composer 走裁切和导出。重开前后 Agent 回执和工具栏四份实际 PNG 均为 220×205，同冻结 SHA `39d024c1a7458b5dcfe0674dc0bd0e402d73dcfefbdca6787ea1ab7de3f08877`。[配对下载回执](receipt.json) · [Chromium](chromium.xml) · [交付 PNG](../sona-export-220x205.png)

普通 Composer 分别用中英文请求导出选中的已有画板，两次在浏览器通过交付自检，原图、裁切图层、项目、页面和选中状态均保留。实际下载的两份 PNG 同 SHA。两类复跑使用归档实付原图和本机脚本化模型，供应商询价、上传、提交和新增费用为 0。

![中文 Composer 选中并导出原生画板](ordinary/zh-composer-export.jpg)

![英文 Composer 选中并导出原生画板](ordinary/en-composer-export.jpg)

[双语回执](ordinary/receipt.json) · [普通 Composer Chromium 2/2](ordinary/chromium.xml) · [归档实付原图](https://github.com/ganjmeng/ComfyArt/blob/8b1cf3634bc8228bee4312074e9c79f11aa767f0/qa/1109-sona-native-b53bd57/paid/supplier-benefits.png)

```bash
SONA_EXPECTED_HEAD=5688c56103d6388a81ae0fdb6419568218dfa175 \
SONA_EXPECTED_DIST=c7a39b9c4fd499ae46f86c6a9ba21cbec3f531da \
  bash ./ordinary/fixture/replay.sh /path/to/exact/ComfyArt /tmp/sona-ordinary-export /path/to/supplier-benefits.png
```

使用项目 Python 测试依赖、Playwright 和系统 Chromium。用 `SONA_PYTHON` 或 `SONA_EXTRA_PYTHONPATH` 指定环境依赖。
