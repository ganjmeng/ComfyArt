# PULSE-84 冻结原件回测

将产品仓库检出到名为 ComfyArt 的目录，固定 `e2bfeb6cca4a7ea6fe93e4038469bec97b49b38e`。安装项目测试依赖、Chromium 与 C 编译器。准备 SHA-256 为 `7cc5d66e5e32824dc8969cf01c0e0c7bc0b7f702092792b81b656a592507ee6a` 的 Lovart 冻结 PNG。 [左图](https://github.com/ganjmeng/ComfyArt/blob/7ce1f5ac96b2ce9f427c6ce960fdeb66f0169c15/911/lovart-ai/crt-interface/originals/final-01.png)

```sh
COMFYART=/path/to/ComfyArt \
CRT_LOVART_ORIGINAL=/path/to/lovart-final-01.png \
COMFYART_QA_PYTHON=/path/to/venv/bin/python \
./run.sh replay /tmp/crt-original-replay-new
```

回放使用本目录旁的实付原件和原报价提示词，联网能力仅限本地回环。确认真实应用一次 Start，模拟回复同字节 PNG，下载和画布均为 2224×1664，Done 为 1/1/1/0，精确 2048×1536 标记为未达标。 `dry` 用两条 Auto 模型分流和合成测试图检查通用报价与派发。供应商响应及实付证据见上一级目录。含外部计费动作的 `live` 只在独立输出、已有明确授权及官方当前报价匹配时运行，详见脚本参数，复跑现有原件使用 `replay`。
