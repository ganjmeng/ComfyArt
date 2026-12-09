# 野白电台 B 方向的原生可编辑竖封

实际 Chromium QA 通过。测试依据为已经归档的 QA B 选择和实付 B 原件，接续发生在独立试排项目。正式 Stage 2 保持 HOLD。受测 head `e5e048f5a00d1706808d911a8cd6ef5919e13156`，tree `3bf6f963ab18d139c43a1a24c3002b0aa46af0f7`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。

![左与中为同阶段的 Lovart B 和 ComfyArt B 方向板；右为本地可编辑 QA 竖封](same-stage-b-and-qa-cover.jpg)

两张 16:9 的 B 原件都使用蓝黑夜色、琥珀路灯和中英字标。Lovart 用全幅人像和下排样片组织画面。ComfyArt 以多段近景凸显同一虚拟人物。本案竖封裁取实付 ComfyArt B 左下无字人像，中文主标、英文辅标、栏目名和标题各自可编辑，也保留了六个独立形状和同源可编辑图片。两边真实归档都停在首阶段方向待选。右列为 QA 续作的竖封试排。三张实付原件的尺寸、原图链接与 SHA 单独索引，测试冷重开后逐字节核对 ComfyArt 三张原件。[原件索引](originals-index.json)

## 原生画布与结果

初版与细修使用相同位置、肖像与内容。细修仅将英文辅标改成现有无衬线，增大到 62 px，向下移动琥珀分隔线。390 px 预览的英文可见墨高达到 12 px，中文标与横线净距由 2 增到 5 px。1× 全图逐像素检查确认两个顶部编辑区域之外 RGBA 零差异。[初版 390 px](initial/mobile-390.png) · [细修 390 px](refined/mobile-390.png) · [像素范围与标准](refined/pixel-protection.json)

![初版的实际 Chromium 画布](initial/canvas.jpg)

![细修的实际 Chromium 画布](refined/canvas.jpg)

细修的 1536×2048 原生 `export_artboard` 与冷重开后实际画板工具栏 1× 下载同字节，SHA-256 `ca482af292805fd57f5305959a0730b2c44e9092ea227a33042fee896d2c32b9`。保留一份 PNG 和冷下载摘要。此次没有供应商价格查询、上传或任务，真实支出 US$0。[1× PNG](refined/cover-1x.png) · [冷重开工具栏](refined/cold-toolbar.jpg) · [验收回执](refined/cover-receipt.json) · [JUnit](refined/browser.xml)

## 历史接续边界

#1100 在 `331059cb` 上已有 QA 选 B、只引用 B 的 1536×2048 报价及取消回放。#1245 另有外部 ZIP 的选弃理由及重开回放。将 #1100 的早期 intake 夹具单独移植到 `e5e048f5` 后，该候选采用旧技能合同，夹具也没有请求强制确认。回环报价的三个模拟任务合计 US$0.12，低于此配置默认 US$0.50 确认线。实测两张原生 intake 答卡之后，确认卡和 Start 均为 0 次，记录 3 个本机模拟任务，外部供应商请求和真实费用均为零。启用 #1100 强制确认的版本继续沿用原验收记录。当前竖封的回放从已确认摘要的归档 B 和独立项目开始。 [#1100 B 选择与取消](history/qa-b-choice-331059cb.json) · [#1245 外部 ZIP](https://github.com/ganjmeng/ComfyArt/pull/1245) · [移植记录](history/history-counterexample.json)

## 复跑

测试需要当前 Cloud QA venv、Chromium、可本地读取 e5 固定版本 Git 对象的 ComfyArt checkout 和原件索引中的 PNG，按原文件名保存。所有连接被限制在 localhost。第三个位置参数用未创建的新输出路径。

```bash
YEBAI_LOVART_B=/path/to/turn2-03.png YEBAI_TEST_FILE=test_cover_from_archive.py \
  bash fixture/run-exact.sh /path/to/ComfyArt /path/to/archived-paid-boards /tmp/yebai-cover-refined
```

初版再设 `YEBAI_COVER_LAYOUT` 为 `fixture/initial/cover_layout.json` 的绝对路径并使用不同输出路径。两轮完整原生回放后可以对真实输出运行 `python3 fixture/check_pixels.py /tmp/yebai-cover-initial /tmp/yebai-cover-refined /tmp/yebai-cover-pixel-report`。
