# #1098 · 同名素材上传与已确认引用

本次以 `04bfb86f` 的共享报价和提交校验，接收真实本机 ComfyUI `63be2f9b` 上传回执。冻结 M21 仍是同一原件。Lovart 仍停在 264 积分确认。US$0.99 的既有实扣只覆盖一条 M21 原视频，双风格图的账户报价与实付成片仍待验。 [Draft #1098](https://github.com/ganjmeng/ComfyArt/pull/1098) · [既有三输入合同](../1098-m21-mixed-provider-contract/README.md) · [单视频真成片回执](../1098-m21-real-animation-5072e1d7/receipt.json)

| 本机实际上传和回读 | 结果 |
| --- | --- |
| 真实 M21 与同名替代测试片 | 依次返回 `M21.mp4`、`M21 (1).mp4`。再次提交原字节返回 `M21.mp4`。两份文件在全部上传结束后从实际 `/api/view` 下载，SHA-256 各自一致。 |
| 同名的两张原创测试控制图 | `style.png`、`style (1).png` 各有独立引用。均从实际 `/api/view` 回读核 SHA-256。两图只用于验证顺序和形状引用。 |
| 旧确认和新路径 | 重新绑定同名替代视频时，正式代码生成不同的报价签名。原引用仍通过旧确认的输入校验，新路径提交在供应商访问前拒绝。 |
| 三输入与主辅顺序 | 交换两图会改变签名，原顺序保留在共享合同。Wan 混合上限为空，`unpriced`，上传和提交均为零。 |

ComfyArt 的普通上传表单提交 `image`、`subfolder` 和 `type`。测试按同样字段运行。普通同名重传产生新引用，没有复现原路径字节被换掉。链路绑定的是受信的按序路径，上游显式 `overwrite` 以及直接修改磁盘内容不在本次复验范围。未引入新的供应商路由、分辨率档、账户计费或生产改动。整套测试强制仅本机回环。 [普通上传调用](https://github.com/ganjmeng/ComfyArt/blob/04bfb86f4f0fe1c1bc99165ebdd3dabf50a78043/src/comfy.ts#L134-L143) · [本机上传回执](upload-identity.json) · [本机测试回执](transport.xml)

## 回测

需要干净的 ComfyArt `04bfb86f`、ComfyUI `63be2f9b`、已经安装的 Python 测试依赖、`ffmpeg`、`curl` 和 `cc`。提供冻存 M21 原件，脚本验 SHA 后运行。可以设置 `COMFYUI_HOST_TREE`、`COMFYUI_HOST_PYTHON`、`M21_QA_PYTHON` 和 `M21_QA_PYTHONPATH` 指向已有目录。脚本生成替代测试片并删除临时运行区。

```sh
bash run.sh /path/to/ComfyArt /path/to/M21.mp4 /tmp/m21-upload-qa
```
