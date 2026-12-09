# 野白电台 YEBAI LAB 三方向板原件对照

以 A「微线档案」、B「暗房田野」、C「田野笔记白」为行，Lovart 历史实图在左，ComfyArt 实付实图在右。两边历史会话均停在方向待选。图中 B 的标记仅指独立本机 QA 做的选案与理由回放，本对照只记录阶段一视觉。 [冻结简报 #1099](https://github.com/ganjmeng/ComfyArt/issues/1099) · [ComfyArt 实付三板与历史停点](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1100-yebai-grounded-b0d10906/README.md)

![A、B、C 三种方向的完整原件，Lovart 左列，ComfyArt 右列](yebai-abc-originals.jpg)

- **A 微线档案**　Lovart 以街拍人物、路线线稿和宽色样条分出清楚的层级。ComfyArt 把头像、地图和渠道样片并置，正面与侧面更易对照，样片和字标占比更大。横向色样变为较小的纵排圆点。
- **B 暗房田野**　两边都有夜蓝、琥珀灯光、胶片边框和中英字标。Lovart 以城市夜路主幅承接留白，并留有单独五色色条。ComfyArt 用数处近景和较大的双语字标，缩览时文案更突出。原始右板缺少独立色条。
- **C 田野笔记白**　Lovart 把白底、装备平铺、步道和纵排色卡分开，版面较疏。ComfyArt 用偏浅蓝的环境色、反复出现的人物与样片维系统一识别，排版较密，独立色值体系在整板缩览中难辨。

比较共用阶段与原简报。独立渠道素材、正式 Brand Kit 与后续视觉签收继续待验。本文件只交付静态对照，浏览器选案证据单独保存。

## 原件映射

每张图完整缩至 672 × 378，统一比例，所有标签均置于原图边界外。四周空白属于对照版面。脚本先读原始 PNG、核格式、物理尺寸和 SHA-256。 [Lovart 原件目录](https://github.com/ganjmeng/ComfyArt/tree/2f61ca49a12fbe2ed40e4f2eb34e2b23b043edef/911/creator-identity/lovart/originals) · [ComfyArt 实付原件目录](https://github.com/ganjmeng/ComfyArt/tree/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1100-yebai-grounded-b0d10906/live) · [六图 SHA 回执](receipt.json)

| 方向 | Lovart 2048 × 1152 | ComfyArt 2560 × 1440 |
| --- | --- | --- |
| A | `turn2-02.png` | `board-01.png` |
| B | `turn2-03.png` | `board-02.png` |
| C | `turn2-01.png` | `board-03.png` |

```bash
python -B build_contact_sheet.py --archive /workspace/scratch/comfyart-911-frozen-evidence --check
sha256sum -c SHA256SUMS
```
