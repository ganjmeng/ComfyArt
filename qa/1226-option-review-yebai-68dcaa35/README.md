# 共享选案理由回放

#911 / #1226 的这组验收使用 #25 野白电台三张已归档的 ComfyArt 实付方向板。两侧历史运行都停在待选。B 和三条理由由测试操作员在本机填写，用于检查产品交互与留痕。对照图保留六张同阶段原件的完整图面。 [方向原件索引](https://github.com/ganjmeng/ComfyArt/blob/844428551e46d5cfa33f6f615c9f77dee27e8900/qa/1100-yebai-grounded-b0d10906/reference/direction-originals.json)

本机使用正常聊天入口及问答工具，验证选中的 B 和未选 A、C 各有自己的理由。关闭项目再从历史对话打开，恢复同一 ask ID、选项 ID、理由和三张原 PNG SHA。新的聊天回合读取该历史。真实素材来自归档。测试驱动模拟代理，供应商报价、生成提交与新增费用为零。 [三张实图的 Lovart / ComfyArt 并排](board-compare/README.md)

![提交前的共享选案理由](review-before-submit.png)

![项目重开后的选中、未选和理由](review-reopened.png)

## 复跑

检出 `68dcaa350db47e59eaa93ad5ff01d94ff0b55e82`，安装仓库测试依赖与 Chromium，并运行下面的命令。原件目录含 `board-01.png` 到 `board-03.png`，由测试核对完整 SHA。以不保存图片的默认方式运行时，使用小型无费用夹具。

```bash
REVIEW_BOARD_DIR=/path/to/verified/boards REVIEW_SHOT_OUT=/path/to/existing/output \
  python -m pytest -q tests/test_skill_option_reasons_e2e_911.py
```

本地总回归结果、精确源树和图片 SHA 见 [回执](receipt.json)。第 25 项正式选案、独立终稿和审美签收仍待验证。

390 px 的触屏模拟结果见 [项目重开截图](phone/review-reopened.png)。在检出的仓库根目录使用测试夹具执行附带的 `phone/test_phone_review.py`。除视窗与触屏操作外，测试断言与桌面一致。

```bash
PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}" \
  REVIEW_BOARD_DIR=/path/to/verified/boards REVIEW_SHOT_OUT=/path/to/existing/output \
  python -m pytest -c pyproject.toml -p conftest -q /path/to/phone/test_phone_review.py
```
