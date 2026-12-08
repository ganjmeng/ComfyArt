# #1122 星穹剑姬角色近景开屏试排

同案比较固定 A 星辉圣殿·白金紫、1080×1920 竖屏以及两行中文。左为已归档 Lovart 实付开屏。右侧完整基线与近景共用同一张 HiDream 实付底图。独立的透明全身立绘原件仍留在项目画布。此次只调整开屏构图，新供应商调用 0，新增费用 US$0。[Lovart 开屏原件](https://github.com/ganjmeng/ComfyArt/blob/7f4d6a897846ec62f4e9ca5d675b8b8a728b3477/911/lovart-ai/game-art/originals/turn2-03.png) · [HiDream 底图与完整基线](https://github.com/ganjmeng/ComfyArt/tree/abf74c8af745ce896c04a3c17102b1352f918d00/qa/1122-real-hidream-splash-8a63b236) · [透明全身立绘原件](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1122-xingqiong-real-alpha-3052e0ff/supplier-original.png)

![三张真实开屏各自缩为 390 像素宽](character-first-splash-comparison.jpg)

| 开屏指标 | Lovart 实付开屏 | ComfyArt 完整基线 | ComfyArt 近景试排 |
| --- | --- | --- | --- |
| 390 px 宽投影眼距 | 19.70 px | 12.72 px | 19.57 px |
| 双眼中点纵坐标，1080×1920 | 646 px | 870 px | 646.15 px |
| 双颊 Y′ 中值／P90，8 位编码 | 214.72／227.37 | 203.08／211.45 | 202.51／210.59 |
| 剑、靴和角色 | 左上剑光贴边，鞋尖在下框外，保留持剑角度和大部分腿部 | 原剑尖、持剑护手和两只靴尖在框内 | 头、护手和持剑姿势在框内，原剑尖和两只靴尖出画 |
| 圣殿和画面层次 | 高挑金白拱廊、浅亮中心及前景道具形成纵深 | 保留原片高拱、两侧廊柱、台阶和前景地面 | 保留中部拱廊、廊柱及下方台阶；上部穹顶、部分侧拱、近景地面出画 |
| 文案层级 | 彩光、金边与装饰衬托大标题，副题较小并有装饰点 | 标题和副题两层可编辑，390 px 宽投影墨迹高 42.25／15.53 px | 两层原文字体、尺寸、位置及投影墨迹高均与完整基线相同 |

近景对原始 1088×1920 付费图选 `[208,450,910,1698)`，保留源面积 41.94%，将 702×1248 等比放大到 1080×1920。按手工标注的近似轴，近景保留约 74% 的原剑身长度，剑身从左边缘进入。固定右上、左中、左下三个输出窗口的 Y′ 中值随取景由 14.94／24.65／9.67 变为 21.94／54.66／31.24。双颊采样映射到同一源区域，文本区之外没有新增绘制或调色。右侧近景达到了左右角色尺度接近的试排目标，人物面部受光、金白紫比例、原画笔触与标题品牌化仍有可见差距。Lovart 实付开屏的鞋尖也在下框外。独立全身透明锚点的完整性继续验收。[手工量测和亮度区域](splash-character-geometry.json)

![真实付费底图上的近景取景框与原剑靴坐标](paid-source-crop-boundary.jpg)

![Chromium 真实画布重开、两层中文和近景画板](native-character-crop-reopened.jpg)

## 重开、可撤和 1× 下载

三次隔离 Chromium 回放均在正常 Composer 上传两张原件，用确定性本地规划驱动共享建框、移动和加字工具。近景通过原生图像裁切记录复用同一个 asset id。回放用共享画布工具切换原图、近景和两层文字的可见度，验证保存前后可重新显示两种布局。完整原生渲染始终恢复为 `1529a2c140feb533e2d7bd761b1000d793bddd14674a9f86d52d53a817a5b5d9`；显式 1× 近景渲染三次均为 `ed33cb0761477da1f439eff7a02600d93614d0482939b0075f401ce8bfdf21ad`。原件重新读取、两行中文及可编辑图层属性复验一致。此夹具核实际画布和导出，保留本地规划步骤的确定性，画面来自原付费素材。

| 正常浏览器回放 | 用户点 1× 后 PNG | 下载 SHA-256 | 回执 |
| --- | --- | --- | --- |
| 历史 `8a63b236`，dist `f7b7ee9c` | 2160×3840 | `66550a736555c5f5558183bf129143bfda3c74c48b37c276213f20abb82fb1bf` | [JSON](receipts/8a63.json) · [JUnit](receipts/8a63.xml) |
| 当前 #1122 Draft `eadf276e`，相同 dist | 2160×3840 | `66550a736555c5f5558183bf129143bfda3c74c48b37c276213f20abb82fb1bf` | [JSON](receipts/eadf.json) · [JUnit](receipts/eadf.xml) |
| 独立共享树 `cab4557f`，dist `bfb5aa1f` | 1080×1920 | `ed33cb0761477da1f439eff7a02600d93614d0482939b0075f401ce8bfdf21ad` | [JSON](receipts/cab.json) · [JUnit](receipts/cab.xml) |

`eadf276e` 的旧工具栏省略了渲染像素比参数，PNG 实际为 2×，显式画布渲染仍可验证规格像素。独立共享树 1× 下载与画布逐字节相同。该盘对开始语句使用同动作的纯排版措辞；旧字面在共享树会命中一张生成图的完成检查。此处仅证明共享树导出行为，#1122 原 Draft 仍是原头，#1212 的比例修复 Draft `ac1b75cc` 仍待合入。横幅、正式审美签收和左右光色差距仍待核验。[当前开屏 PR](https://github.com/ganjmeng/ComfyArt/pull/1122) · [共享导出比例 PR](https://github.com/ganjmeng/ComfyArt/pull/1212)

## 复跑

使用包含项目测试依赖、Chromium、C 编译器及 Noto CJK 字体的 Linux。下载本文首段的原件各保留准确字节。共享/旧树选任一已列路径 `COMFYART_REPO`，保证干净和精确提交。夹具启动前清空运行环境，用本地端点、系统网络保护与浏览器路由阻止外部生成。输出目录须新建，命令会用 `/dev/shm` 存放短期 Chromium 工作文件。

```bash
export COMFYART_REPO=/path/to/ComfyArt
export COMFYART_TEST_PYTHON=/path/to/test-env/bin/python
export SPLASH_LAYOUT_ALPHA=/path/to/alpha/supplier-original.png
export SPLASH_LAYOUT_BACKGROUND=/path/to/hidream/supplier-original.png
export SPLASH_LAYOUT_OUT=/tmp/ca-character-splash-run
bash fixture/run.sh
"$COMFYART_TEST_PYTHON" measure_character.py /path/to/turn2-03.png \
  "$SPLASH_LAYOUT_BACKGROUND" "$SPLASH_LAYOUT_OUT/splash-existing-baseline.png" \
  "$SPLASH_LAYOUT_OUT/splash-character-crop-1x.png" "$SPLASH_LAYOUT_OUT/receipt.json" \
  /tmp/ca-character-splash-geometry
sha256sum -c SHA256SUMS
```


## #1122 接入共享导出的同案组合验证

在实际 Draft `eadf276e` 的源码上应用 #1212 的导出源补丁，得到本地候选 `43aa9b61`，前端树 `bf2b3f46`。原样使用同一份近景夹具，标题输入和要求与 Draft 运行一致。两次各通过 13 项（包含 Chromium 开屏回放和导出定向）。工具栏 1× 真下载均为 1080×1920，下载与显式画布渲染同字节，SHA-256 `ed33cb07…`，文件中的真图和文本层保持原样。正式 Draft 仍显示旧 2× 行为，组合源码、构建和回执已保存，等待相关 PR 汇合。
[组合源码与原始对象](joined-export/README.md) · [原生回放一](joined-export/run-01/receipt.json) · [原生回放二](joined-export/run-02/receipt.json)
