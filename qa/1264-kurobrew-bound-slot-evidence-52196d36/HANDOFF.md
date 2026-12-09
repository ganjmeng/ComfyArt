# #1264 原生复跑状态

3ebc 精确基线已有实际 Chromium 1 项回执。评审历史恢复选定 B，网页却加载已淘汰的 A，应用报告完成。[基线](baseline-3ebc/wrong-a/receipt.json)

前置精确 `ea7ecbf81e120b03e37a4c225772ccb4c359aae4` 的三个拒绝场景均有实际结果。错 A、缺槽和缺绑定都产生结构化工具错误，浏览器网页命令为零，画布和持久化无网页，规划器伪造的完成句未显示或保存。此版本的通用失败卡仍显示不适用的旧结果计数。[错 A](candidate-ea7ecbf8-01/wrong-a/receipt.json) · [缺槽](candidate-ea7ecbf8-01/missing-slot/receipt.json) · [缺绑定](candidate-ea7ecbf8-01/missing-binding/receipt.json)

同一前置候选的 B 正控实际预览在初开与冷重开的 320／390 px 均解码为实付 B，原生下载、预览与项目保存 HTML 同 SHA。脚本禁用的 `srcdoc` 在点击 `#grinder` 后离开原文档，已有真实反例。[B 正控](candidate-ea7ecbf8-b-03/correct-b/receipt.json) · [B 原生截图](candidate-ea7ecbf8-b-03/correct-b/cold-preview-390.jpg)

最终 `52196d3606c44238b7650645c5bca3287d44de55` 的浏览器执行申请未执行。执行环境的自动审批提示使用量已满，且明确此结果属于审批服务未能完成评审。最终证据输出目录不存在。以下命令保留精确源码锁，供该执行环境恢复审批后复跑。

```bash
KURO_EXPECT_REVIEW_COPY=1 \
KURO_HEAD=52196d3606c44238b7650645c5bca3287d44de55 \
KURO_TREE=778a0dd848233429dee9f35b3c889bcbb95a920d \
KURO_DIST=9f5322997ba1e1f1740f3cbd1484df12908a0a82 \
  bash fixture/run.sh /path/to/new-output /workspace/scratch/comfyart-1264-reviewed-slot-exact/objects.git \
  /workspace/scratch/comfyart-911-frozen-evidence
```

最终夹具还会核对真实失败卡正文、持久化成功卡正文和显式选择原件回执。初开与冷重开验证 Blob 保持原文档的 `#grinder` 导航、只允许同源的无脚本沙盒，以及导航后仍可见的 B 原件。实际回放仅使用本机回环模型和已归档原件，已执行场景供应商费用为零。
