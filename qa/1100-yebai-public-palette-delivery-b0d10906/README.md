# #25 通过公开 Agent MCP 交付可编辑色板

此回放固定在 `b0d10906119358a977a044d1f130b6bfb05d8dcc`。复用已封存的真实 B/C 实付原件和现有 Chromium 方向板回放。受控 planner 在 `wait_generation` 成功后调用现有 Agent 工具，随后照常请求受保护的方向卡。回环替身只返回历史图像，加工过程无供应商访问及新支出。

## 最小接入

1. 如用户要求可编辑色板，先在声明式 skill 说明中要求每个待选方向携带可落地的 `4–5` 组色值和可用区域；生成提示词同步保留安全留白。用户给出的品牌色可直接进入该结构。人工审定过的取样点和颜色表同样可用。已有 `view_canvas` 适合视觉判断，当前工具没有精确取色或自动判断空带的契约。无法确认安全空带时，提供毗邻的可编辑色板，画面内部保留原状。
2. `get_canvas` 给出已交付 image shape 的显示几何和原图 `pixels`。两者在这个案例分别是 2048×1152 和 2560×1440。`create_frame`、`update_shapes` 可以按原图像素建立画板并将同一个 image shape 放入，再用 `add_shape`、`add_text` 创建可编辑对象。工具经过 `LocalLlmProvider._dispatch_tools` → `_emit_mcp` → `/comfyart/mcp` → 现有浏览器命令，实现与付费行分开。
3. `bot/generated_choice.py::ask` 用已验证交付的 `placement.src` 按原角色顺序呈现方向卡，其选择仍绑定原 `shape_id`、`asset_id`、`src` 与服务端原件摘要。画板衍生图可在画布查看。若后续产品明确要在方向卡预览合成图，引入同项目已验证的独立预览标识，并继续以原 placement 作为选中来源。为防止重试叠加，可在需要自动补色板时将构造收敛为按画像 placement 和布局输入寻址的共用画布操作，稳定更新已有色板对象。

相关源码在 `src/skills.ts` 的 `creator-identity` 声明，`api/mcp_tools/canvas.py` 的共享工具 schema，`src/botLayout.ts` 的实际画布写入和 `bot/generated_choice.py` 的受保护选图流程。`tests/test_local_canvas_tools.py` 覆盖公共画布命令与失败，`tests/test_generated_choice_1100.py` 覆盖选择持久化、旧卡与重报价，`tests/test_approved_image_placement.py` 覆盖已批准图像的布置证明。此回放组合验证两条路径的交接。

## 复跑

需要上一轮冻结的 `comfyart-1100-creator-stage-one` 目录（其中包括 `case_fixture.py`、`creator-corrected-plan.json`、`creator_prompt_overlay.py`、`loopback.c`、`playwright-replay.py`、`pin.json` 和 `test_creator_replay.py`），及已存在的回环报价 fixture 目录（包括 `quote_transport.py`）。用干净 b0d 检出和 B/C 编辑原型的 `layout.json`，并指向三份历史实付原件。环境可用 `YEBAI_TEST_PYTHON`、`YEBAI_TEST_PYTHONPATH` 和 `YEBAI_TEST_TEMP` 配置。`run.sh` 只使用 `archived` 单一路径，进程启动时清空环境并限制网络为回环。

```bash
YEBAI_QUOTE_FIXTURE=/path/to/quote-fixture \
bash run.sh /path/to/creator-replay /path/to/pinned/ComfyArt \
  /path/to/paid-originals /path/to/editable-swatches/layout.json /path/to/fresh-output
```
