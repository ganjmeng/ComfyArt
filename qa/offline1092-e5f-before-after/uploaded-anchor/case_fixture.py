"""The upload stands in for a user-owned single-state photo in this offline fixture."""
import json

from test_a_class_fullapp_e2e_911 import _attached, _calls, _last_tool_json, _reply

SKILL = "before-after"
BRIEF = (
    "请为木语工坊 KIGU 制作一张白橡木书桌翻新前后对比的静态图片。上传的是同一张书桌已经翻新后的实拍，"
    "保留它作为右侧「翻新后」锚点，只派生一张左侧「翻新前」：桌面有日常磨损、轻微水印和细划痕。"
    "保持相同机位、窗边侧光、木纹走向和陶瓷笔筒摆位。请先确认成品画幅和品牌署名。"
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
    question("ratio", "请选择静态成品的输出画幅。", ["3:2 横版", "16:9 横版", "1:1 方版"]),
    question("copy", "成品的标签是否加品牌署名？",
             ["仅保留状态标注", "加品牌名「木语工坊 KIGU」", "品牌名 + 工艺说明"]),
]
ANSWERS = {key: {"selected": ["B"]} for key in ("ratio", "copy")}
NAMES = ["翻新前派生图", "左右等分静态对比"]
RATIOS = ["1:1", "16:9"]
SIZES = [(2048, 2048), (2048, 1152)]
PROMPTS = [
    "唯一参考是用户上传的翻新后实拍。只派生对应翻新前的一张单态图，保留相同书桌机位、窗边侧光、木纹走向与陶瓷笔筒摆位。仅将表面改成日常磨损、轻微水印和细划痕。",
    "成品左右等分，左侧用引用 2 的派生图写「翻新前」，右侧用引用 1 的用户上传原件写「翻新后」。右侧保持用户上传的实拍构图，不重画锚点。克制品牌署名「木语工坊 KIGU」。",
]
RESULT = "已交付静态对比图，保留你上传的翻新后照片与派生的翻新前图。请放大核对中文标注。"


def scripted(state):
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
                                "refs": refs, "ref_modes": ["content"] * len(refs)})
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
            return call(index, "generate_image", planned[stage])
        response = _last_tool_json(messages, "ids")
        assert response and len(response["ids"]) == 1 and response.get("submitted", True), response
        return call(index, "wait_generation", {"ids": response["ids"]})

    return respond
