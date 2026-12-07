"""Frozen before-after case, resumed using an imported paid After in a fresh session."""
import json

from test_a_class_fullapp_e2e_911 import _attached, _calls, _last_tool_json, _reply

SKILL = "before-after"
BRIEF = (
    "请为原创家居木器养护品牌 木语工坊（KIGU） 制作一张老旧白橡木书桌台面翻新前后对比视觉图（静态图片型，暂不做滑动视频）："
    "左侧 Before 为使用 8 年的旧白橡木桌面，表面暗沉泛黄、有明显水渍环印与细密划痕；右侧 After 为经打磨与哑光木蜡油养护后的同一张书桌台面，"
    "表面均匀温润哑光、水渍与划痕消失。要求左右严格保持同一机位、同一窗边自然侧光、同一木纹走向与同一陶瓷笔筒摆位，"
    "对比真实公平、无夸张滤镜，附克制中文「翻新前 / 翻新后」标注。暂无现成实拍图。"
    "附图是上一步生成的翻新后基准图，是效果示意。以它为唯一内容参考，只派生一张对应的翻新前单态图，等待检查后再合成终稿。"
)
PROVENANCE = {
    "issue": "https://github.com/ganjmeng/ComfyArt/issues/1091",
    "case": "supplementary photo-input branch",
    "upload_role": "After, right",
}


def question(key, prompt, choices):
    return {
        "id": key, "prompt": prompt,
        "options": [{"id": letter, "label": choice} for letter, choice in zip("ABC", choices, strict=True)],
        "allow_other": True, "preselect": False,
    }


QUESTIONS = [
    question("ratio", "这张前后对比视觉用哪种输出画幅？", ["3:2 横版", "16:9 横版", "1:1 方版"]),
    question("copy", "除「翻新前 / 翻新后」之外，图上还需要出现哪些文字？",
             ["只保留两个状态标注", "加品牌名「木语工坊 KIGU」", "品牌名 + 工艺说明"]),
    question("disclosure", "目前没有实拍图，这张属于效果示意。图上是否加一行极小的说明？",
             ["加「效果示意 · 非实拍」", "不加任何说明", "加「模拟效果图，仅供参考」"]),
]
ANSWERS = {key: {"selected": [letter]} for key, letter in zip(("ratio", "copy", "disclosure"), "BBA", strict=True)}
NAMES = ["翻新前派生图"]
RATIOS = ["1:1"]
SIZES = [(2048, 2048)]
PROMPTS = [
    "以唯一参考的白橡木桌为基准，在同一画面中呈现桌面日常使用八年的状态。只改上方水平木板的表面，原浅暖白橡木底色和连续清晰的木纹完整可辨。受光处仍是浅金橡木色，表面泛淡淡的灰黄，哑光稍有不均。桌面中央加两三个半透明发白的自然旧杯印，杯印顺桌面透视并透出木纹，带几条不抢眼的细划痕。保持参考图桌裙、方桌腿、地板、墙、窗框、原日光条带和杯影。保持陶瓷笔筒、三支铅笔与杯脚旁的小深痕原位。机位和物件比例保持，单张自然无字摄影。",
]
RESULT = "已交付对应的翻新前单态图，保留导入的翻新后基准。待检查两张原图再制作最终对比。"


def scripted(state, generation_options=None, native_action="start"):
    planned, trace = [], []
    state.update(planned=planned, fixture_trace=trace)

    def call(index, name, args):
        trace.append({"model_step": index, "tool": name, "arguments": args})
        result = _calls((name, args))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"before-after-upload-{index}"
        return result

    def respond(messages, index):
        if index == 0:
            attachments = _attached(messages)
            assert len(attachments) == 1 and attachments[0]["id"] == state["upload"]["shape"], attachments
            state["attached"] = attachments
            state["placed"] = [{"shape_id": state["upload"]["shape"], "src": state["upload"]["src"]}]
            return call(index, "ask_user", {"questions": QUESTIONS})
        stage, phase = divmod(index - 1, 4)
        if index == 1:
            answer = json.loads(messages[-1]["content"])
            assert answer["answers"] == ANSWERS, answer
        if phase == 0:
            if stage:
                wait = _last_tool_json(messages, "results")
                assert wait and wait["status"] == "done" and len(wait["results"]) == 1, wait
                [item] = wait["results"]
                [shape] = item["shapes"]
                assert item["placed"] and item["generation_succeeded"], item
                assert shape not in [prior["shape_id"] for prior in state["placed"]]
                state["placed"].append({"shape_id": shape, "src": item["urls"][0]})
            if stage < len(NAMES):
                refs = [row["shape_id"] for row in state["placed"]]
                planned.append({"prompt": PROMPTS[stage], "skill": SKILL, "count": 1, "ratio": RATIOS[stage],
                                "refs": refs, "ref_modes": ["content"] * len(refs), **(generation_options or {})})
            return call(index, "update_plan", {"steps": [
                {"text": title, "status": "done" if i < stage else "active" if i == stage else "pending"}
                for i, title in enumerate(NAMES)
            ]})
        if stage == len(NAMES):
            return _reply(RESULT)
        if phase == 1:
            return call(index, "quote_plan", {"steps": [
                {"text": NAMES[stage], "tool": "generate_image", "arguments": planned[stage]}
            ]})
        if phase == 2:
            assert native_action == "start", "the planner cannot submit after Cancel"
            return call(index, "generate_image", planned[stage])
        response = _last_tool_json(messages, "ids")
        assert response and len(response["ids"]) == 1 and response.get("submitted", True), response
        return call(index, "wait_generation", {"ids": response["ids"]})

    return respond
