# #1154 WaveSpeed 终态扣费提示接入当前主干

候选 `d734580458747bfc02253facc65b2feb16bedcb3` 的父提交分别为原候选 `a394b01` 和已合入共享报价的主干 `9db9275`。冲突限于生成的前端包，从合并后的源码重新构建。共享审批、用量和重复提交保护由主干保留。

构建和 257 项定向通过。打包后归档的 148 个文件与构建产物逐字节一致，12 个入口和 16 个 JS/CSS 引用可解析。Chromium 通过正常路由打开该候选的已提交包，终态显示可能扣费约 US$0.04 和任务编号 `task2`。本地模拟编辑提交一次。真实供应商调用和费用为零。

![可能扣费提示及模拟任务编号](d734580-timeout-billing-toast.png)

[257 项日志](offline-suite.log) · [打包审计](package-audit.json) · [浏览器断言](d734580-timeout-billing-toast.json) · [此前同 brief 修复前后对照](https://github.com/ganjmeng/ComfyArt/blob/e2d3c069e28b5b14feab177fea40d1b04d7ccd2d/qa/offline-ws-timeout-f7639f2/REPORT.md)
