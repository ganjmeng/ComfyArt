# KuroBrew 冷重开后沿用所选刀盘

本机使用相同外部 ZIP、历史实付原图、操作者真实点选和同一条明确继续指令回放。操作者提交 B「Exposed burr」及 A/B 各自理由，关闭第一套 Chromium 进程，再从新进程打开原项目与历史聊天。脚本 Planner 刻意不从用户继续指令、图片预览、保存问答的 URL 或第一次运行的变量推断所选图。只有第二条实际 `TurnRequest.history` 中入选项的 `image_shape_id` 可以作为所选素材的来源。

复用的真实原件含 A、B 刀盘候选和三张其他配图。照片磁盘位置、任务、尺寸和摘要由夹具锁定。B 的原件为 1920×1920 PNG，SHA-256 `ecd2a2c97e3fffa97c0515f0f32bfdd3889bf4cc2a5699e716cd8589ac92a498`。普通画布预览由应用自动附上，历史已存媒体也可正常保留。决策查询只读取 `choices[]` 中的 ID，未从公开历史传新的媒体引用、URL 或审批信息。

## 复跑

需要 Linux Chromium、Playwright、现成的 ComfyArt 测试 Python、C 编译器及原件归档。脚本从 Git 精确对象提取代码与 dist，浏览器和应用均限制 loopback，临时数据存于 `/dev/shm`。用新路径作为输出目录。

```bash
bash fixture/run.sh /path/to/new-baseline /path/to/product/.git /path/to/review-assets absent \
  71c3a061f1344e4110355b38df0807856865094a \
  30bdea58385f5dac8c2b9e54072a0bdaa0fb669d \
  0cb30f9ce364457fe2019ba1dfae84ec100d6083

bash fixture/run.sh /path/to/new-candidate /path/to/product/.git /path/to/review-assets present \
  3ebc0e9101fc45d6ef566407f94cf4dbdd914d2b \
  d630bb24caaace85be3a99b15e8061617b97819b \
  0cb30f9ce364457fe2019ba1dfae84ec100d6083
```

[四图归档](https://github.com/ganjmeng/ComfyArt/tree/9406f447812f1f0cb03c2d38925de81d777a47bf/qa/1149-kurobrew-four-paid-74cbd378/paid) · [历史刀盘原件](https://github.com/ganjmeng/ComfyArt/tree/3b0fcc33e7039971dc9c496a7374ead6e5cf6382/qa/1149-kurobrew-burr-fcee11d6/paid)

回放范围是冷重开后的普通 Planner 上下文、通用 `place_html` 和真实应用 Preview。独立输入替换负例另行取证。Lovart 历史只确认到 Code ready，本机回执用于回归核对。

## 精确回执

| 版本 | 第二轮实际历史 | 冷重开交付 |
|---|---|---|
| 71c3a061 | B 的选择、A/B 标签和理由均保留，两个选项均无 `image_shape_id` | 脚本停在缺少画布身份，未调用交付工具，画布无 HTML |
| 3ebc0e91 | 仅所选 B 有 `image_shape_id`，与独立核对的 B 画布对象一致 | 实际 `get_canvas` → `place_html` → `focus`。320px 和 390px 的 Preview 无横向溢出，双语和锚点可操作，四张图均与原件逐字节吻合 |

两次 JUnit 各通过一条预期断言。基线的通过表示成功重现缺口。两个版本各有一条原已持久化的历史媒体引用，未因评审增加引用。新增供应商报价、素材上传、任务及费用均为零。

[基线回执](baseline/receipt.json) · [修复回执](candidate/receipt.json) · [便携 HTML](candidate/preview-portable.html)

| 冷重开选择与基线停点 | 修复后实际 Preview |
|---|---|
| ![历史选中 B 及原始理由](baseline/review-reopened.jpg) ![基线因无图源身份停止](baseline/no-selected-source.jpg) | ![390px 原生预览里的刀盘 B](candidate/preview-390-english.jpg) ![320px 原生预览里的刀盘 B](candidate/preview-320-english.jpg) |
