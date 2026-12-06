"""#1095 frozen texts and deterministic upstream responses for a loopback E2E."""
import json

from test_a_class_fullapp_e2e_911 import _attached, _calls, _last_tool_json, _reply

SKILL = "banner-design-director"
BRIEF = (
    "为原创精品咖啡品牌 晨屿咖啡（MORNING ISLE） 设计一张夏季限定『海盐柚子冷萃』新品上线横幅："
    "主标『一口海风入夏』，副标『海盐柚子冷萃 · 限时上新』，整体清爽明亮夏日海风胶片感；"
    "暂无现成产品实拍图，希望主体与文字在不同端展示裁切下保持清晰安全。"
)
BASELINE = {
    "issue": "https://github.com/ganjmeng/ComfyArt/issues/1095",
    "archive": "412ab2cc87bb65ea952c3fb7cac16bf1fe46b36b",
    "lovart_board_pixels": [1344, 2016],
    "lovart_board_sha256": "43a16eb69de0bafd7f24553b6b5eb79cee3b005951e00fd4bdfeee729ef7e035",
    "lovart_final_observed": False,
}
STAGE_TITLES = ["画幅与创意方向方案板", "官网首页 Hero 终稿"]
DIRECTION_PROMPT = "三个 21:9 Hero 横幅方向，选哪个进入正式出稿？"
RESULT = "已完成官网首页横幅终稿。请核对品牌字样、主副标、CTA 和实际投放时的裁切安全区。"


def make_question(key, prompt, options):
    return {
        "id": key, "prompt": prompt, "options": [
            {"id": letter, "label": label} for letter, label in zip("ABC", options, strict=True)
        ],
        "min_selections": 1, "max_selections": 1, "allow_other": True, "preselect": False,
    }


def intake(*, typed=False):
    questions = [
        make_question("placement", "这张新品横幅要投放在哪里？（决定画幅与裁切安全区）",
                      ["官网首页 Hero 宽屏", "桌面 21:9 + 移动 4:5 双版", "电商店铺首页横幅"]),
        make_question("brand_mark", "「晨屿咖啡 MORNING ISLE」的标识怎么处理？",
                      ["由我设计一枚文字型 Logo 一并出稿", "我有现成 Logo，稍后上传", "只要品牌名字文，不做标志图形"]),
        make_question("cta", "横幅上是否需要行动按钮（CTA）？",
                      ["需要：立即尝鲜", "需要：即刻入手", "不需要 CTA"]),
    ]
    answers = {"placement": {"selected": ["A"]}, "brand_mark": {"selected": ["C"]},
               "cta": {"selected": ["A"]}}
    if typed:
        questions = questions[1:]
        del answers["placement"]
    return questions, answers


def direction_card(board):
    options = [
        ("A", "方案 A：居中产品 + 左侧文案", "瓶身在右中，文案左对齐大留白。"),
        ("B", "方案 B：超大字主标 + 海面瓶身", "主标横贯中部，俯拍海面。"),
        ("C", "方案 C：地平线错构图 + 右对齐文案", "礁石在左，天空留白托住文案。"),
        ("D", "三个方向各出一张终稿", "同一品牌系统下三张独立 21:9 Hero 横幅。"),
    ]
    return {
        "prompt": DIRECTION_PROMPT, "preselect": False, "allow_other": True,
        "min_selections": 1, "max_selections": 1,
        "options": [{"id": letter, "label": label, "description": text, "image_url": board["src"]}
                    for letter, label, text in options],
    }


COPY = "仅用原字文「晨屿咖啡 MORNING ISLE」「一口海风入夏」「海盐柚子冷萃 · 限时上新」「立即尝鲜」。"
BOARD = {
    "skill": SKILL, "stage": 1, "ratio": "2:3", "count": 1,
    "prompt": (
        '一张纵向三方向概念板，各方向都是独立的 21:9 官网横幅构图。A 是右中瓶与左侧缓冲留白，'
        'B 是俯拍海面与居中主标，C 是左侧礁石和右上留白。海盐柚子冷萃、清爽明亮夏日海风胶片感；'
        '三方向的产品和调性一致，所有文字、按钮与主体留足跨端裁切安全区。' + COPY
    ),
}


def scripted(state, *, mode):
    questions, expected = intake(typed=mode == "final-conflict")
    trace = []
    state["fixture_trace"] = trace

    def call(index, name, args):
        trace.append({"step": index, "tool": name, "arguments": args})
        result = _calls((name, args))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"morning-isle-{index}"
        return result

    def plan(index, active):
        return call(index, "update_plan", {"steps": [
            {"text": title, "status": "done" if i < active else "active" if i == active else "pending"}
            for i, title in enumerate(STAGE_TITLES)
        ]})

    def save_placed(messages):
        wait = _last_tool_json(messages, "results")
        assert wait and wait["status"] == "done" and len(wait["results"]) == 1, wait
        [item] = wait["results"]
        assert item["placed"] and item["generation_succeeded"], item
        [shape] = item["shapes"]
        return {"shape": shape, "src": item["urls"][0]}

    def wait_latest(index, messages):
        result = _last_tool_json(messages, "ids")
        assert result and len(result["ids"]) == 1 and result.get("submitted", True), result
        return call(index, "wait_generation", {"ids": result["ids"]})

    def respond(messages, index):
        if index == 0:
            assert not _attached(messages)
            return call(index, "ask_user", {"questions": questions})
        if index == 1:
            answers = json.loads(messages[-1]["content"])
            assert answers["answers"] == expected, answers
            return plan(index, 0)
        if index == 2:
            return call(index, "quote_plan", {"steps": [{"tool": "generate_image", "text": STAGE_TITLES[0], "arguments": BOARD}]})
        if index == 3:
            return call(index, "generate_image", BOARD)
        if index == 4:
            return wait_latest(index, messages)
        if index == 5:
            state["board"] = save_placed(messages)
            return call(index, "ask_user", direction_card(state["board"]))
        assert mode in ("final", "same-item", "final-conflict"), "the frozen comparison stops with direction unselected"
        if index == 6:
            answers = json.loads(messages[-1]["content"])
            assert answers["selected"] == ["A"], answers
            state["final_args"] = {
                "skill": SKILL, "stage": 2, "ratio": "16:9" if mode == "final-conflict" else "21:9", "count": 1,
                "refs": [state["board"]["shape"]], "ref_modes": ["content"],
                "prompt": "以方案板 A 为终稿参考，右中放瓶，左侧同层级文案与 CTA，保留宽屏安全区。仅交付一张官网 Hero 横幅。" + COPY,
            }
            if mode == "same-item":
                return call(index, "get_canvas", {})
            return plan(index, 1)
        if index == 7:
            return call(index, "quote_plan", {"steps": [
                {"tool": "generate_image", "text": STAGE_TITLES[1], "arguments": state["final_args"]}
            ]})
        if index == 8:
            return call(index, "generate_image", state["final_args"])
        if index == 9:
            return wait_latest(index, messages)
        if index == 10:
            state["final"] = save_placed(messages)
            return plan(index, 2)
        return _reply(RESULT)

    return respond
