# #1134 离线浏览器失败归类

官方门禁在 `5d94975fb83f59e9ceb078b274ae13a873bd998f` 记录 198 项通过、12 项失败、4 项设置错误。将全部 16 项未通过的用例分别在下述提交定向复跑，逐项状态一致。

| 工作树 | 完整提交 | 定向复跑 | 合成媒体复跑 |
| --- | --- | --- | --- |
| 干净 main | `84de8f33d891022a4211e735701bfba7602c631c` | 12 失败，4 项设置错误，102.05 秒 | 4 通过，17.71 秒 |
| PPT 封面合同补丁 | `612eb471a0b6ed18801f08783dbcff827633e775` | 12 失败，4 项设置错误，100.88 秒 | 4 通过，17.13 秒 |

[16 项逐一对照](comparison.tsv) · [4 项合成媒体对照](synthetic-media.tsv)

## 归类

| 用例 | 数量 | 双端证据 |
| --- | ---: | --- |
| #644 封面 | 2 | #643 静态封面在离线环境中缺失后，兼查 `img, video` 的定位读到了 #494 hover MP4。放入本地合成封面后，原用例通过。 |
| #748 Motion 海报 | 4 | CDN 模板视频的 `currentTime` 保持 0。放入本地合成 MP4 后，代表用例实际播放并通过。 |
| #494 Style Transfer 封面 | 4 | 离线封面加载错误呈现占位。原门禁两个 light 参数先观察到图片消失，随后定位等待 30 秒超时。两次定向复跑的四个参数都更早停在占位计数。代表用例拿到本地合成 WebP 后通过。 |
| #541 Yíngzào 示例 | 1 | 60 秒内未取得大于 0 的 `naturalWidth`。放入本地竖图后，原图框和 `contain` 断言通过。 |
| #940 英文问题卡几何 | 1 | 两端得到同一断言值 `348.84375 <= (347 + 1)`。文字范围超出允许边界 0.84375 CSS 像素。具体字体或布局原因待确认。 |
| #709 暂停及继续组件 | 4 | 测试在访问 `file://` 的设置阶段报 `ERR_BLOCKED_BY_ADMINISTRATOR`。测试正文未执行。 |

11 个媒体相关参数覆盖四个故障族。每一族取一个代表参数，在两个提交下都通过合成媒体验证。验证覆盖本地渲染、解码和原有断言。生产 CDN 的实际可达性和远端媒体内容未验证。官方门禁仍失败。[Yíngzào 示例舞台合成竖图截图](yingzao-synthetic-stage.png)

## 复跑设置

- Chromium 156.0.8078.79、Python 3.12.14、Node 24.22.3。两份工作树各用提交对应的 `dist`，复用同一套本地 Node 依赖和系统 Chromium。
- 从空环境启动，仅加入工具运行所需的变量，包括 `GATE=1`、`no_proxy='*'`、Playwright 路径和离线网络保护。使用 `LD_PRELOAD` 加载原门禁附带的 loopback 网络保护。Chromium 阻止非本机域名解析，保留管理员策略。应用与测试供应商均为本机 fixture。
- 用例选择按 `comparison.tsv` 的完整 node ID。原始执行采用六个测试文件的指定用例，并用 `-k 'not packaging-design-director'` 排除同函数内四个非目标参数。两端各运行 16 项。
- 合成复跑按 `synthetic-media.tsv` 的四个完整 node ID。诊断包装在浏览器内精确匹配已知、固定提交的公开媒体 URL，用本地生成的 96×144 WebP 和 160×120、3 秒 H.264 MP4 响应。这些请求没有走外网，文件导航策略未变。

```sh
# 在两份隔离工作树中分别执行。CASE_IDS 是 TSV 第一列中的所选完整 node ID。
GATE=1 no_proxy='*' LD_PRELOAD="$LOOPBACK_GUARD" \
  "$PYTHON" "$OFFLINE_PLAYWRIGHT_RUNNER" \
  -q -rA -p no:cacheprovider -m 'not gate_skip' --tb=short \
  --junitxml=results.xml "${CASE_IDS[@]}"
# 合成对照使用同一环境、四个媒体代表用例，再为包装启用 CA1134_LOCAL_MEDIA=1。
```

真实供应商调用与费用均为零。仓库生产代码、测试和跟踪文件未修改。
