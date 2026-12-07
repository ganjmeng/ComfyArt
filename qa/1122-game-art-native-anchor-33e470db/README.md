# #32 星穹剑姬原生首单零费回归

固定 #1122 归档候选 `33e470db444740599e24b03d94db38f1d298da3d`，源码树和前端树在 `CASE.json`。复用 ComfyArt 自带的完整应用、浏览器桥接和测试供应商设施。真实 Chrome 走技能广场、Composer、三题确认卡、报价及取消或开始。规划请求由本地脚本回答，合成输出是明确标记的透明几何图形。启动脚本清空凭据和代理环境，仅允许回环网络，且取消场景另行拦截所有生成路径。

## 冻结来源和范围

Lovart 历史简报为「为一款二次元幻想 RPG 手游的新限定角色『星穹剑姬』做一组版本上线主视觉与宣传资产。」选择 A / ABC / A，对应星辉圣殿白金紫、全身透明锚点＋9:16 开屏＋16:9 横幅，以及只用「星穹剑姬」和「全新限定 即将上线」。历史归档的 3 张 Lovart 原件分别为 `turn2-01.png` 立绘 1344×2016 RGBA、`turn2-03.png` 开屏 1080×1920 和 `turn2-02.png` 横幅 2048×1152。它们仅作为冻结验收依据，不注入回放。归档中能找到的 ComfyArt 旧实付 `docs/qa/707-pilot/game-art.png` 是另一简报的围棋应用 UI。 [历史 Lovart 原件与证据索引](https://github.com/ganjmeng/ComfyArt/issues/1121)

回放在同一简报下仅操作首件。锚点提示词为此次新写的公开工具输入。批准画板尺寸按共享表为 1366×2048，纯文起步，无用户上传、无 refs。回放保持开屏和横幅均在确认范围内，二者处于后续待办。

## 路由对照

- **显式 Sunburst。** 原生报价卡出现但请求为 2:3 PNG、1K。模拟 Start 后，以同一模型对共享目标 1366×2048 产生 2K 询价，但准确尺寸检查随后拒绝，浏览器生成路由和供应商任务均为零。这一组的绿色测试只锁定已知故障表现。正式候选仍待修复。
- **Auto 精确尺寸。** 同一简报和尺寸，移除显式模型选择，让共享尺寸规则选取支持 `size=1366*2048` 的 Qwen。用于比较原生报价和提交的尺寸一致性。供应商替身返回透明几何图，不能代表 Qwen 真实图像或透明边缘表现。

原因位于 `api/mcp_tools/canvas.py::quote_route`。执行方的 `api/skill_size.py::linkedin_decision` 为不支持精确尺寸的显式模型返回结构化错误，报价方把同一个 `choice.block` 降为 `None`。`bot/plan_quote.py::_price_step` 随后对 nominal model 使用一般价格参数，失去宽高，供应商则使用 1K 默认值。共享且保守的修复是让报价方通过现有 `param_blocked` 通道完整传递尺寸错误，使报价前置拒绝与实际提交一致。Sunburst 若要采用供应商原生比例，还需要明确的共享比例交付策略和预先确认，独立于这里的报价拒绝修复。

固定版本当前 Sunburst 公开 schema 没有保证透明的 `background` 参数。实付根流程应先验原始 PNG 有实际透明像素，以及全身、剑尖和两脚都未裁切，再用原锚点验两个派生。9:16 默认表 1152×2048 和冻结开屏要求 1080×1920 是不同规格，第二阶段需要单独核对。此包只允许本地供应商替身。正式供应商报价或任务须使用另行审核的运行器和精确报价确认，不能用模拟金额替代。

## 复跑

使用干净固定检出、安装了 Chromium 的 Linux 运行器、项目 Python 测试依赖，以及已归档的共享 `loopback.c`。默认以真实浏览器对两个变体分别执行取消和模拟开始。只验取消时在命令末尾加 `-k cancel`。

```bash
GAME_LOOPBACK_SOURCE=/path/to/existing/loopback.c \
GAME_TEST_PYTHON=/path/to/venv/bin/python \
bash run.sh /path/to/pinned/ComfyArt /path/to/fresh/output
```

需要额外的运行时包路径时可设置 `GAME_TEST_PYTHONPATH`。若测试环境中的 Chromium 需要大量临时空间，可将 `GAME_TEST_TEMP` 指向独立挂载。每个分支写入脱敏收据，JUnit 和日志留在本轮输出目录。
