# #27 棚拍默认选向与服装原图验证

冻结简报为「用这件衣服做电商详情页的棚拍上身图，3:4竖版。不要加任何文字。」Lovart 第一张问卡依次选 A/A/A「女模特」「皇家蓝高饱和纯色」「亚洲人」，第二张问卡选 A「暖米色色纸背景＋侧身站姿」。Lovart 用 17 积分交付一张 1536×2048 原件。历史 ComfyArt C 案例选浅米色无缝背景、四分之三侧身并单手轻拉下摆。此处回放 Lovart 实答的 A。 [Lovart 原问卡和已提交答复](https://github.com/ganjmeng/ComfyArt/tree/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/studio-model/qa) · [历史 C 案例](https://github.com/ganjmeng/ComfyArt/blob/91c7fb6fd16ba73cd12e373293746a97919e31f2/qa/1107-option-c-c2c0217/REPORT.md)

| 固定原件 | 尺寸 | SHA-256 |
| --- | --- | --- |
| [上传服装](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/studio-model/input/garment-input.png) | 960×970 | `fc5b929f447fd698f7496913d63a37ce614589888d50186fd3d410bfcc181165` |
| [Lovart 实付成片](https://raw.githubusercontent.com/ganjmeng/ComfyArt/87857c351484948b416bcd086e6eee0d84d38226/911/lovart-ai/studio-model/result-original.png) | 1536×2048 | `9510e99f23b97a174abf53bc464950856e782f07ad4483f3c8ceb910319e5a3b` |

Lovart 成片从头顶裁到大腿上部，人物微侧身，暖米色色纸和柔和方向光保留布料明暗。待审真图逐项核对皇家蓝饱和度、落肩宽松廓形、圆领、胸前蓝白横向印花的位置和比例，另查画面无新增文字或水印。发型、裤装与具体手势留给同方向创作。实际像素宽高另行登记。

## 原生 Chromium 对照

| 用例 | #1107 正式 Draft `c2c0217` | 共享来源候选 `dac5b42e` |
| --- | --- | --- |
| 同源 A/A/A → A，确认 | 一张报价卡、一次确认、一次上传、一个 3:4／2K 编辑，落一张替身图。 | 一张报价卡、一次确认，确认后有同参数价格复核，浏览器前后两次认证同一来源。一次上传、一个 3:4／2K 编辑，落一张同字节替身图。 |
| 同源 A/A/A → A，取消 | 通过。零上传、零生成。 | 通过。零上传、零生成。 |
| 无服装图 | 出现报价，夹具取消。零上传、零生成。 | 报价前拦截，零上传、零生成。 |
| 已上传但报价漏引用 | 出现报价，夹具取消。零上传、零生成。 | 报价前拦截，零上传、零生成。 |
| 报价提交有效但未选中的另一图片 | 出现报价，夹具取消。零上传、零生成。 | 报价前拦截，零上传、零生成。 |

| 零预选第一张问卡 | 独立选向卡 | 一次确认后的画布 |
| --- | --- | --- |
| ![三道题均零预选](screens/guarded-intake.png) | ![暖米色色纸背景与侧身站姿](screens/guarded-direction.png) | ![原衣和一张标记 LOOPBACK FIXTURE 的替身](screens/guarded-single-placement.png) |

| 正式 Draft 漏引用时出现报价 | 共享候选在报价前拒绝 | 正常报价取消 |
| --- | --- | --- |
| ![正式 Draft 在遗漏引用后仍显示确认费用](screens/exact-omitted-reference-quote.png) | ![共享来源校验拦截遗漏引用](screens/guarded-omitted-reference-refusal.png) | ![取消后只保留上传原衣](screens/guarded-cancel.png) |

完整画布截图裁去 42 像素的导航栏。报价卡为原生回环截图，显示测试积分。两版正常用例的占位 PNG 均为 1536×2048，SHA-256 为 `c159b6937fa46202ac8c6775e73c0d51a95b0789890de5a31c0feb9a08978a92`。十个用例均无外部请求和真实支出。真实 A 方向成品与当前发布签收仍待验。 [十条结构化回执](receipt.json) · [单张同源报价截图](screens/guarded-one-quote.png)

共享候选使用通用 `ImageSourcePolicy`、发送时的鉴权原件记录，以及浏览器 `verify_approved_image_source` 命令。正式 Draft 与 `a66ac34`、`ede0824` 的前端缺少该命令。共享候选的五个用例统一使用配套打包树 `7e250aee`。

## 复跑

```bash
STUDIO_QA_PYTHON=/path/to/python \
bash fixture/run.sh /path/to/ComfyArt /path/to/garment-input.png /path/to/fresh-output with-garment
```

模式包括 `with-garment`、`cancel`、`missing-garment`、`omitted-reference` 和 `different-reference`。默认固定正式 Draft 源树及前端；在 `dac5b42e` 检出上运行时将 `STUDIO_CANDIDATE_PINS` 指到 [共享候选固定配置](fixture/pins-authenticated-source-dac5b42e.json)。需要 Python 测试依赖、系统 Chromium 和 C 编译器。夹具拒绝脏工作树，网络只允许本机回环。 [冻结简报与问答](fixture/frozen-brief.json) · [原生测试](fixture/replay.py) · [文件清单](SHA256SUMS)
