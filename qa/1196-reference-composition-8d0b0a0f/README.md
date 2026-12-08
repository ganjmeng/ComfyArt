# 项目参考 · 关联画框去重与独立落板

本次变更基于 #1196 正式 Draft `22078216`。两项共享交互修复位于独立后续 Draft，#1196 原精确头保留。以下 Chromium 使用可逐字节核对的本机控制图。

| 项目 | 原行为 | 新行为 |
| --- | --- | --- |
| 同一原图同时在草稿和关联画框 | 目标两张图实际发送三项，第一张原图发送两次。关联画框引用标为第 2–3 项。 | 发送两项，保留第 1 项的用途，画框将其标记为已引用，另附第 2 项。画框备注保留。 |
| 两张同尺寸参考图显式落板 | 重开时两图边界完全相同，只能点击命中其中一张。 | 复用通用画布留位。首图仍在视口中心，两图边界相距 40 px，重开后均可单独点击选中，原件 SHA 保留。只加入对话时画布为零图。 |

![关联画框、项目参考和草稿位置](reference-drawer-and-linked-frame.png)

| 旧行为 | 修复后 |
| --- | --- |
| ![两张图完全重合](placement-before.png) | ![两张图重开后分别可点选](placement-after.png) |

新版 `8d0b0a0f` 整合 Chromium 8/8，包含两个修复入口、画框大小与开关、广场、首页和旧链接。两条新增场景单独补跑 2/2。旧版两条各 1 红，分别冒出第三个引用和 -192 px 的边界间距。定向回放只允许本机回环，供应商报价、任务和新增费用均为零。 [机器回执](receipt.json)

同 dist 辅助候选 `3cbb5aa0` 叠加 #1160、#1162、#1164，生产前端路径与 `8d0b0a0f` 相同。官方原版完整门禁的 Draft 精确头匹配 17 项历史，同 dist 组合退出 0，新增失败为零。 [精确回执](../911-goal-gates/47992778838-reference-composition-exact.json) · [同 dist 回执](../911-goal-gates/47992778838-reference-composition-support.json)。 [官方运行](https://github.com/ganjmeng/ComfyArt/actions/runs/47992778838) · [精确指纹](official-gate.pins)

Lovart 冻结的蜡笔肖像仍用于验收项目参考栏和画布分离。两张控制图用于测 ComfyArt 合同与位置，历史视觉成品证据另见 #1196。 [原有 Lovart 与 ComfyArt 真图对照](../1196-reference-acceptance-review/REPORT.md)

## 复跑

用本目录的本机回环夹具，在 `8d0b0a0f` 的干净 checkout 测两条新用例。测试使用已安装 Python 依赖和 Chromium。

```sh
BOARD_LOOPBACK_C="$PWD/fixture/loopback.c" \
  bash fixture/reference-run.sh /path/to/ComfyArt /tmp/reference-compose-qa \
  tests/test_e2e_linked_project_reference_attachment.py \
  tests/test_e2e_project_reference_canvas_1196.py
```

旧版复跑需先把两份测试复制到 `22078216` checkout 的 `tests/`。回执同时保留旧版原始失败和新版通过。Chromium 可以通过 `BOARD_QA_PYTHON`、`BOARD_TEST_PYTHONPATH` 配置现有依赖。
