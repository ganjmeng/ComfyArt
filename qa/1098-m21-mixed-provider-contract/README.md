# #1098 · M21 三输入计费合同核对

同一冻结 M21 已有 ComfyArt 真实成片。唯一已核验的付费范围是一个源视频、一次任务、5 秒、1:1、静音。Lovart 可见计划另列主、辅两张内置风格图，仍停在 264 积分继续确认。因此双风格图和双侧成片审美仍待验证。三个媒体输入对应一次生成，画面比例为 1:1。 [ComfyArt 真实回执](https://github.com/ganjmeng/ComfyArt/blob/9149809c0ba3c013da72c72e50f5ea7aa7a1f684/qa/1098-m21-real-animation-5072e1d7/receipt.json)

## 已核实的官方短价范围

历史官方价格 API 使用与冻结源 SHA 一致的公开 M21，负载为一条 `reference_videos`、零张 `reference_images`、720p、5 秒、1:1、`generate_audio:false`，返回 US$0.99。正式单源运行在确认后，携实际已上传源视频重新询价仍为 US$0.99。供应商上传一次，任务 `4512a0f3eade49648dbb3f5af9be1618` 实扣一次 US$0.99。成片实际为 960×960、30 fps、恰好 5 秒、零音轨。原始视频与原生画布回放资产 SHA-256 一致。 [单视频实付回执](https://github.com/ganjmeng/ComfyArt/blob/9149809c0ba3c013da72c72e50f5ea7aa7a1f684/qa/1098-m21-real-animation-5072e1d7/receipt.json)

## 供应商资料和项目注册逐段核对

| 路线 | 三输入能力 | 五秒计费依据与结论 |
| --- | --- | --- |
| Wan 3.0 R2V | 参数与请求 schema 允许视频数组和最多 10 张图，以 `Video 1`、`Image 1`、`Image 2` 指定角色，支持 720p、5 秒、1:1 和 `generate_audio:false`。 | 公开计费列参考视频时长向上取整加输出秒数，每秒标价 US$0.10，页面显示价 US$0.09。M21 容器 5.056 秒，视频轨 5.041667 秒，各自向上取整均为 6。加输出 5 秒是 11 秒，公式值 US$1.10 和 US$0.99。文档未举视频加两图的计价例，也未明确混合参考图是否另计。混合价和工作流上限保持空。 [参数 §Parameters 和 §Request Schema，计费 §Pricing](https://wavespeed.ai/docs/docs-api/alibaba/wan-3.0/reference-to-video.md) |
| Seedance 2.5 R2V | 接受带序的 `@Image 1`、`@Image 2` 和源视频，具备 720p、5 秒、1:1 和 `generate_audio:false`。当前共享 `reference_to_video` 模型表没有该 SKU。 | 公开视频输入计费按归一视频秒数加输出秒数。输入最低秒数为 5×2/3 向上取整得到 4，M21 取 6。用带视频的 720p 费率 US$0.22 或显示价 US$0.198 得 US$2.42 或 US$2.178。项目现有单独的 T2V SKU 不能给 R2V 提供运行依据。 [R2V 参数、计费与例题](https://wavespeed.ai/docs/docs-api/bytedance/seedance-2.5/reference-to-video.md) · [有视频输入费率表](https://wavespeed.ai/docs/docs-api/bytedance/seedance-2.5/text-to-video.md) |
| Kling O3 Standard R2V | 允许单个 `video` 及同时最多四张 `images`，可指定 `<<<video_1>>>`、`<<<image_1>>>`、`<<<image_2>>>`，可设 5 秒与 1:1。必须同时传 `sound:false` 和 `keep_original_sound:false`。请求未暴露精确分辨率档。 | 公开价表明确最后一行适用于任何带参考视频的请求，已允许带视频与两图的请求因此落在 US$0.126/输出秒这一行，5 秒公开价 US$0.63。现有共享选择器只接受原生 `generate_audio`，故此 SKU 当前不能进入明确静音的正式路径。通用底层构建器离线已生成正确字段。账户实际价格、输出尺寸及轨道仍待验证。 [参数及声音说明、价表和 schema](https://wavespeed.ai/docs/docs-api/kwaivgi/kling-video-o3-std/reference-to-video.md) |
| MiniMax H3 R2V | 视频、图片、5 秒和 1:1 可表达。 | 文档未提供明确的原生禁声开关。 [官方参数](https://wavespeed.ai/docs/docs-api/wavespeed-ai/minimax-h3/reference-to-video.md) |
| Veo 3.1 Fast R2V | 参考限图片，公开输出固定 8 秒，可选比例缺少 1:1。 | 无法满足本题固定比较范围。 [官方参数](https://wavespeed.ai/docs/docs-api/google/veo3.1-fast/reference-to-video.md) |

官方询价资料要求任务提交时重新探测实际媒体并计价。Seedance 文档价、Kling 文档价和 Wan 公式值均不记作带双图的账户短价或扣费。 [官方 Price Calculator](https://wavespeed.ai/docs/pricing-api.md)

## 共享候选的最小接口

优先沿用 `api/reference_video.py` 的可信来源、`RelayClaim` 与 `api/wavespeed.py` 的最终负载重新询价。供应商能力声明角色字段、数量上限、分辨率能力和需要设置为 false 的静音字段。计费配置声明适用模式、媒体集合、公开费率与来源。建议将有活动依据的上限定义为 `ReferenceVideoPriceCap`，内含计费模式、金额、覆盖的角色数量、模型及供应商价表版本，保留现有已验证 Wan 单源模式。Kling 的具备源视频模式按输出秒数计费，Wan 核准的单源模式按输入加输出秒数计费。金额比较使用十进制或整数微美元。

报价绑定模型、同一源视频、同一对已授权图片及主辅顺序、格式、5 秒、比例和音频。复用现有报价 canonical key 和已确认单次中继。确认前本地读取来源并计算上限，取消时零供应商上传。确认后以实际上传响应构建一次负载，用同一份负载做确切询价和提交。价格缺失、超过已确认金额、来源/顺序改变、静音字段缺失、规格改变或重用确认均拒绝生成。领取供应商任务 ID 后按原任务恢复查询。复用已有单源和未声明能力的路由行为。需要固定 720p 或像素尺寸时，只有声明了对应档位的路由能入选。

最小回归覆盖原生引用顺序与互换、缺任意媒体、三输入单任务、两种音频字段映射、报价前无媒体上传、实际负载与询价一致、未知价或超限时零任务、同一确认仅消费一次，以及历史单视频 US$1.10 上限、US$0.99 真实短价的旧路径。Kling 固定 720p 的使用仍欠能力依据。正式 Wan 双图路径保留当前拒绝规则，直到有覆盖混合媒体的价格依据。当前提交没有接入新路由。

## 离线回放

冻结的精确候选 `04bfb86f4f0fe1c1bc99165ebdd3dabf50a78043` 上，分别通过三项文档/现行代码校验和三项精确 M21 原件角色校验。新校验覆盖现行路由选择、Wan 双图上限为空、角色顺序改变报价签名，以及 Kling 供应商负载的两类媒体和双静音字段。较早的精确原件校验包含可信来源、原件 SHA、同路由顺序及上传前拒绝；使用两张原创几何图作为顺序控制。本轮调用供应商账户定价、上传和生成均为零。 [冻结合同](CONTRACT.json) · [离线运行器](run.sh) · [JUnit](result-01/capability.xml) · [原件角色校验](../1098-mixed-reference-capability/REPORT.md)
