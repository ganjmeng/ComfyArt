"""Frozen #1097 prompt and answers for the positive archived-media replay."""
import json
import re

from test_a_class_fullapp_e2e_911 import _calls, _last_tool_json, _messages_text, _reply

SKILL = "anim-2d"
BRIEF = "想把一段 5 秒的户外海边手冲咖啡实拍短视频转换成扁平 2D 赛璐璐卡通动画风格，保留镜头节奏与人物动作，整体暖阳清新日系手绘感，暂未上传原视频。"
UPLOAD_TEXT = "已上传源视频和两张参考图。primary-control.png 是主风格，corroborating-control.png 是辅助。保持静音。"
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
    "<Image 1> 是主风格，<Image 2> 是辅助。只迁移色块与线条。成片静音。"
)
ATTACHED_VIDEO = re.compile(r"\[Attached video (\d+)(?: \"([^\"]*)\")?: shape id ([^ ]+) — (\S+?)\.?(?:\s|\]|$)")
ATTACHED_IMAGE = re.compile(r"\[Attached image (\d+) \"([^\"]*)\": shape id (loose:\d+) — (\S+?)\.?(?:\s|\]|$)")


def scripted(state):
    def call(index, name, args):
        response = _calls((name, args))
        response["choices"][0]["message"]["tool_calls"][0]["id"] = f"anim2d-m21-{index}"
        return response

    def respond(messages, index):
        if index == 0:
            assert not ATTACHED_VIDEO.search(_messages_text(messages))
            return call(index, "ask_user", {"questions": QUESTIONS})
        if index == 1:
            answered = _last_tool_json(messages, "answers")
            assert answered and answered["answers"] == ANSWERS, json.loads(messages[-1]["content"])
            return _reply(ACK)
        if index == 2:
            text = _messages_text(messages)
            [matching] = [entry for entry in ATTACHED_VIDEO.findall(text)
                          if entry[2] == state["source"]["shape"]]
            number, filename, holder, src = matching
            assert (number, filename, src) == (state["source_position"], BASELINE["source_basename"], state["source"]["src"])
            assert ATTACHED_IMAGE.findall(text) == state["attachment_images"]
            args = {"skill": SKILL, "prompt": PROMPT, "ratio": "1:1", "duration": 5,
                    "generate_audio": False, "reference_videos": [holder], "reference_images": state["style_shapes"]}
            state["video_args"] = args
            return call(index, "quote_plan", {"steps": [{"tool": "generate_video", "text": TITLE, "arguments": args}]})
        if index == 3:
            return call(index, "generate_video", state["video_args"])
        if index == 4:
            start = _last_tool_json(messages, "ids")
            assert start and len(start["ids"]) == 1 and start.get("submitted", True)
            return call(index, "wait_generation", {"ids": start["ids"], "timeout_s": 1})
        assert index == 5
        done = _last_tool_json(messages, "results")
        assert done and done["status"] == "done"
        [placed] = done["results"]
        assert placed["placed"] and placed["generation_succeeded"]
        return _reply(RESULT)

    return respond
