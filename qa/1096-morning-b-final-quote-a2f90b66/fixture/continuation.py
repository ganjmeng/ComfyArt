"""A direction-B continuation from the archived same-source Morning Isle board."""
import json

from case_fixture import BRIEF, COPY, SKILL, STAGE_TITLES, direction_card, intake
from test_a_class_fullapp_e2e_911 import _attached, _calls


PINS = {
    "head": "a2f90b669d8188898140be9bc0967149b469a2b2",
    "tree": "8615a5f6c064322088e3a022e6bcf7a49603890c",
    "dist": "beca1a027a80cf6b81d67917345eb996fc0692bc",
    "main": "9db927553255a86a232e4efd698da977db7cac9e",
}
BOARD_PIXELS = (1568, 2352)
BOARD_SHA = "6a9e987715b679c538a0fac9469d6cb76e984dc90cb90eb40dbbcb6efb97d6d8"
BOARD_ORIGINAL_SHA = "c51e2ce90d90c065a903c735b5c92f742b8524532fdc8c63720dc242fe815781"
BOARD_RECEIPT_SHA = "9259bd439fb1b7d6c9800457d8dfc4e8f9340821cf1260368f5f837cd49965f6"
B_RECEIPT_SHA = "92764810a7b409cf8774edb9d1c7cd5a3b6e5838e3628d648fbbe13ae3082c9b"
B_PAID_SHA = "646d63ec152d8fd5f6a091d19484ec58d4476112785a5c9714f461bf52767316"
B_CANVAS_SHA = "e12730dcba5cbfa061e4c0a1ff30657d15e108651e78628ac821a46b548536f3"
LOVART_SHA = "43a16eb69de0bafd7f24553b6b5eb79cee3b005951e00fd4bdfeee729ef7e035"
MODEL = "openai/gpt-image-2.6-flare/edit"
TIER = {"resolution": "2k", "aspect_ratio": "21:9", "images": ["ref-1"]}
FINAL_PIXELS = (2048, 878)
PROMPT = (
    "只沿用已落画布的原方向板中段方案 B，只做一张 21:9 官网首页 Hero 终稿。"
    "保留俯拍海面、居中超大主标、同款海盐柚子冷萃瓶与原纸质双语纯文字瓶标。"
    "保留图中的光线方向、海风胶片调性、文案层级及画面裁切安全区。"
    "不要把 A 或 C 的主体摆位混入 B，不加徽记、额外品名、容量或图形标。"
    + COPY
)
ANSWERS = intake()[1]


def native_plan(state):
    state["fixture_trace"] = []

    def tool(index, name, args):
        state["fixture_trace"].append({"step": index, "tool": name, "arguments": args})
        reply = _calls((name, args))
        reply["choices"][0]["message"]["tool_calls"][0]["id"] = f"morning-isle-final-b-{index}"
        return reply

    def respond(messages, index):
        if index == 0:
            [attached] = _attached(messages)
            assert attached["id"] == state["board"]["shape"] and attached["src"] == state["board"]["src"]
            return tool(index, "update_plan", {"steps": [
                {"text": STAGE_TITLES[0], "status": "done"}, {"text": STAGE_TITLES[1], "status": "pending"},
            ]})
        if index == 1:
            return tool(index, "ask_user", direction_card(state["board"]))
        if index == 2:
            answer = json.loads(messages[-1]["content"])
            assert answer["selected"] == ["B"], answer
            return tool(index, "update_plan", {"steps": [
                {"text": STAGE_TITLES[0], "status": "done"}, {"text": STAGE_TITLES[1], "status": "active"},
            ]})
        assert index == 3, "Cancel must stop without invoking generation"
        shaped = {"skill": SKILL, "ratio": "21:9", "count": 1, "stage": 2, "prompt": PROMPT,
                  "refs": [state["board"]["shape"]], "ref_modes": ["content"]}
        return tool(index, "quote_plan", {"steps": [
            {"tool": "generate_image", "text": STAGE_TITLES[1], "arguments": shaped},
        ]})

    return respond
