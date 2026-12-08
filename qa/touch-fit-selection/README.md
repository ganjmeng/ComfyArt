# #911 手机缩放菜单适应选中

缩放菜单加入「适应选中」。触控点选图层后，可以让该画板完整居中显示。菜单沿用 Shift+2 使用的画布操作、已有文案和可执行条件。零选中时，该入口可见且禁用。百分比预设继续按视口中心缩放。

| 视口 | 主线旧菜单 | 候选菜单与选中结果 |
| --- | --- | --- |
| 320 px | ![320 px 野白 B 选中时的主线菜单](before/b-320-selected-menu.jpg) | ![320 px 野白 B 候选的适应选中入口](after/b-320-selected-menu.jpg) ![320 px 野白 B 通过触控适应选中](after/b-320-focused.jpg) |
| 390 px | ![390 px 野白 C 选中时的主线菜单](before/c-390-selected-menu.jpg) | ![390 px 野白 C 候选的适应选中入口](after/c-390-selected-menu.jpg) ![390 px 野白 C 通过触控适应选中](after/c-390-focused.jpg) |

![320 px 没有选中图层时，适应选中禁用](after/b-320-zero.jpg)

在 B、C 两个方向和 320、390 px 两种视口交叉实测。主线四个规格都找不到入口。候选四种组合都通过触控启用，最终画板显示宽度为 230.4、280.8 px，内容完整居中。空选中尝试点按时相机坐标、选中项与菜单状态一致。解除选中后恢复禁用。 [主线浏览器回执](before/browser.xml) · [候选浏览器回执](after/browser.xml) · [候选结构化回执](after/receipt.json)

本轮复用三张归档实付原件和已验证色板。B/C 对应的原画板导出 SHA 与归档回放一致。每个规格使用一个前台触控浏览器上下文。无新增方向选择、外部供应商请求、报价或费用。此处验证的是触控定位入口，色板原生全屏、PNG 导出倍率与整板手机页脚有各自的证据。 [同案原生手机证据](../1100-yebai-native-mobile-b0d10906/README.md)

- 主线 `9db927553255a86a232e4efd698da977db7cac9e`，tree `6c5662f159610ab2b9987ed839bb383d95eea6c5`，dist `74d0b8fd4e5b19d719248280999ebab5097191b7`。
- 本地候选 `bacdfb86f78634d35a1defadcb943c8a8fb809f2`，tree `e316b529a811a57c76a2710e676b7c01effc9cce`，dist `4e03ee31b87ae2dfe0d2c595e892bd1c768a1948`。生产构建和第二次重建逐文件一致，画布可见性和视口的 10 项邻接回归通过。手写改动只在共享 `src/ui/Zoom.tsx`。 [最小源码改动](shared-zoom-source.patch)

## 重跑

沿用野白项目快照、现有 Creator 夹具及同案归档实付图。命令在回环网络使用对应 revision 的生产 dist。主线预期用例红，候选预期全绿。

```bash
YEBAI_NATIVE_FIXTURE=/path/to/native-mobile-fixture \
YEBAI_MOBILE_FIXTURE=/path/to/mobile-palette-fixture \
YEBAI_EDITABLE_FIXTURE=/path/to/editable-palette-fixture \
YEBAI_EDITABLE_SEED=/path/to/mobile-palette-fixture/seed \
YEBAI_QUOTE_FIXTURE=/path/to/quote-fixture \
bash fixture/run.sh /path/to/creator-replay /path/to/pinned/ComfyArt \
  /path/to/corrected-paid-originals /path/to/palette/layout.json /tmp/yebai-touch-fit
```
