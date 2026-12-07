# #23 局部修瓶标 · 原件回放与内向羽化验证

候选 `a2f90b669d8188898140be9bc0967149b469a2b2`。两次 Chromium 原生回放均使用同一张源图、同一张浏览器蒙版和同一个供应商裁剪原件。环境没有供应商凭据，网络仅限本机替身，没有新任务费用或远端修改。

| 项目 | SHA-256 |
|---|---|
| 1568×2352 付费源图 | `c51e2ce90d90c065a903c735b5c92f742b8524532fdc8c63720dc242fe815781` |
| 2160×3840 供应商裁剪原件 | `bc465a221435ae4f23490157d73ab96f96adbc2ea655b659f6d149518b717edd` |
| 已验证原生蒙版 | `d778a288800d195a30d23b49e41119618cf09f4572707ec51190a75e1a8c733e` |
| 原始付费回贴以及精确回放结果 | `df0070925f0af39fd4eb1c3ed3403fa271ea40a76a0b3f81ec54b3d972f5179b` |
| 使用半径 2 的离线原生回放 | `4c3a6e472b17dfb64e24e830c96e4b8daaa8a7771a915c60e67108c00cbd7ee2` |

精确回放逐字节复现付费回贴。第二次回放只在本机合成步骤用共享 `feather_mask` 的补集转成内向羽化，不修改产品源码。半径 2 相比付费回贴改变 15,192 个像素，变化全部留在原始蒙版内，包括已批准的 3 像素光栅容差。若忽略已批准容差，半径 2 在几何多边形外有 1,402 个变化像素，原始付费回贴为 2,398。两者在容差外均为零。

同一原始蒙版与同一批纯纸边界样本的亮度跨边 p90 如下。半径 2 下可检测深蓝墨色区域的像素与付费回贴相同，但 A/C 的相邻抗锯齿像素有 38/5 处变化。半径 4 下 A/C 的深蓝墨色像素分别有 58/6 处变化。墨色统计由颜色阈值辅助，结合图像检查使用。

| 减弱方案 | A | B | C |
|---|---:|---:|---:|
| 付费硬回贴 | 20.22 | 6.61 | 31.64 |
| 内向半径 2 | 4.96 | 2.96 | 8.56 |
| 内向半径 3 | 3.86 | 2.93 | 6.00 |
| 内向半径 4 | 3.53 | 2.86 | 4.79 |

**视觉仍待通过。** 半径 2 降低了硬边跳变，800 像素长边和三处 2× 裁切仍能辨出纸色补片。半径 4 达到辅助数值目标，C 在 2× 下依然能看到亮色矩形，同时墨色像素开始变化。纸色差在区域内部仍然存在。

[逐字节回放](exact-native/replay-evidence.json) · [半径 2 原生回放](inward-r2-native/replay-evidence.json) · [边界数据](radius-sweep/reviewer-boundary.json) · [空间审计](radius-sweep/spatial-audit.json) · [全板 800px 对照](radius-sweep/review-r2/boards-long-edge-800.jpg) · [A 2×](radius-sweep/review-r2/label-A-2x.jpg) · [B 2×](radius-sweep/review-r2/label-B-2x.jpg) · [C 2×](radius-sweep/review-r2/label-C-2x.jpg)

## 原生回测

```bash
repo=/workspace/scratch/comfyart-1096-one-job-dry/heartbeat/ComfyArt
./run.sh "$repo" /path/to/new-exact-replay 0
./run.sh "$repo" /path/to/new-inward-r2-replay 2
```

`test_probe_radius.py` 使用同一源图、裁剪和蒙版进行离线半径比较。正反向证据和所有截图单独保存，原付费文件仍由先前回执引用。
