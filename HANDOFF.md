# ComfyArt #911 接手指南

状态核对日期为 2026-12-11 UTC。首次接手先检出 #1266 分支、启动应用、跑一次共享测试，再读验收索引。

## 先把应用跑起来

- 无 ComfyUI 时，在 ComfyArt 仓库根目录运行 `./scripts/start.sh`。它准备 CPU 版 ComfyUI，应用入口为 `http://127.0.0.1:8188/comfyart/`。已有 ComfyUI 时，把仓库置于 `ComfyUI/custom_nodes/`，在 ComfyUI 的 Python 环境执行 `python -m pip install -r requirements.txt`，再重启 ComfyUI。
- 前端由 `npm ci` 安装锁定依赖，`npm run typecheck` 检查类型，`npm run build` 更新 `dist/`。`npm run dev` 通过 Vite 把 `/api` 代理到 ComfyUI，默认端口 8188，可用 `COMFY_URL` 指定。Gate 的已记录工具链为 Python 3.12、Node 24。视频编辑和导出使用 FFmpeg。安装细节见 [README.zh.md](https://github.com/ganjmeng/ComfyArt/blob/52196d3606c44238b7650645c5bca3287d44de55/README.zh.md)。
- 先测试共享原生画板契约。用已装依赖的 Python 环境运行 `./scripts/test.sh -q tests/test_reviewed_artboard.py`。发布候选的源码锁可用 `./scripts/test.sh -q 'tests/test_product_packaging_flow.py::test_portrait_studio_and_self_check_match_pinned_sha256'` 核对。真实生成沿界面的报价与审批流程执行，供应商密钥从批准的设置或环境配置接入。
- 项目、聊天和快照存于 ComfyUI 的 `user/__comfyart/data.db`。Agent 的原生画布工具需要项目页保持打开。更新或迁移运行环境前先保留项目数据及当前交接包。

## 接哪条线

| 对象 | 当前状态 |
| --- | --- |
| 主干 | GitHub 实测 `9db927553255a86a232e4efd698da977db7cac9e` |
| [#1266](https://github.com/ganjmeng/ComfyArt/pull/1266) | Draft，远端分支 `codex/1264-bind-reviewed-html-slot`。代码与首份交接文档已推送至 `75c4bb5aa4f6dcf9f41d14012327f2b9d76648cc`。当前头以 PR 页面为准。 |
| 后续应用候选 | 已随 #1266 发布的应用候选 `daf829a09875525ab8509aa0f420927f907f0052`，源码树 `60acfb569c6e82a6b378a41e5dfb010243bfe37a`，`dist` 树 `f9d6a49945c478717a7b8a9d667701a147f4cedb`，比公开头前进 66 个提交 |
| Gate | 候选的 405 项定向测试和 TypeScript 通过。单独核验三条源码锁均匹配。从原版 Gate 的非浏览器分区收集了 7,215 项，Cloud 进程资源耗尽时中止，完整结果尚待获得。托管 Gate 锁 `03f9fc01e769f20f5db011ceb8b67beec70e7755` 待派发 |
| Cloud | 曾因进程资源耗尽无法创建 DNS 解析线程。结束上次已中止的两个测试进程后，原 HTTPS 代理恢复连通并完成推送；完整测试仍需在可稳定创建进程的执行环境完成。 |

### 检出已发布的分支

```sh
git clone --branch codex/1264-bind-reviewed-html-slot https://github.com/ganjmeng/ComfyArt.git ComfyArt
cd ComfyArt
```

### 从已校验的包离线恢复候选

上次独立验证时，交接目录是 `/workspace/scratch/comfyart-911-portable-release`。复制该目录及校验文件到可执行的机器。核心包 `911-daf829a0-from-52196d36.bundle` 的 SHA-256 为 `d5ba4a3e92f01e0c2be526088b40b65a4727fd2600e1d5f878ef45b5a0c5603e`。同目录的 `restore.sh` 会检查清单、应用源码树和评审媒体。

```sh
git clone https://github.com/ganjmeng/ComfyArt.git ComfyArt
cd ComfyArt
git fetch --no-tags origin 52196d3606c44238b7650645c5bca3287d44de55
bash /path/to/comfyart-911-portable-release/restore.sh "$PWD"
git switch -c handoff/911 refs/heads/codex/911-c838-native-export-gate-pin
git rev-parse HEAD 'HEAD^{tree}' HEAD:dist
```

## 开发与验收约定

- 主线为 [#911](https://github.com/ganjmeng/ComfyArt/issues/911) 和 [MCoT #1226](https://github.com/ganjmeng/ComfyArt/issues/1226)。内置 Skill、外部 `SKILL.md` 和 ZIP 共用工具协议、循环、Reference、报价和画布保存。Skill 差异用指令与资源描述。入口可从 `src/skills.ts`、`bot/`、`api/mcp_tools/canvas.py` 和 `src/botCommands.ts` 查起。
- 视觉对照使用同简报、同参考原件、同用户实答和同阶段交付。留存原件 SHA、任务和费用、截图、可编辑画布、冷重开及导出回执。Mock 用于回归共享流程。最新冻结索引有 49 个 Skill、439 份证据。24 项有双侧成品配对、20 项有阶段配对、5 项缺同阶段原件。审美签收逐项记录。
- 五项缺口为栖木 #1019 的五张签收 PNG、#1097 M21 双侧同阶段视频、#1214 迪化街、#1215 布艺拼贴、#1213 今日续命。后四项各有近期回执。栖木已明确五张原件的历史任务、尺寸和 SHA，现有对照 JPG 继续保留。

## 恢复发布的顺序

现有 Ready 队列按 #78 排为 #1162 → #1164 → #1160。各公开头的标准 CI 已通过，当前头的产品签收仍需回读。#1196 和 #1217 仍为 Draft，已在本地合成历史中。若先独立 squash 或主干变化，以实合后的主干重新锁定应用树、构建树和 Gate。


1. 在恢复后逐个检查相关工作树的 `git status --short --branch`，核对待提交内容、当前远端头和候选是否可快进。仓库提交应保留应用代码、测试和必要文档，供应商密钥、本地 SQLite、缓存和个人运行配置留在工作区。
2. 把交接文档随候选提交，跑 `git diff --check`、定向回归和原版 Gate。Gate 使用仓库的 `scripts/gate.sh`，按工作流固定源码和 `dist`；保留测试的实际退出码。完整 Gate、设计签收和仓库保护仍决定是否合入，现有 Draft 便于先保存交接。
3. 在 GitHub 写入权限可用时同步现有 #1266 分支及评审证据分支，验证确切媒体 URL 后请求设计评审。PR 和关联 Issue 的截图直接内嵌，沿 [#97](https://github.com/ganjmeng/ComfyArt/issues/97)、[#78](https://github.com/ganjmeng/ComfyArt/issues/78) 和 Project2 更新。同步个人项目所用 GitHub CLI 需要 `project` 权限，可用 `gh project view 2 --owner ganjmeng --format json` 验证。
4. 运行回执与发布稿分处已校验的可移植目录和主发布目录。优先打开 `comfyart-911-portable-release/README.md`、`comfyart-911-portable-release/RECOVERY-READINESS-20261210.md`、`comfyart-911-main-release-20261209/DRAFTS.md` 和 `comfyart-911-visual-stage-index/README.md`。
