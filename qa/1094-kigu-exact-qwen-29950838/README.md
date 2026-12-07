# #22 KIGU 精确方图与独立标志复验

沿用原中文简报和冻结桌面原照，SHA-256 `8fbf521622f6e3fb8aca6bfaf406e5db555d99a87ae2c7583457cfa62a7319b1`。共享输出规则增加独立轮廓、外围留白和小尺寸清晰度要求。默认方图复用已通过模型接口尺寸能力检查的路径，明确 4:5 沿用现有比例路由。正式报价与实际请求均为一个 Qwen Image 2.0 Edit，`size=2048*2048`，仅引用一张原照。 [首次 Flare 实付对照与尺寸缺项](../1094-kigu-real-aeb91a66/README.md)

## 原件与视觉结论

一次原生 Start、一次源图上传和一个付费编辑任务。实际费用 **US$0.03**，本技能两次不同候选的真实支出合计 **US$0.1335**。原件与画布下载均为 **2048×2048 PNG**，逐字节同 SHA-256 `15b666cef76311b8cb49b958e7c85c6157e49b343c6d549a0c7fc4f7bb52c21a`。规划回复来自本机固定脚本。尺寸与无额外问询通过。

![同一原照、Lovart 实付图和 ComfyArt 精确方图，含小尺寸](review/real-logo-comparison.jpg)

两位独立审阅者确认四周留白和独立外轮廓改善，黑灰配色、窗框、桌角、笔筒及无字保留。128 px 下三个形状清晰。缩小到 64 px 时笔杆细节开始粘连，32 px 时窗框双线和笔筒底部间隙变弱。纸面仍有灰纹颗粒，笔筒保留了笔，右边多一块碎片。**纯白扁平及小尺寸视觉仍待签收。** [原生画布](paid/03-final-canvas.png) · [左和右像素统计](review/image-measurements.json)

## 冷启动、报价与回归

旧候选 (9a964de6) 在冷目录的报价阶段拒绝后仍尝试进入生成路径。供应商隔离守卫在上传前拦截，真实上传和生成均为零。新候选 `29950838` 在发送和报价入口均为空目录，先由应用获取模型能力，然后按 3 积分出原生确认卡。正式询价局点 Cancel，零上传、提交、账务增量。真实生成在单独的新报价使用匹配的确认与提示词哈希。缺失能力和会切换到别的结构模型的精确尺寸路由均有零提交测试。

原生冻结回放 4 项通过，独立定向单测 961 通过、1 跳过。本次同构建产物的共享组合定向 169 项通过。完整托管测试已启动。 [精确 47814708754](https://github.com/ganjmeng/ComfyArt/actions/runs/47814708754) · [同构建产物 47814709145](https://github.com/ganjmeng/ComfyArt/actions/runs/47814709145)

```bash
export KIGU_REVIEW_ARCHIVE=/path/to/review-assets
export KIGU_QWEN_PIN="$PWD/fixture/29950838-pin.json"
KIGU_TEST_PYTHON=/path/to/qa/python bash fixture/run.sh /path/to/clean/ComfyArt /path/to/new-evidence dry
```

默认干跑限定本机回环。需要现有 Chromium、Playwright 测试依赖、C 编译器和可写 `/dev/shm`。本档的 `dry/`、`quote/`、`paid/` 分别留存明确范围的回放、官方取消和实付结果，已移除钱包前后余额及认证字段。
