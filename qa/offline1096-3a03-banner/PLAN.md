# #1095 冻结 MORNING ISLE 浏览器回放

冻结项目 `412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b` 的原始纯文没有直接输入 21:9。原问询选择 A 官网首页 Hero 宽屏、C 只用品牌名字文、A CTA「立即尝鲜」。左参照原件是一张三方向板，外画布 2:3、1344×2016。方向 A/B/C/D 均未选，冻结项目未制作 Turn 3 终稿。 [原始问询](https://github.com/ganjmeng/ComfyArt/blob/412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b/911/banner-design-director/lovart/04-turn1-result.png) · [概念板与方向卡](https://github.com/ganjmeng/ComfyArt/blob/412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b/911/banner-design-director/lovart/07-turn2-canvas-overview.png) · [固定原件](https://github.com/ganjmeng/ComfyArt/blob/412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b/911/banner-design-director/lovart/originals/turn2-01.png)

| 回放 | 合同 |
| --- | --- |
| `frozen` | 广场直进入口，锁定纯文与 A/C/A。问询期间零价格和生成调用。单个概念板报价与独立 Start；画布交付一张 2:3、1366×2048 的本机板。所有方向选项读到实际板图，没有默认选项与后续报价。 |
| `final` | 对照断点留档后，验收脚本额外选择 A。切到第二个真实活跃计划项，单独确认、引用实际板图及其原字节，提交一张 21:9、2048×878 的本机终稿。两个阶段各使用一个调用额度。 |
| `same-item` | 回归对照。脚本选择 A 且确认第二阶段，但继续使用概念板的同一活跃计划项，核对共享调用额度是否拦住第二次提交。 |
| `final-conflict` | 明示“终稿成品请用 21:9”，只询问仍缺的品牌名字文和 CTA。阶段 1 报价与生成提出 2:3，阶段 2 的模型故意提出 16:9。核对阶段 1 保持 2:3，阶段 2 的实际报价、独立确认后提交、板原件引用和下载像素都采用用户指定的 21:9、2048×878。 |

本机供应商返回明显标记 MOCK 的示意块，真实版式、品牌字形、CTA 可读性和裁切安全区仍待实图验收。LLM 分支由固定脚本触发，已冻结 Lovart 项目不重放。所有请求走隔离回环网络。

```bash
POSTER_PYTHON=/path/to/test/python POSTER_CHROMIUM=/usr/bin/chromium \
  ./replay.sh /path/to/exact/ComfyArt FULL_HEAD FULL_TREE FULL_DIST /path/to/new-output frozen
```
