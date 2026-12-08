# #36 Loomi · 可编辑 CTA 和手机留白

使用同一实付无字底图与已有透明贴片，沿用右侧 16 px、下方 20% 的固定模拟遮挡。保留实付源文件和旧版画面的字节记录。这次只在独立原生项目试排；实际播放器布局、整套发布和实付背景尺寸仍待验。 [#1114](https://github.com/ganjmeng/ComfyArt/issues/1114) · [#1120](https://github.com/ganjmeng/ComfyArt/pull/1120)

![320 px 旧版、可编辑大字 CTA 和同带底贴备选](loomi-cta-scale-comparison.jpg)

## CTA 主案

两种屏宽共同满足的下方区间约为原生画板 y=1520–1639，右栏较严的一端从 x≈1094 开始。原价章从同一张 1024×2048 侧贴裁出上部，保留「双11」「到手价」及原位置。用原生圆角金边牌与单一可编辑层写「进直播间看」，牌放在 `(697,1525,372,88)`。画面仍只出现一次 CTA。原全尺寸侧贴原件留在项目，撤回新增层可逐字节恢复既有画面。

| 模拟视图 | CTA 墨迹高度 | CTA 距固定右栏 | CTA 距下方遮罩 | 被遮 CTA 墨迹 |
| --- | ---: | ---: | ---: | ---: |
| 320 px | 9→14 px | 1→21 px | 23→12 px | 0→0 |
| 390 px | 12→18 px | 4→29 px | 27→14 px | 0→0 |

改动只在原侧贴槽位和新 CTA 牌。衣服与印花保护框、顶贴、底贴文案、上部价章像素逐一核对，均无变化。正文更醒目，右留白变宽；下方留白因为大字而收紧。当前主案继续保留较大、较低的保障底贴，该贴在测试遮挡中仍不可见。 [主案机器回执](native-02/receipt.json)

![项目重开后的原生 CTA 主案](reopened-primary-cta.jpg)

## 底贴备选

在同一 CTA 主案上，把原「七天无理由退换」RGBA 贴片整体等比缩放，放到左侧 `(55,1470,588,196)`。透明边落在衣服保护框范围内，实际可见像素在衣服下方，原商品和胸前印花仍为零像素变化。该备选的 CTA 和上方价章与主案逐像素相同，CTA 文字仍大于底贴。旧底贴在 320/390 px 分别有 388/671 个字芯像素被盖，新布局均为零。底贴墨迹高度从 18/22 px 降至 11/13 px。 [底贴备选回执](footer-option-01/receipt.json) · [备选重开画布](reopened-footer-alternative.jpg)

两次独立 Chromium 主案回放的 1152×2048 PNG 相同，重开、界面 1× 下载同 SHA-256 `99fa057453d1e8278307b673646a00a6348bbded6779ea3a9bd44c78a6a2d1ed`。底贴备选两次实际重开下载均为 SHA-256 `99daec8ff0f8eceb6a182bc2352b2dcc6211fce0d9c3be638823041e007fdda7`，恢复底贴也能获得原主案字节。上轮 `118b0517…` 基线从同一背景和贴片重建，两案均无新报价、供应商任务或费用。Lovart 同阶段实付侧贴仍保留较重的活动名与到手价层级。完成独立贴片后的 Lovart 合成场景原件仍缺。 [同阶段原件与差异](https://github.com/ganjmeng/ComfyArt/tree/66ad98cd146895de84516efa2422a7ad5703ec7b/qa/1120-loomi-stage-side-audit)

## 复跑

使用 `cab4557f` 精确应用检出与内置前端 `bfb5aa1f`，以及系统 Chromium、编译器、Python 测试依赖和 Noto Sans CJK。测试进程只允许本机回环。可通过 `LOOMI_QA_PYTHON` 与 `LOOMI_QA_PYTHONPATH` 指定依赖。完整 PNG 由夹具重新导出。 [真实无字底图原件](https://github.com/ganjmeng/ComfyArt/blob/e11e619274d9a1f4cead27b69474380785af5a72/qa/1120-text-free-background-real-fe603918/supplier-original.png) · [三个冻结透明贴片](https://github.com/ganjmeng/ComfyArt/tree/c8d7bc6e8ff20db7e742b4c16f9f7750fa091ba5/qa/1120-loomi-mobile-edge/inputs) · [原角落版及复跑](https://github.com/ganjmeng/ComfyArt/tree/d749a40846c345b6153e08740bdc3378cbc35ceb/qa/1120-loomi-corner-cta-cab4557f)

```bash
repo=/path/to/cab4557f/ComfyArt
background=/records/qa/1120-text-free-background-real-fe603918/supplier-original.png
stickers=/records/qa/1120-loomi-mobile-edge/inputs
bash run.sh "$repo" "$background" "$stickers" /tmp/loomi-expanded-cta
LOOMI_FOOTER_OPTION=1 bash run.sh "$repo" "$background" "$stickers" /tmp/loomi-expanded-footer
python3 -B compare_corner.py /tmp/loomi-expanded-cta /tmp/loomi-cta-scale-comparison.jpg \
  --footer /tmp/loomi-expanded-footer
```
