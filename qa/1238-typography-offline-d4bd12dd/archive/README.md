# SONA 原生文字局改回放

复用真实模型交付的 1280×720 画板。浏览器加载冻结的原生图层，卷入同一原图后，先验证原稿 PNG 与初次交付逐字节一致。真实模型读取文字层，再用共享 `style_text` 修改 11 层字号，沿用全部文字层 ID、原有按钮形状和照片。右侧 460,800 个 RGBA 像素零变化，重开后的工具栏 PNG 与导出同字节；收尾为 `done`。

模型成本 US$0.020116896，媒体 0。卖点与主购买按钮墨高增加，三组导航间距和次按钮折行仍待精修。这个案例验证了本轮字号、原层和产品保护条件。

在 Linux 使用准备好的 ComfyArt 测试环境和系统 Chromium。将本文件夹保存完整，另下载 [共享画布夹具](https://github.com/ganjmeng/ComfyArt/tree/fcbff63e47592136ec62957f972059f3b20f7c14/qa/1226-sona-same-source-editable-and-gradient/replay)，并在本地提供冻结原商品 PNG 和私有 WaveSpeed 绑定。

```bash
export SONA_EXPECTED_HEAD=28dc4f02eb4cde87925dacbfc3609e86831b6ab7
export SONA_REVISION_BASELINE="$PWD/baseline"
export SONA_TEST_FIXTURE=/path/to/shared-replay
bash run.sh /path/to/ComfyArt /path/to/output /path/to/private-binding.env /path/to/supplier-anchor.png
```

费用、修改区域、重开和原生文字核验见 [收据](receipt.json)，对比取双方实际输出以 640px 原尺寸展示。
