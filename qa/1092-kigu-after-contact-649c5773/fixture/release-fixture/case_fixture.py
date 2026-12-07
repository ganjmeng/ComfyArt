"""Test-only frozen selection and a scripted replay, not production skill instructions."""
import json

from test_a_class_fullapp_e2e_911 import _calls, _last_tool_json, _reply

SKILL = "before-after"
BRIEF = (
    "请为原创家居木器养护品牌 木语工坊（KIGU） 制作一张老旧白橡木书桌台面翻新前后对比视觉图（静态图片型，暂不做滑动视频）："
    "左侧 Before 为使用 8 年的旧白橡木桌面，表面暗沉泛黄、有明显水渍环印与细密划痕；右侧 After 为经打磨与哑光木蜡油养护后的同一张书桌台面，"
    "表面均匀温润哑光、水渍与划痕消失。要求左右严格保持同一机位、同一窗边自然侧光、同一木纹走向与同一陶瓷笔筒摆位，"
    "对比真实公平、无夸张滤镜，附克制中文「翻新前 / 翻新后」标注。暂无现成实拍图。"
)
PROVENANCE = {
    "issue": "https://github.com/ganjmeng/ComfyArt/issues/1091",
    "archive": "79aacfe4d43ae68f94a0772d852c7850c7779ccf",
    "left_original_sizes": [[2048, 2048], [2048, 2048], [2048, 1152]],
}


def question(key, prompt, choices):
    return {
        "id": key, "prompt": prompt,
        "options": [{"id": letter, "label": choice} for letter, choice in zip("ABC", choices, strict=True)],
        "allow_other": True, "preselect": False,
    }


QUESTIONS = [
    question("ratio", "这张前后对比视觉用哪种输出画幅？",
             ["3:2 横版", "16:9 横版", "1:1 方版"]),
    question("copy", "除「翻新前 / 翻新后」之外，图上还需要出现哪些文字？",
             ["只保留两个状态标注", "加品牌名「木语工坊 KIGU」", "品牌名 + 工艺说明"]),
    question("disclosure", "目前没有实拍图，这张属于效果示意。图上是否加一行极小的说明？",
             ["加「效果示意 · 非实拍」", "不加任何说明", "加「模拟效果图，仅供参考」"]),
]
ANSWERS = {key: {"selected": [letter]} for key, letter in zip(("ratio", "copy", "disclosure"), "BBA", strict=True)}
NAMES = ["翻新后基准图", "翻新前派生图", "左右等分静态对比"]
RATIOS = ["1:1", "1:1", "16:9"]
SIZES = [(2048, 2048), (2048, 2048), (2048, 1152)]
PROMPTS = [
    "翻新后基准。白橡木书桌经打磨与哑光木蜡油养护，均匀温润哑光。固定机位、窗边自然侧光、平行木纹和固定位置陶瓷笔筒。单张无标注。",
    "以翻新后为唯一内容参考，保留机位、窗边自然侧光、木纹方向、陶瓷笔筒摆位和背景。仅将同一桌面改为使用 8 年的暗沉泛黄状态，有水渍环印与细密划痕。单张无标注。",
    '横版左右等分静态图。左侧为翻新前，右侧为翻新后，双边对齐，锁机位、同窗侧光、木纹与笔筒摆位；'
    '按原文排「翻新前」「翻新后」「木语工坊 KIGU」「效果示意 · 非实拍」。在低干扰区域提供克制对比度保护。无箭头、功效数字或营销元素。',
]
RESULT = "已交付一张静态前后对比图，并将两张单态基准留在画布。请在放大后核对字形。如需可再扩展滑动视频。"


def scripted(state, *, use_plan=True, selected_model=None):
    planned, placed, trace = [], [], []
    state.update(planned=planned, placed=placed, fixture_trace=trace)

    def call(index, name, args):
        trace.append({"model_step": index, "tool": name, "arguments": args})
        result = _calls((name, args))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"before-after-{index}"
        return result

    def respond(messages, index):
        if index == 0:
            return call(index, "ask_user", {"questions": QUESTIONS})
        stage, phase = divmod(index - 1, 4 if use_plan else 3)
        if index == 1:
            answer = json.loads(messages[-1]["content"])
            assert answer["answers"] == ANSWERS, answer
        if phase == 0:
            if stage:
                wait = _last_tool_json(messages, "results")
                assert wait and wait["status"] == "done" and len(wait["results"]) == 1, wait
                [row] = wait["results"]
                assert row["placed"] and row["generation_succeeded"], row
                [placed_shape] = row["shapes"]
                receipt = row.get("placed_output") or {"shape_id": placed_shape, "src": row["urls"][0]}
                assert receipt["shape_id"] == placed_shape, row
                assert all(receipt["shape_id"] != p["shape_id"] for p in placed), placed
                placed.append(receipt)
            if stage == len(NAMES):
                if use_plan:
                    return call(index, "update_plan", {"steps": [
                        {"text": title, "status": "done"} for title in NAMES
                    ]})
                return _reply(RESULT)
            refs = [p["shape_id"] for p in placed]
            assert len(refs) == stage
            args = {"prompt": PROMPTS[stage], "skill": SKILL, "count": 1, "ratio": RATIOS[stage]}
            if selected_model:
                args["model"] = selected_model
            if refs:
                args.update(refs=refs, ref_modes=["content"] * len(refs))
            planned.append(args)
            if use_plan:
                return call(index, "update_plan", {"steps": [
                    {"text": title, "status": "done" if i < stage else "active" if i == stage else "pending"}
                    for i, title in enumerate(NAMES)
                ]})
        if stage == len(NAMES):
            return _reply(RESULT)
        quote_phase = int(use_plan)
        if phase == quote_phase:
            args = planned[stage]
            return call(index, "quote_plan", {"steps": [
                {"text": NAMES[stage], "tool": "generate_image", "arguments": args}
            ]})
        if phase == quote_phase + 1:
            return call(index, "generate_image", planned[stage])
        response = _last_tool_json(messages, "ids")
        assert response and len(response["ids"]) == 1 and response.get("submitted", True), response
        return call(index, "wait_generation", {"ids": response["ids"]})

    return respond
