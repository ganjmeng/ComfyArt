# #1196 与 #1197 组合构建及定向回归

组合候选按历史顺序纳入 #1196 的 `5c85bbb9`、已经验证过的 `038468db`（#1197 与三项共享门禁修复、#1184）及 #1193 的 `9cf4b30f`。生产源码自动合并。手动合并项是打包回归的语言契约，保留参考操作和恢复回执的两组翻译断言。用 npm 的正常构建命令重新产出 `dist`，TypeScript 与 Vite 构建均通过。完整构建 pin 保存在 `BUILD_PINS.json`。 [构建提交](https://github.com/ganjmeng/ComfyArt/commit/d483ced6824cdd2ffb8c4bbe37e6b4e963fe68af)

七个现有测试文件共 185 项通过，覆盖恢复记录和计划、松散参考上传、聊天发送、打包语言契约、报价和迟发付费请求。定向脚本二次复跑也完成 185 项。 [日志](targeted.log) · [JUnit](targeted.xml)

在已安装项目测试依赖的 Linux 环境使用以下命令。测试运行需要本机回环网络和 C 编译器，使用归档中的 `loopback.c`。

```sh
REPLAY_PYTHON=/path/to/test-venv/bin/python \
  bash fixture/run-targeted.sh /path/to/combined/ComfyArt \
  /path/to/review-assets/qa/product-packaging-native-befc01b/fixture \
  /tmp/comfyart-reference-recovery-unit
```

整套原版发布门禁的各草稿历史结果见对应 PR。 [参考准备](https://github.com/ganjmeng/ComfyArt/pull/1196) · [恢复结果](https://github.com/ganjmeng/ComfyArt/pull/1197)
