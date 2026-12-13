# #911 / #1266 选图拒绝提示回归

在干净的 ComfyArt 检出目录中，使用 pins.txt 对应提交和项目测试依赖。将本目录放在检出目录外，令 EVIDENCE 指向本目录。使用归档内相同补丁测试两个提交。

```sh
git apply --check "$EVIDENCE/regression.patch"
git apply "$EVIDENCE/regression.patch"
./scripts/test.sh -q tests/test_reviewed_html_1264.py -k refusal_explains_selection
./scripts/test.sh -q tests/test_reviewed_html_1264.py
```

父提交四条新增用例均在文案断言失败。候选全文件 26 项通过。覆盖中英文缺少已确认选择和错用 A 两种场景，走共享 MCP place_html 路径和测试供应商。浏览器画面由 [独立 Composer 回放](https://github.com/ganjmeng/ComfyArt/pull/1266#issuecomment-7613045581) 验证。pins.txt 第二个哈希是 api/reviewed_html.py 的 Git blob。
