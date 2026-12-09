# MCoT 原生交付正式门禁回执

每条门禁核对实际源码、Git 树和 `dist` 后，在独立离线环境运行仓库原版 Gate。验收分支只负责触发验证，候选源码由各运行的 pins 固定。

| 验收 | 精确候选 | 单测通过 | 端到端通过 | Node 通过 | 结论 |
| --- | --- | ---: | ---: | ---: | --- |
| #1228 初次组合 | `0acd0fe0` | 6,981 | 220 | 470 | 一项 locale 哈希断言失败 |
| #1228 文字层组合补齐 locale 校验 | `e689cd26` | 6,982 | 220 | 470 | 通过 |
| #1258 / #1259 原生 PNG 交付范围 | `244d7fea` | 7,003 | 219 | 470 | 通过 |

两条通过运行各跳过 26 项单测，TypeScript 检查与构建均通过。#1228 第一次组合的英文和中文提示键遗漏在独立语言字典校验的精确允许列表中。`e689cd26` 只增加该键的校验配置，保留历史语言摘要与现有中英文逐字断言。相对第一次组合，前端构建树未变。

[第一次 #1228 门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/48282690794) · [修复后的 #1228 门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/48285717415) · [#1259 门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/48285635945)

[初次红证据](initial-red/) · [补丁和定向回放](locale-fix/) · [原生交付检查通过记录](export-intent-green/) · [文字层组合通过记录](text-batch-green/)
