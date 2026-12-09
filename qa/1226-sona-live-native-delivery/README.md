# SONA 外部 Skill 实际组稿验收

同一商品原图 SHA-256 `9082bcb67f4eff8013b7a491264b9df22e692d5003c0779616a78b2f754df3b5`。同一份外部 ZIP 和中英简报，导入普通 Composer，真实 WaveSpeed DeepSeek 给方向并消费原生选择卡的 B 回执。模型接收文字和画布结构，商品 PNG 留在本地。布局、文字、工具调用与修错均由真实模型决定。

- 基线 `402ac604` 已做出可编辑 1280×720 PNG，19 个文字层，摘要 `b93ced4e`。重开后 PNG 同字节。首张有效导出后，旧收尾继续发模型请求并创建了第二个画板，记录内没有完结。
- 候选 `0208a2f8` 做出 1280×720、17 个文字层的 PNG，摘要 `73dbbe39`。收尾记录通过，画布仅一个交付画板，重开后工具栏 PNG 与首次 MCP 导出同字节。保留原商品图，媒体任务零。此案例 20 次语言模型响应共 US$0.046378164。
- 640 审图仍有小字与完整 CTA 层次问题。右侧商品图完整，可见高度占 34.3%；硬边是独立照片区，图片顶部内部四像素亮度变化最大 1.79 级，未复现旧软边暗带。与 Lovart 并排图按同一输出尺寸审阅。

使用相应干净的候选 checkout、系统 Chromium、仓库测试环境与 [共享原生画布回放夹具](https://github.com/ganjmeng/ComfyArt/tree/fcbff63e47592136ec62957f972059f3b20f7c14/qa/1226-sona-same-source-editable-and-gradient/replay)。绑定文件只在本地读取。

```bash
export SONA_EXPECTED_HEAD=0208a2f8d8123c429d0d5e2f7f440a358e68d15a
export SONA_TEST_FIXTURE=/path/to/shared-replay
export SONA_SKILL_ZIP="$PWD/editable-hero-directions.zip"
bash run.sh /path/to/ComfyArt /path/to/output /path/to/private-binding.env /path/to/supplier-anchor.png
```

保存真实模型语言账、提交和选择事件、原生工具调用、产物及重开导出。用 `python review_visual.py /path/to/output` 检查冻结文案、商品的裁切、文字区相交和图顶局部亮度。要复跑旧基线请用 `SONA_REQUIRE_DONE=0`，收尾仍单独核验。[脱敏收据](receipt.json)
