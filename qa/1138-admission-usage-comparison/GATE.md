# 桐灯窄候选的门禁与原生用量验收

仅合入共享用量改动的 `ee2e26e15d2fa593bb6a7c3ee9dbb6d267ee723f` 使用前端树 `3259d5a6b25cfadc54d7632549410a2459cc5aee`。原版托管门禁退出 0，UNIT 6,729 通过、26 跳过，串行补项 48 通过，E2E 218/218，Node 463。 [精确门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47705800003/job/146259948637) · [作业归档](https://github.com/ganjmeng/ComfyArt/actions/runs/47705800003/artifacts/16012205435)

原生桐灯精确回放使用同一真实归档，仍观测到四行用量和零条供应商关联。加入共享准入的 `e7f39279` 在相同前端、输入和执行顺序下通过，Usage 只显示两条供应商记录。此用例保留两组浏览器证据作为发布核对。 [红绿回放](REPORT.md) · [共享准入草稿](https://github.com/ganjmeng/ComfyArt/pull/1189)
