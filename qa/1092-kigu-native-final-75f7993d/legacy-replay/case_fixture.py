"""KIGU Final replay with the accepted After and Before as fixed native references."""
from test_a_class_fullapp_e2e_911 import _attached, _calls, _last_tool_json, _reply

SKILL = "before-after"
NAMES = ["左右等分静态对比"]
RATIOS = ["16:9"]
SIZES = [(2048, 1152)]
LABELS = ("翻新前", "翻新后", "木语工坊 KIGU", "效果示意 · 非实拍")
BRIEF = (
    "请延续已确认的木语工坊 KIGU 白橡木书桌台面翻新对比。两张单态效果示意均已验收，文件一是翻新后，文件二是轻微旧痕的翻新前。"
    "请只做一张 16:9 的静态左右等分终稿。左侧翻新前，右侧翻新后。保留相同机位、自然窗边侧光、木纹走向和陶瓷笔筒摆位。"
    "沿用已确认的文字：翻新前、翻新后、木语工坊 KIGU、效果示意 · 非实拍。暂不做滑动视频。"
)
TRANSPORT_BRIEF = BRIEF.replace(
    "两张单态效果示意均已验收", "单态效果均已验收",
).replace(
    "请只做一张 16:9 的静态左右等分终稿", "请只生成一张图，作为 16:9 的静态左右等分终稿",
)
PROMPTS = [
    "以两张已验收的效果示意为唯一内容参考，按 16:9 横版左右等分构图。"
    "引用 1 是翻新后，放右侧；引用 2 是翻新前，放左侧。保持原样光线、木纹、机位、景别与同一只陶瓷笔筒。"
    "双边以相同尺度和相同机位裁切，不能把左右做成不同照片演绎。保留左侧轻微旧痕和右侧自然哑光，避免夸大差值。"
    "只按原文排四处中文文字：「翻新前」在左侧，「翻新后」在右侧，克制品牌署名「木语工坊 KIGU」，"
    "以及小而可读的说明「效果示意 · 非实拍」。无箭头、功效数字或营销元素。"
]
RESULT = "已交付一张静态前后对比图，两张经核对的单态基准仍留在画布。"


def scripted(state, generation_options, native_action):
    trace = []
    state["fixture_trace"] = trace

    def call(index, name, args):
        trace.append({"model_step": index, "tool": name, "arguments": args})
        reply = _calls((name, args))
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"kigu-final-{index}"
        return reply

    def respond(messages, index):
        if index == 0:
            attached = _attached(messages)
            assert [item["id"] for item in attached] == [item["shape"] for item in state["inputs"]]
            state["placed"] = [{"shape_id": item["shape"], "src": item["src"]} for item in state["inputs"]]
            state["planned"] = {"prompt": PROMPTS[0], "skill": SKILL, "count": 1, "ratio": RATIOS[0],
                                "refs": [item["id"] for item in attached], "ref_modes": ["content", "content"],
                                **generation_options}
            return call(index, "update_plan", {"steps": [{"text": NAMES[0], "status": "active"}]})
        if index == 1:
            return call(index, "quote_plan", {"steps": [
                {"text": NAMES[0], "tool": "generate_image", "arguments": state["planned"]}
            ]})
        if index == 2:
            assert native_action == "start", "Final may not submit after Cancel"
            return call(index, "generate_image", state["planned"])
        if index == 3:
            result = _last_tool_json(messages, "ids")
            assert result and len(result["ids"]) == 1 and result.get("submitted", True), result
            return call(index, "wait_generation", {"ids": result["ids"]})
        if index == 4:
            wait = _last_tool_json(messages, "results")
            [row] = wait["results"]
            [shape] = row["shapes"]
            assert wait["status"] == "done" and row["placed"] and row["generation_succeeded"], wait
            assert shape not in {item["shape_id"] for item in state["placed"]}
            state["placed"].append({"shape_id": shape, "src": row["urls"][0]})
            return call(index, "update_plan", {"steps": [{"text": NAMES[0], "status": "done"}]})
        assert index in {5, 6}
        if index == 6:
            trace.append({"model_step": index, "fixture_response": "stop_without_extra_output"})
        return _reply(RESULT)

    return respond
