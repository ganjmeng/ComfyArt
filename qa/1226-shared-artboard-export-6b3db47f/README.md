# #1226 · SONA 外部 Skill 的原生 1× 交付

在 Chromium 技能库导入两个同名外部 ZIP。选择第二份后，Composer 传递该 Skill 的真实 ID。本机脚本化模型经通用 Agent 循环读取其 `SKILL.md` 和 `mosaic.json`，调用共享 `get_canvas → create_frame → place_image → export_artboard → focus`。使用同案归档实付原图，以原始像素范围 `[96,400,800,1056)` 创建 220×205 的可编辑裁片。测试没有外部模型请求或供应商重做。

![Composer 经公开画布工具完成同案裁切与导出](composer-delivery.jpg)

| 实际回放 | 首次 MCP 下载 | 首次工具栏 PNG 1× | 重开后 MCP 下载 | 重开后工具栏 PNG 1× |
| --- | --- | --- | --- | --- |
| Chromium 01 | 220×205 | 220×205 | 220×205 | 220×205 |
| Chromium 02 | 220×205 | 220×205 | 220×205 | 220×205 |

八份实际下载全部逐字节一致，也匹配上轮锁定的原生渲染 PNG。SHA-256 为 `39d024c1a7458b5dcfe0674dc0bd0e402d73dcfefbdca6787ea1ab7de3f08877`。工具栏实际选择 PNG、1×、背景关闭。每次 MCP 返回同一画板 ID、宽高、PNG 格式、文件 SHA 和本机 `/api/view` 链接，测试从该链接读取并解码文件。

![应用画板工具栏选定 PNG 1×，关闭背景后执行下载](toolbar-png-1x.jpg)

每轮首次保存和重新导出后都重新打开项目，核对 `frame.meta.exported`、链接可读性、裁片坐标和源资产。原图 SHA-256 始终为 `fe91c4b178b5fa6b65c9255c31f88a395794338819a0ec4fff5d751e5007c58f`。该回放在本机文件存储交付 PNG，供应商询价、上传、提交和新增费用均为零。[交付 PNG](sona-export-220x205.png) · [两轮逐文件 SHA、实际导出结果和本机计时](receipt.json)

![第二次重开后，原生子图保持已裁切和可编辑](native-composer-crop.jpg)

产品候选 `6ec7847141434157e695f83ef6a3499e85e8bb1d`，树 `c0637fd5f95463de761749dd67c6919272d579be`，dist 树 `c7a39b9c4fd499ae46f86c6a9ba21cbec3f531da`。[原始实付文件](https://github.com/ganjmeng/ComfyArt/blob/8b1cf3634bc8228bee4312074e9c79f11aa767f0/qa/1109-sona-native-b53bd57/paid/supplier-benefits.png) · [第一轮 Chromium](run-01-chromium.xml) · [第二轮 Chromium](run-02-chromium.xml)

```bash
SONA_EXPECTED_HEAD=6ec7847141434157e695f83ef6a3499e85e8bb1d \
SONA_EXPECTED_DIST=c7a39b9c4fd499ae46f86c6a9ba21cbec3f531da \
  bash ./fixture/replay.sh /path/to/exact/ComfyArt /tmp/sona-artboard-export /path/to/supplier-benefits.png
python3 fixture/review_crops.py /tmp/sona-artboard-export /tmp/sona-artboard-review
```

运行器使用项目 Python 测试依赖、Playwright、系统 Chromium 和回环网络。用 `SONA_PYTHON` 或 `SONA_EXTRA_PYTHONPATH` 指定本机依赖位置。

[最终候选复验和回执](final/README.md)

[导出意图修正后同一成品树的精确复验](intent-final/README.md)

[最终精确候选截图、双语及同案复跑](scale-final/README.md)
