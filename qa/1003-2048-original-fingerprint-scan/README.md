# #1 耳机三张历史 2048² 原件指纹追查

按 660c4026 原回执的三枚供应商 SHA-256，在本机已归档素材、项目资产副本与共享产物三类目录查找。按文件 inode 去重，读图像尺寸后计算 2048×2048 候选的原字节摘要。扫描 50,243 个媒体文件，其中 364 张为可读的 2048² 候选，三枚摘要匹配均为零。有 714 份媒体的图像头无法按当前读取规则识别。整个检查使用已有文件。 [机器回执](ordered-local-scan.json) · [历史官方 GET 记录及三枚原件摘要](https://github.com/ganjmeng/ComfyArt/blob/a4c9a06f4c29357c2ab6440134affadef8cfbd9a/qa/1003-multi-angle-historical-stages/provider-read.json)

现存 1024² 评审板抽图只覆盖限定阶段审图。三份独立原件和全尺寸同字节回放仍缺档。供应商新增 US$0。 [现有原边对照](https://github.com/ganjmeng/ComfyArt/pull/1003)

```bash
python3 -B find_originals.py /path/to/archived-media /path/to/project-assets /path/to/shared-media
```
