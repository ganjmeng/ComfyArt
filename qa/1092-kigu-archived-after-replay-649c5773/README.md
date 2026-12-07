# #21 KIGU · Seedream After 原件回放

同一 ComfyArt 构建 `649c5773c75cde94c3f22bdfc01a96ad95278f38` 在无凭据 Chromium 中分别通过原生确认及落图流程，回放第三、第四张实图。每次回放完成一次本地 After 任务。供应商原件、画布 `/view` 响应及此前付费落图逐字节一致，均为 2048×2048 JPEG，HTTP 200、`.jpg` 及 `image/jpeg`。外部请求、实际费用及第二阶段报价均为零。原始产品代码和付费档案未修改。回放计划使用冻结夹具。

| 归档 | 原件与画布 SHA-256 | 浏览器证据 |
| --- | --- | --- |
| 第三张 `contact-exact-01` | `10910c7b36d332c2c1b7710801bf519b76f414a648f9a00d10ac7870e013de06` | [回执](contact-exact-01/raw-replay-evidence.json) · [截图](contact-exact-01/03-native-after-anchor.png) · [JUnit](contact-exact-01/browser.xml) |
| 第四张 `clean-scene-exact-01` | `b112ca2bd5587056cf6d1a1552e58f5fee4c3078c2f97a862f3f46ac7b1e9782` | [回执](clean-scene-exact-01/raw-replay-evidence.json) · [截图](clean-scene-exact-01/03-native-after-anchor.png) · [JUnit](clean-scene-exact-01/browser.xml) |

## 最小归档

保留 `PORTABLE-SHA256SUMS` 和其中列出的文件。两个用例各保留一份完整的 `fixture/`，其中包含完整冻结场景、原始官方报价、原始付费回执、校验信息、原件 JPEG 和本地夹具。供应商和画布的回放 JPEG 副本均可由同一归档原件重建。报价及付费回执保留金额变化和任务证据。

## 从归档回放

在归档根目录校验清单。需要干净的精确 ComfyArt 检出（含已构建 dist 与仓库测试文件）、现有 Python 测试依赖、Playwright、Chromium、C 编译器和 Linux 回环网络。每个输出路径须为新目录。环境变量 `KIGU_QA_PYTHON`、`KIGU_QA_CHROMIUM`、`KIGU_QA_PYTHONPATH` 可指定本地依赖路径。测试子进程使用空白环境、临时 HOME 和只放行回环地址的套接字过滤器。

```bash
sha256sum -c PORTABLE-SHA256SUMS
bundle="$PWD"
repo=/path/to/ComfyArt
case_name=clean-scene-exact-01
KIGU_NATIVE_REPLAY_DIR="$bundle/support/native" \
KIGU_ONE_IMAGE_FENCE_DIR="$bundle/support/fence" \
KIGU_QUOTE_FENCE_DIR="$bundle/support/quote" \
"$bundle/run.sh" --staged "$repo" "$bundle/$case_name/fixture" "$bundle/$case_name-rerun"
```

把 `case_name` 改为 `contact-exact-01` 可回放第三张。用原始付费目录建立新用例时，可在项目工作区调用 `./run.sh <Seedream变体目录> <已完成的原生付费归档> <原件完整SHA256> <新结果目录>`。这一入口接受通过原生落图验证的 Seedream v4.5 2048×2048 JPEG。
