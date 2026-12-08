# #25 野白电台 B/C 原生手机画板

在具备触控、移动视口的 Chromium 上打开已归档项目。两套独立色板通过共享画布工具恢复为原生图层。触控打开图层面板、点选 B 或 C 色板、关闭面板，再由该选中画板的工具栏进入「全屏播放」。320 px 和 390 px 均有完整五种色块、中文色名和十六进制色值。色板文字在全屏上分别约 18.00 CSS px、21.94 CSS px。

| 视口 | B 暗房田野 | C 田野笔记白 |
| --- | --- | --- |
| 320 px | ![原生全屏 B 色板，320px](b-320-fullscreen.jpg) | ![原生全屏 C 色板，320px](c-320-fullscreen.jpg) |
| 390 px | ![原生全屏 B 色板，390px](b-390-fullscreen.jpg) | ![原生全屏 C 色板，390px](c-390-fullscreen.jpg) |

「图层」可选中画板。历史快照打开后显示 5% 画布总览，点选的独立色板宽 32 CSS px。选择「缩放至 50%」采用视口中心，四个规格中选中画板均移出屏幕。现有快捷键 Shift+2 按选中画板定位，320 px 与 390 px 下分别完整居中显示 230.4 px 和 280.8 px。触控缩放菜单缺少「适应选中」入口。整板 320 px 紧凑页脚和原生触控文字编辑仍待核验。 [同案的 Lovart 方向板对比](../1100-yebai-editable-abc-b0d10906/README.md) · [先前的独立色板手机预览](../1100-yebai-mobile-palette-b0d10906/README.md)

| B 画板在 320 px 选中 | 触控绝对 50% | 键盘 Shift+2 适应选中 |
| --- | --- | --- |
| ![图层选中后仍保持5%总览](b-320-after-layer.jpg) | ![按视口中心放大后选中画板移出](b-320-after-zoom.jpg) | ![键盘适应选中后画板完整居中](b-320-keyboard-fit.jpg) |

## 原件与下载

- 「全屏播放」的面板只有上一张、下一张、退出。测试检查前台标签的设备像素密度为 1，四次均实际进入浏览器全屏，并在退出时回到同一组选中图层。全屏内部图像为 2560×2528，按手机宽度完整呈现。 [全屏组件](https://github.com/ganjmeng/ComfyArt/blob/b0d10906119358a977a044d1f130b6bfb05d8dcc/src/ui/Slideshow.tsx#L29)
- 退出全屏后，触控工具栏「导出画板」→「导出选项」→「倍率 1x」→「导出」。640×632 的 PNG 画板浏览器实际下载 1280×1264，像素逐一等于同画布的 2× 像素密度参考图。导出调用通过 scale 传入倍率，tldraw 5.5.2 默认 pixelRatio 为 2。精确像素交付仍需核定倍率文案或像素密度。 [画板工具栏](https://github.com/ganjmeng/ComfyArt/blob/b0d10906119358a977a044d1f130b6bfb05d8dcc/src/ui/FrameToolbar.tsx#L262) · [倍率控件](https://github.com/ganjmeng/ComfyArt/blob/b0d10906119358a977a044d1f130b6bfb05d8dcc/src/ui/ExportDialog.tsx#L85) · [B 触控下载](b-320-touch-export.png) · [C 触控下载](c-320-touch-export.png)

![320 px 导出选项，PNG 与倍率 1x 已选中](b-320-scale-options.jpg)

- B/C 两张方向板的画布导出 SHA 与同案历史导出相同。原始三张实付图入场前逐一验证归档 SHA。测试在本地项目副本操作。零新方向选择、第二阶段报价、外部供应商调用和费用。
- 固定回放 b0d10906119358a977a044d1f130b6bfb05d8dcc / tree 6ed6747749979bc55aad8dd145c932d0a3d63340 / dist 6ff1e99614677786a2638de4f9c19b5ac4ffb541。四个规格均由同一原生触控用例覆盖。 [结构化回执](receipt.json) · [Chromium 回执](chromium.xml) · [Draft #1100](https://github.com/ganjmeng/ComfyArt/pull/1100)

## 重跑

沿用上一轮[可移动浏览的原生色板夹具](../1100-yebai-mobile-palette-b0d10906/README.md)及其固定项目快照。浏览器和下载仅走本地回环。用例通过触控触发实际按钮，读取画板对象、屏幕坐标和内容用于验证。

```bash
YEBAI_MOBILE_FIXTURE=/path/to/mobile-palette-fixture \
YEBAI_EDITABLE_FIXTURE=/path/to/editable-palette-fixture \
YEBAI_EDITABLE_SEED=/path/to/mobile-palette-fixture/seed \
YEBAI_QUOTE_FIXTURE=/path/to/quote-fixture \
bash fixture/run.sh /path/to/creator-replay /path/to/pinned/ComfyArt \
  /path/to/corrected-paid-originals /path/to/palette/layout.json /tmp/yebai-native-mobile
```
