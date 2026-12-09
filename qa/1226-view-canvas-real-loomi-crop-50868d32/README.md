# Loomi Studio · 共享画板裁切预检

在真实 ComfyArt 画板上回放 #29 已归档的可编辑预览。底图来自 Lovart 历史 A/A 后的真实无字原件，另外创建三块原生文字。画板为 2560×1440。右侧实付方向板仍未选择，正式右侧终稿保持 HOLD。 [Lovart 原件与问答](https://github.com/ganjmeng/ComfyArt/tree/c16b4c56898fff161ef2c2657dd96c46656fdac5/911/lovart-ai/youtube-channel-banner) · [#1110 归档与阶段记录](https://github.com/ganjmeng/ComfyArt/pull/1110)

![同一原生画板的 1546×423 实际裁片与 320、390 像素实际预览](loomi-mcp-crop-comparison.png)

共享 MCP `view_canvas` 取半开框 `[507,508,2053,931)`。先拿未导出画板预览，再实际运行一次 `export_artboard` 得到 1× PNG 并解码。原尺寸预览与刚导出 PNG 的独立裁片 RGB 零差。320 与 390 两组与从刚导出 PNG 独立运行的 Chromium Canvas 裁切及重采样也 RGB 零差。 [机器回执](receipt.json) · [Chromium 结果](browser.xml)

| MCP max_px | 实际 PNG | SHA-256 |
| --- | --- | --- |
| 2048 | [1546×423](mcp-crop-1546.png) | `bdc342a642b65271d4f08eceea7eb4208c5cabddee6e90ab024295cb8e18bb35` |
| 320 | [320×88](mcp-crop-320.png) | `b3bedb26b551d7389bcae2a519cf711bdbacbe8bc093841853051e0bfa9c16e4` |
| 390 | [390×107](mcp-crop-390.png) | `5ceecf9c0f94571d151d9109182e1d7a27a735006572ef8e3ed3a9706f15ee5e` |

关闭页签并重开同一项目，三个实际预览 PNG 和各自回传尺寸、源裁切坐标、画布坐标逐件一致。首次预览前后的 `frame.meta.exported` 为空，正式 1× 导出后写入已有交付，重开后预览保留该记录。两组预览前后检查源图、三块文字和画板状态，且没有生成导出文件。唯一一次本机上传来自为对账而调用的真实 1× 导出。供对照的全画板 PNG 与既有可编辑证据逐字节相同，SHA-256 `b4235dc106a4c03e24e370c2011a94a0600b7f17ed239ccb679572172a7d758c`。供应商询价、上传、提交及新增支出全部为零。

这组固定裁切验证应用预览与导出一致性，实际 YouTube 平台端裁切和发布效果仍待验。整板裁片保留像素可供审图，文字完整性和平台签收仍依赖计划指定的检查。

## 回放

精确 checkout `50868d32de17530b821cf2dac807ae9d4c406276`，tree `d64c24f855504a009e6ad3ba62e58860d2ec4cf9`，dist `f83290a95efec776c36164756ddbe56f159d6006`。依赖已有 Chromium、Playwright、Pillow、pytest 与 C 编译器。启动器清空继承凭据，隔离临时 HOME 并限制到本机回环。使用原档案目录结构，夹具逐件校验源图和既有 PNG。

```bash
bash fixture/run.sh /path/to/ComfyArt /tmp/loomi-real-artboard-crop /workspace/scratch/comfyart-911-frozen-evidence
sha256sum -c SHA256SUMS
```
