# #1250 · 原生导出指令兼容复核

真实 Composer 通过轮来自 `ab6da06a`，使用原始中文简报并输出已验证的原生 PNG `0f494006`。这里从该轮实际工具记录中抽出请求、导出回执、指定画板 ID 和相同简报，在最终源码 `e5e048f5` 上本地复核。[真实回放](https://github.com/ganjmeng/ComfyArt/tree/f0a6422ae8b079bbee600365f4e68a0b9c8f41cf/qa/1250-sona-shadow-external-recovered-ab6da06a)

最终版本仍接受原始 SONA 指令和「请导出完成的画板为 PNG」。单独的「导出成功后用一句话汇报」没有导出请求。另一个同尺寸画板或另有明确生成要求均无法替代指定的原生交付。本轮复核无供应商调用。 [本地检查结果](final-verification.json)

用最终精确检出与已有仓库测试依赖运行。

```bash
cd /path/to/ComfyArt
PYTHONPATH="$PWD:$PWD/..:$PWD/tests" python -B /path/to/check_recorded_export.py \
  /path/to/recorded-native-export.json /tmp/final-verification.json
```
