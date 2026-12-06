# #1134 同 Lovart 答项的 AURA·K 自检

候选 e493c1180cee1ced4ad69bb0a8bfa89abde20f71，源码树 96022449fc49bb37d0110bcc9f6120f0fe8f195a，dist 树 fae6fa0916eb446d2f0a700996c68e1d59e00cae。真实 Chromium 使用合成媒体，费用为零。

同 brief 和四个 Lovart 实际选项回放。压力用例的模型仍提出三张 3:4，用户实际只确认一张 16:9。修复前自检误报缺两张并追加一个模型回合。修复后一次模拟提交、单张 2048×1152 落图，自检 1/1、缺 0，运行结束。 [修复前截图](before-d146-canvas.png) · [修复后截图](mock-canvas.png) · [问卡](question.png) · [报价](quote.png)

浅克隆打包校验 75 项通过、供应商设置 29 项通过、Chromium 压力用例 1 项通过。真实封面画质、账务和正式签署待验。 [标准 Actions](https://github.com/ganjmeng/ComfyArt/actions/runs/47590013383/job/145893937144)
