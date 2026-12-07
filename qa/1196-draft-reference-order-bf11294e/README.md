# #1196 参考图上的草稿序号

独立浏览器回放固定在 `f442189371a192119d431d07a95252217d7ee41d`、tree `196543c6a634315b78327609b17b28c665ebceb8`、dist `8d7dbddaf8227a6ef30a1d6fabacb7b19898e585`。桌面完整链通过 1 项，390×844 中英文触摸通过 2 项。

- 先传人物、再传服装。参考栏按最近添加排序，服装在前却标为 2，人物标为 1，与 Composer 顺序一致。独立缩略图在草稿阶段可见，画布图形为零。使用 Space 和 Enter 重挂，验证两次顺序切换。恢复原请求顺序后发送，`loose:0` 是人物，`loose:1` 是衣服。
- 用任务原有的 A 答项。单行 3:4、2K 原生报价和一次 Start。启动前上传和生成提交为零。供应用途为本机回环，两张原 PNG 按人物、服装顺序到达，一次供应商格式生成 POST。结果画布有一张 1664×2224 的 PNG，下载逐字节等于既有历史原片。
- 390×844 中英文手机触摸尺寸下，从画板打开参考栏、触摸添加、在聊天移除后重挂均通过。按下状态、草稿附件序号和显示顺序一致。白字对编号背景的实测像素对比度为 5.37:1，桌面亮色和移动深色一致。

此单独检出通过新建项目进入普通 Composer 和 Local 技能读取。#39 的 Skill Plaza 直达属于另一个 PR。桌面保留冻结请求原句和已存输出，夹具把确认阈值设为 0 积分以显示一次 Start。截图中的 $10 和报价积分是本地夹具数值。脚本规划、回环供应商，无外部调用或新增费用。 [回执](receipt.json) · [桌面 JUnit](desktop.xml) · [移动 JUnit](mobile.xml) · [历史原片](https://github.com/ganjmeng/ComfyArt/tree/898ed4556a8e42519add0bbcc9f147b41de8dcb4/911/ours/clothing-swap/main-88cbd358)

![桌面参考栏和 Composer 对应编号](00-composer.png)

![移动端按最近加入顺序显示两张已编号的原参考](reference-order-mobile-zh.png)

![一次 Start 后回放的历史交付原片](03-canvas.png)

## 重跑

在 Linux 中准备 Chromium（`/usr/bin/chromium`）、C 编译器、Git 和 Python 项目测试依赖。运行器编译回环网络隔离库，使用独立临时目录和空环境变量启动测试。系统权限须允许绑定本机回环端口。`CLOTHING_TEST_PYTHONPATH` 可追加 Playwright 等测试依赖。环境变量只需工作区路径，原件从既有归档读取。

```sh
export CLOTHING_CHECKOUT=/path/to/clean/ComfyArt
export CLOTHING_REVIEW_ASSETS=/path/to/review-archive
export CLOTHING_REFERENCES=/path/to/round-four-archive/911/lovart-ai/clothing-swap
export CLOTHING_HISTORICAL="$CLOTHING_REVIEW_ASSETS/911/ours/clothing-swap/main-88cbd358"
export CLOTHING_QA_PYTHON=/path/to/test/python
./fixture/run.sh /tmp/comfyart-1196-desktop
CLOTHING_QA_SCENARIO=mobile ./fixture/run.sh /tmp/comfyart-1196-mobile
```

## 当前草稿和托管门禁

Draft 最终源为 `bf11294ef851a16e0178cf0ef390aa4cbd656df3`。它在以上亲测源码基础上只更了内存功能的语言快照测试，交付的 `dist` 保持逐字节相同。功能测试保留桌面/移动、中英、重排和已购原图回放的范围。新的正式门禁分别锁定精确与同构建产物对照、以及同时包含恢复功能的独立构建。 [精确和对照门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47818541952) · [恢复功能集成门禁](https://github.com/ganjmeng/ComfyArt/actions/runs/47818541096)
