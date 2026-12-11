# QA #1249 精确 49799824：归档离线 $0 复核

精确 head `4979982438716ca0af63fd257061ecaa30d119e0`，tree `b4918bd4a1617a19e22850bf54dacd48c2b7a636`，dist `7351364bed6c46eb7be4e45ab30eed365c72a7c1`。检出干净。

归档 review-assets `4a22df1c2646a21fd79ca8451b6f0f4614a2ed90` 的 `qa/1248-live-external-skill-vision-49799824/`，SHA256SUMS 全部 OK。原件四张图的摘要与 `layout.json` 一致。

命令：

```sh
YTBANNER_EXPECT_SCHEMA_PROJECTION=1 YTBANNER_OFFLINE=1 \
  bash fixture/run.sh /path/to/ComfyArt /path/to/new-proof /path/to/verified-archive
```

本机没有 `/usr/bin/chromium`。只把夹具里的浏览器路径改成 `/usr/bin/google-chrome`，断言未改。Python 用 `/workspace/.venv-review/bin/python`。`YTBANNER_OFFLINE=1`，loopback 拦截非本机连接。没有重跑真实供应商。

结果：`1 passed in 9.85s`。`proof.json`、`provider-http.json`、`crop-allowlist.json` 与归档 `offline/` 逐字节一致。proof 状态 pass。两次 `view_canvas` 返回 320×88 `b3bedb26` 和 390×107 `5ceecf9c`，与公开裁片逐字节相同。工具结果顺序是 assistant、tool、tool、user、user。画布未改，媒体供应商操作为 0。

这次离线回答是脚本回环写的：

```
320: Blue from right with yellow and orange.
390: Blue from right with yellow and orange.
```

它不是归档里的真实模型回答。归档真实回答对 320 和 390 都写笔触从右侧接近文字，主色蓝色，暖色点缀是橙色和桃色。我看了两张公开裁片和归档真实画面，这个颜色和方向与裁片一致。真实回答每个宽度是标题加要点，不是一行，归档已记为格式问题，不改变颜色和方向。
