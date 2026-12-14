# #1137 北岸一号 · 主视角复验

[主干 2b7bcb1f](https://github.com/ganjmeng/ComfyArt/commit/2b7bcb1f11bd71d0cdc2a907563b0392013015a5) · [结果](receipt.json) · [原交付记录](../1137-delivered-pixels-e90f2433/REPORT.md)

## 同案双侧历史原件

| ComfyArt | Lovart |
|---|---|
| ![实付室内主视角](../pr1139-72c799d7/ws_3127fd6d26e5_0.png) | ![同案主视角](../../911/lovart-ai/interior-architectural-visualization/originals/turn2-01.png) |

共同初始委托为上海滨江独立住宅起居厅、落地窗黄昏江景。零参考，单张 16:9 主透视。两边都确认了人眼广角、暖橡木黄铜和黄昏。细项有差别，Lovart 明确 24 mm，ComfyArt 明确正对落地窗。没有重新生成。历史供应商提示词未留档。

## 两位独立 Astra 6.3 评审

按相反顺序查看去掉文件信息的等宽图，先 384 px 后 1280 px。两位评审使用共同简报，未告知来源。

| 展示顺序（揭盲后） | 384 px | 1280 px |
|---|---|---|
| ComfyArt → Lovart | ComfyArt | Lovart |
| Lovart → ComfyArt | Lovart | Lovart |

小图两人都选各自的第一张，不能据此判胜。大图均选 Lovart。书架、壁炉和相邻空间交代了房间进深，窗外偏冷的暮色也让木材、黄铜和石材更容易分辨。灯带较亮，前景空地偏多。

ComfyArt 的江景、落日倒影和织物更突出。机位偏近，左侧沙发被裁，右侧单椅与灯重叠，地标紧贴窗框。下一轮先保留江面反光和织物细节，后退机位展示两侧空间，控制室内橙色偏移，检查窗框与地标相切。大图审美未达标。

## 冷开和两条下载路径

通过本地回环夹具把历史实付 PNG 送入当前工作台。规划与供应商为回放，浏览器、项目读写和下载使用主干实现。项目保存后彻底关闭 Chromium，用新进程和空白浏览器上下文重开项目，后端未重启。

- 画布上的图层与素材标识恢复。放大查看 → 下载得到 2560×1440，SHA-256 与实付 PNG 完全一致，完成提示及工具回执也为该尺寸。
- 选中图层 → 导出 → 1× 得到 2048×1152，等于图层尺寸，重开前后文件逐字节一致。首次以原图尺寸断言 1× 导出失败。需要原始像素时使用上面的下载入口。

## 复跑

准备干净的 pin.json 对应主干检出，安装原夹具要求的依赖。在本目录执行下列命令，以独立目录扩展旧夹具，保留旧版测试。REPO 为主干检出绝对路径，OUT 为尚不存在的输出目录，允许本地回环通信。

```bash
mkdir fixture
cp ../1137-delivered-pixels-e90f2433/fixture/{run.sh,replay.py} fixture/
patch -d fixture -p1 <cold.patch
bash fixture/run.sh "$REPO" "$PWD/pin.json" "$PWD/../pr1139-72c799d7" "$OUT" budget
cmp "$OUT/original.png" ../pr1139-72c799d7/ws_3127fd6d26e5_0.png
cmp "$OUT/before.png" "$OUT/reopened.png"
```
