# #1222 旧品牌确认夹具的真实报价结构

原版 Gate 在前一候选的四个品牌确认用例中发现回归。`_Asking` 测试替身缺少真实 `Quote` 的报价行，确认超时和无人确认路径提前在读取报价行时失败。候选 `b9cc623c` 改用本机零支出的真实报价构造，并强制显示确认卡。生成路径与 UI 构建采用前一候选的版本。

前一版的四个可复现失败均已转绿。品牌确认文件 18 项通过，相邻报价、参考图和继续保护共 65 项通过。测试保留超时、取消或无人确认的零生成提交断言，以及确认可提交的正向用例。 [结构化回执](verification.json) · [原版 Gate](https://github.com/ganjmeng/ComfyArt/actions/runs/48075163268)

```bash
GATE=1 COMFYART_SKIP_KEY_CHECK=1 python -m pytest -q tests/test_brand_quote_fail_closed_1027.py
```
