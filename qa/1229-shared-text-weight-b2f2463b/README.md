# MCoT #1226 · 共享文字字重

PR #1229 的 `b2f2463b` 直接读取共享工具列表和 `add_text` 请求。实际创建的图层字重为省略 400、显式 700 和 575。0、1001、小数、字符串和 null 都返回参数说明，零新图层。项目重开保留原生文字，Chromium 的 computed fontWeight 为 700。两次独立 Chromium 回执同字节，34 项受影响单测与标准 CI 通过。

![原生项目重开后的三条可编辑文字](reopened-text-weights.jpg)

组合 `c51f9153` 在原生 SONA 规格板以工具直接设置 700，得到 `a5dd4ba91c3fd9d2a464a35aa1e5d1d0df1800bd684a0b33ce9681d611625f60`。与 6367 原生工具栏选择 Bold 的实下结果逐字节一致，覆盖更新、自动保存、重开及正常下载。实付图片原件 SHA 不变。两个 QA 场景均为零供应商操作。

[实付 SONA 修改范围、前后图和回执](https://github.com/ganjmeng/ComfyArt/issues/1226#issuecomment-7525295104) · [标准 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/48119978188) · [PR #1229](https://github.com/ganjmeng/ComfyArt/pull/1229)
