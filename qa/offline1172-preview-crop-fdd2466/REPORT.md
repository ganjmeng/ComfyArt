# #1171 历史九宫格裁切的离线回归

候选 `fdd246688c11061c9ccd3099b4c63adc61f59517` 将历史 WaveSpeed 合成耳机九宫格的原始 PNG 放入测试夹具。Git blob `5aaa51147f57bd12e9a350fdd9657088c98b5d75`，SHA-256 `bbfb2c13705ea811eee65d15e6cf9b64bb23bef731a471891c36d15cadac9115`，大小 2,375,268 字节，RGB 1440×2560。回归在读取夹具后会核对原始字节哈希。 [固定归档原图](https://github.com/ganjmeng/ComfyArt/blob/ffc403b0d47530f2d42f6bfd845c7e9890bca8ae/911/wavespeed/20261117-5cf1a349-preview-hold/preview-9x16.png)

主干 `9db9275` 在该裁切套件通过 28 项，历史原图用例因原本的机器绝对路径不存在而跳过。候选在同一工作环境通过裁切与多角度流程共 85 项，历史原图已实际执行。现有合成变体照常覆盖线条倾斜、编号和低置信度拒绝。 [基线日志](baseline.log) · [候选日志](candidate.log)

生产裁切代码检测出的分隔线为 x `[500.1, 958.2]` 和 y `[860.5, 1702.1]`。前三个单元格去掉编号后分别为 469×822、440×822 和 457×822。重放产物的包围框、编号抹除区域和 PNG 哈希已单独记录。对照图按展示比例缩放。本轮费用为零。 [实际几何与哈希](geometry.json) · [证据回放日志](evidence.log)

![历史九宫格与生产裁切对照](crop-comparison.png)
