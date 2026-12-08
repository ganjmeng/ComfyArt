# #25 野白电台 B/C 手机独立色板

B「暗房田野」和 C「田野笔记白」各增加一张 640×632 的原生伴随色板。保留既有方向板和实付 PNG，将同案五色按「色块、色名、色值」逐行排列。色板分别复用 B 的夜蓝与纸金、C 的纸白与海军蓝。手机单独打开色板时，缩到 320 px 仍可读完整色名和色值。整板缩览中的紧凑页脚字号维持现有大小。

| 视口 | 整板页脚等效字号 | 独立色板等效字号 | B 暗房田野 | C 田野笔记白 |
| --- | ---: | ---: | --- | --- |
| 390 px | 4.58 px | 20.59 px | ![B 方向板和独立色板，390 px](direction-b-390px.jpg) | ![C 方向板和独立色板，390 px](direction-c-390px.jpg) |
| 320 px | 3.70 px | 16.65 px | ![B 方向板和独立色板，320 px](direction-b-320px.jpg) | ![C 方向板和独立色板，320 px](direction-c-320px.jpg) |

四张 Chromium 截图均有完整的五个可读色名和五个十六进制色值，未发生横向溢出或裁字。实际字迹在 390 px 视口为 14–19 px，在 320 px 视口为 10–15 px。色板正文的对比度分别为 8.39:1 和 8.45:1。截图以同宽显示 1× 原生导出的整板和独立色板，上下留白来自截图容器。手机尺寸结论覆盖独立图稿浏览。手机画布选择和内置交互仍待验证。

Lovart 冻结同案的 B/C 方向板各保留五色色样。既有同案审图确认 ComfyArt 整板缩览的紧凑色值小于 Lovart 色样。此次按 A 案单独交付色板的方式补齐 B/C 的小屏使用场景。 [Lovart 同案原件](../1100-creator-identity-originals/README.md) · [三方向原生回放及并排真图](../1100-yebai-editable-abc-b0d10906/README.md)

## 原生与账务

- 用冻结的已通过项目快照在本地单独重开。三张实付原件通过只读归档路径回读。B/C 已有方向板前后导出的 SHA-256 一致。
- 通过共享画布命令创建两张小画板。每张有 5 色块、1 底色图形、11 个独立文字对象。标题经通用更新命令改写、保存、恢复。关页后重开，所有对象和两张 1× PNG 逐字节一致。 [B 原生导出](direction-b-companion.png) · [C 原生导出](direction-c-companion.png)
- 方向停点沿用上一轮原生回放的三个原件缩略图、零预选和禁用提交证据。本次在本地快照副本操作，零新方向选择、第二阶段报价、外部供应商请求和新增费用。 [既有方向卡](direction-stays-unselected.png) · [本次结构化回执](mobile-receipt.json) · [Chromium 回执](chromium.xml)
- 使用 b0d10906119358a977a044d1f130b6bfb05d8dcc 的 tree 和 dist。证据覆盖人工通过共享工具交付了伴随色板。Agent 默认自动交付、整体方向审美签收和后续头像、横幅、封面各自仍需核验。 [Draft #1100](https://github.com/ganjmeng/ComfyArt/pull/1100)

## 重跑

`fixture/seed/` 包含先前通过的项目快照和方向卡回执，其 SHA-256 在测试内锁定。使用现有原件归档、既有 Creator 回放与可编辑色板夹具。空环境和连接防护把测试锁定在回环地址。

```bash
YEBAI_EDITABLE_FIXTURE=/path/to/editable-palette-fixture \
YEBAI_EDITABLE_SEED="$PWD/fixture/seed" \
YEBAI_QUOTE_FIXTURE=/path/to/quote-fixture \
bash fixture/run.sh /path/to/creator-replay /path/to/pinned/ComfyArt \
  /path/to/corrected-paid-originals fixture/layout.json /tmp/yebai-mobile-palette
```
