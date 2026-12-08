# #1098 · 正式 Draft 的独立测试修正

正式 `96f4db4` 已采用核验过的混合引用价格目录。旧 Portrait Studio 回归仍锁定旧哈希。按正式源码解包，在环回环境实测该断言 1 项失败。把完整集成 `be44c45a` 已验证的单行摘要修正带入正式分支，复验形象照、包装和 M21 共 302 项全过。发布头 `0a7d73dc47f4422529451b9a500223894c53a1ec` 只有该测试文件变化，API、产品与 dist 都沿用前一正式头。

| Lovart · 冻结的报价确认阶段 | ComfyArt · 正式头同构建的原生环回 |
| --- | --- |
| ![Lovart 旧报价与原片](https://raw.githubusercontent.com/ganjmeng/ComfyArt/6303825f898bd028b581c18d3fcb0373381a148d/911/anim-2d/lovart/06-turn2-quote.png) | ![ComfyArt 96f4db4 原生混合报价，0a7d73dc 的 dist 相同](https://raw.githubusercontent.com/ganjmeng/ComfyArt/a438e73a99fd64796ed25b6f81635f8e9b0bb17b/qa/1098-m21-mixed-qualified-quote/native-replay/native-mixed-quote.png) |

右图由离线 Chromium 测试采集。Lovart 引用原视频和内置风格图，右侧两张控制图用于顺序及报价回环。真实双侧成片仍待。正式标准 CI 已过，完整共享契约在独立 `be44c45a` 上经过官方原版 Gate，正式 Draft 还需角色签收并确定集成方案。

自同一主干计算，正式头 dist 变更 23 个路径、增 280 行、删 280 行。集成候选的 dist 变更 26 个路径、增 282 行、删 284 行。两版本在 `src/botCommands.ts` 和 `src/videoGraphs.ts` 均核到 `reference_videos`、`reference_images` 两个字段及提交读取。

复验需要 Git 中的 `96f4db4` 与 `be44c45a` 对象、Linux C 编译器和项目测试依赖。运行器用内存盘存放临时解包，清空继承环境并限制供应商网络。新增供应商请求及费用为零。

```sh
M21_PYTHON=/path/to/test-env/bin/python bash run.sh /path/to/ComfyArt /path/to/new-output
```

[机器回执](receipt.json) · [单行补丁](portrait-pin.patch) · [复验 302 项](green.xml) · [正式标准 CI](https://github.com/ganjmeng/ComfyArt/actions/runs/48025930684/job/147338449140) · [集成原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48022008235/job/147325145944)
