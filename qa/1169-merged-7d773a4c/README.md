# #1154 与 #1169 合成版本验证

从 b6d34074 的工作树开始，#1154 可直接合入，重建的 dist 与原 PR 完全相同。加入 #1169 时遇到 13 个 [冲突路径](1169/conflicts.paths)，全部位于 dist。从合并后的源码重新编译，树与 12 月 9 日预演逐项一致。两个步骤均通过 TypeScript 和 Vite 构建。

[原 #1154 应用测试](1154/unit.junit.xml)有 20 项，[浏览器](1154/browser/browser.junit.xml)有 2 项。随后在组合应用中检查终态超时提示及任务编号，覆盖约 US$0.04 和 US$0 两个模拟值。无实际计费。[组合超时截图](1169/browser/timeout-0.039.png) · [零元截图](1169/browser/timeout-0.png)

加入 [横版测试](test.patch)后，最终源码树为 `f5096f21ae5232794e32792efdb21bef90e2f82c`，应用和 dist 均未修改。精确版本测试包含 24 项单元、2 项超时、6 项放大面板，详见 [JUnit](1169/final/browser.junit.xml)。另有带额外截图语句的早期浏览器回放，测试结果有重叠。

| 面板 | 原图 512 × 512 | 原图 1024 × 768 |
| --- | --- | --- |
| 2K | [2048 × 2048](1169/final/2k-512x512-wire.json) | [2048 × 1536](1169/final/2k-1024x768-wire.json) |
| 4K | [4096 × 4096](1169/final/4k-512x512-wire.json) | [4096 × 3072](1169/final/4k-1024x768-wire.json) |
| 8K | [8192 × 8192](1169/final/8k-512x512-wire.json) | [8192 × 6144](1169/final/8k-1024x768-wire.json) |

![横版原图选择 4K](1169/final/upscale-4k-landscape-zh-light.png)

所有请求均通过生产界面发往本机 WaveSpeed 模拟服务，使用每档对应的 target_resolution，且无 target_megapixels。表中尺寸来自面板选择。实际供应商出图尺寸待单独核验。离线运行 `python verify.py` 可复查五份测试结果与请求字段。此次测试未运行完整 Gate。
