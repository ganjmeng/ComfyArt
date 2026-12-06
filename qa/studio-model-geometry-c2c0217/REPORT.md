# #1107 规格、续跑和多帧比例兼容

正式 Draft `c2c0217d4410f996b85fa9c9c026813e665e907f` 使用源码树 `cea66b5341c21e6aa99b3a7d3d7fb5de7e82eb25`，前端产物仍为 `5522485abbd6adf5c374bde6d3849072daa66659`。

默认 3:4 只应用于有效单张且没有用户明示数字的交付。保留已有的逐帧和多图规格。旧版的 15 条比例覆盖失败均已通过，其中 13 条保留原断言，两条只调整声明式默认值的测试期望并继续确认 app 模板比例没有写入用户的尺寸来源。句点结尾的数字比例能被识别，小数的原有处理同时保留。

范围内 1,083 项通过，其中 7 项 Chromium 入口与相邻技能回归。真实 HTTP Continue 保留同一批准 1:1，改动或缺少原始规格时拦截。 [JUnit](c2-focused.xml) · [上一版的完整 HTTP 证明](https://github.com/ganjmeng/ComfyArt/blob/df6936eeee0a24777ca2bd26b2280a3d29d31d54/qa/studio-model-geometry-7b91235/REPORT.md) · [当前原版门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47638697509)
