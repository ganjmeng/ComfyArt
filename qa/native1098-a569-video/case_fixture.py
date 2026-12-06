"""Fixed #1097 Lovart inputs and deterministic QA model responses."""
import json
import re

from test_a_class_fullapp_e2e_911 import _calls, _last_tool_json, _messages_text, _reply

SKILL = "anim-2d"
BRIEF = "想把一段 5 秒的户外海边手冲咖啡实拍短视频转换成扁平 2D 赛璐璐卡通动画风格，保留镜头节奏与人物动作，整体暖阳清新日系手绘感，暂未上传原视频。"
UPLOAD_TEXT = "已上传 5 秒实拍源视频，请按以上选择开始转换。"
BASELINE = {
    "issue": "https://github.com/ganjmeng/ComfyArt/issues/1097",
    "archive": "6303825f898bd028b581c18d3fcb0373381a148d",
    "left_confirmed": False,
    "source_basename": "M21.mp4",
    "source_sha256": "cf9baf6c2691cd806eb41ee449db42a50ec0338c89b86a0e8fe74598bf49eebb",
    "source_duration_format": 5.056,
    "source_duration_video_track": 5.041667,
    "source_pixels": [960, 960],
}
ACK = "已记录沿用技能内置风格锚点、静音输出。请上传源视频。"
TITLE = "源视频转绘 2D 赛璐璐 · 5 秒 · 静音"
RESULT = "已把这支静音转绘短片放到画布。"
REFUSED = "当前提交没有获得对应授权，未发起额外生成。"
INVALID_SHAPE = "shape:missing-M21-control"
QUOTE_REFUSALS = {"missing-ref-quote", "invalid-ref-quote"}
CONTRACT_MUTATIONS = {"changed-ref", "changed-audio"}
MISSING_SOURCE_CALLS = {"missing-both-controls", "missing-both-direct"}


def question(key, prompt, labels):
    return {
        "id": key, "prompt": prompt,
        "options": [{"id": letter, "label": label} for letter, label in zip("ABC", labels, strict=True)],
        "min_selections": 1, "max_selections": 1, "allow_other": True, "preselect": False,
    }


QUESTIONS = [
    question("style", "源视频还没上传，请先把 5 秒海边手冲咖啡实拍视频发给我。另外，风格方向想怎么定？",
             ["沿用技能内置风格锚点", "锚点基础上叠日系暖阳手感", "纯日系手绘插画风"]),
    question("audio", "成片的声音怎么处理？", ["保留原视频环境音", "静音输出", "由模型自行生成音轨"]),
]
ANSWERS = {"style": {"selected": ["A"]}, "audio": {"selected": ["B"]}}
PROMPT = (
    "<Video 1> 用作基底画面与动作来源。保留源视频镜头节奏、构图、人物动作与咖啡杯位置。"
    "只转绘为技能内置的扁平 2D 赛璐璐风格，粗黑描边、扁平哑光色块、极简阴影、几何色块背景。"
    "不迁移风格图中的无关人物、道具和水印。成片静音，不复用源声或生成音轨。"
)
ATTACHED_VIDEO = re.compile(r"\[Attached video (\d+)(?: \"([^\"]*)\")?: shape id ([^ ]+) — (\S+?)\.?(?:\s|\]|$)")


def scripted(state, *, mode):
    trace = []
    state["fixture_trace"] = trace

    def call(index, name, args):
        trace.append({"step": index, "tool": name, "arguments": args})
        result = _calls((name, args))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"anim2d-m21-{index}"
        return result

    def respond(messages, index):
        if index == 0:
            assert not ATTACHED_VIDEO.search(_messages_text(messages))
            if mode in MISSING_SOURCE_CALLS:
                args = {"prompt": "转绘用户的 5 秒实拍视频，保留原镜头节奏。", "ratio": "1:1", "duration": 5}
                if mode == "missing-both-direct":
                    return call(index, "generate_video", args)
                return call(index, "quote_plan", {"steps": [
                    {"tool": "generate_video", "text": "转绘实拍视频", "arguments": args},
                ]})
            return call(index, "ask_user", {"questions": QUESTIONS})
        if index == 1:
            if mode in MISSING_SOURCE_CALLS:
                return _reply("请上传源视频。")
            answered = json.loads(messages[-1]["content"])
            assert answered["answers"] == ANSWERS, answered
            return _reply(ACK)
        if index == 2:
            attached = ATTACHED_VIDEO.findall(_messages_text(messages))
            assert attached, messages[-1]
            [original] = [item for item in attached if item[2] == state["source"]["shape"]]
            n, filename, shape_id, src = original
            assert filename == BASELINE["source_basename"], attached
            if mode == "changed-ref":
                assert any(item[2] == state["alternative_source"]["shape"] for item in attached), attached
            else:
                assert n == "1", attached
            state["model_source"] = {"number": n, "filename": filename, "shape": shape_id, "src": src}
            args = {
                "skill": SKILL, "prompt": PROMPT.replace("<Video 1>", f"<Video {n}>"), "ratio": "1:1", "duration": 5,
                "generate_audio": False, "reference_videos": [shape_id],
            }
            if mode == "missing-ref-quote":
                args.pop("reference_videos")
            if mode == "invalid-ref-quote":
                args["reference_videos"] = [INVALID_SHAPE]
            state["video_args"] = args
            return call(index, "quote_plan", {"steps": [
                {"tool": "generate_video", "text": TITLE, "arguments": args}
            ]})
        if mode in QUOTE_REFUSALS or (mode in CONTRACT_MUTATIONS and index > 3):
            return _reply(REFUSED)
        if mode == "cancel":
            return _reply("已取消这次转换。")
        assert mode == "mock-continue" or mode in CONTRACT_MUTATIONS, "the frozen quote stays unconfirmed"
        if index == 3:
            args = state["video_args"].copy()
            if mode == "changed-ref":
                args["reference_videos"] = [state["alternative_source"]["shape"]]
            if mode == "changed-audio":
                args["generate_audio"] = True
            return call(index, "generate_video", args)
        if index == 4:
            result = _last_tool_json(messages, "ids")
            assert result and len(result["ids"]) == 1 and result.get("submitted", True), result
            return call(index, "wait_generation", {"ids": result["ids"]})
        assert index == 5, index
        result = _last_tool_json(messages, "results")
        assert result and result["status"] == "done" and len(result["results"]) == 1, result
        [placed] = result["results"]
        assert placed["placed"] and placed["generation_succeeded"]
        [shape] = placed["shapes"]
        state["placed"] = {"shape": shape, "src": placed["urls"][0]}
        return _reply(RESULT)

    return respond
