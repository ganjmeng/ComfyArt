"""Fixed #1093 brief and scripted upstream responses, scoped to the QA fixture."""
from test_a_class_fullapp_e2e_911 import _attached, _calls, _last_tool_json, _reply

SKILL = "logo-abstract"
BRIEF = (
    "请将这张窗边白橡木书桌与陶瓷笔筒的照片，提炼为纯白底色、黑白单色的几何极简抽象图形 LOGO，"
    "用于原创家居工作室 木语工坊（KIGU） 品牌标识；保留窗框、桌角斜线与圆柱笔筒的核心空间几何关系，"
    "去掉写实纹理与阴影，先只出纯图形不加文字。"
)
BASELINE = {
    "issue": "https://github.com/ganjmeng/ComfyArt/issues/1093",
    "lovart_revision": "b1216744c54e213d80b9fd7e252c20f56f7a12da",
    "source_revision": "79aacfe4d43ae68f94a0772d852c7850c7779ccf",
    "source_git_blob": "0c77aaa617d698055330574ea5d145adb966ca9d",
    "source_sha256": "8fbf521622f6e3fb8aca6bfaf406e5db555d99a87ae2c7583457cfa62a7319b1",
    "source_pixels": [2048, 2048],
}
ASK = {
    "id": "source", "prompt": "请提供要提炼为标志的原始照片。你希望怎样继续？",
    "options": [
        {"id": "A", "label": "我会上传窗边书桌的源图"},
        {"id": "B", "label": "暂时没有照片，先保留需求"},
    ],
    "allow_other": True, "preselect": False,
}
PROMPT = (
    "参照已上传的窗边白橡木书桌与陶瓷笔筒照片。纯白底，黑白单色，极简扁平几何。"
    "保留左上窗框、桌角斜线、右侧圆柱笔筒三者的空间关系，以负空间隔开。"
    "去掉木纹、写实光影、渐变和多余细节。只画图形，禁止出现文字与字标。"
)
TITLE = "照片提炼几何极简标志"
RESULT = "标志已放到画布。保留了窗框、桌角斜线和圆柱笔筒的空间关系。后续可以进一步减法、加字标或检查反白适配。"


def scripted(state, *, has_source):
    trace = []
    state["fixture_trace"] = trace

    def call(index, name, args):
        trace.append({"step": index, "tool": name, "arguments": args})
        result = _calls((name, args))
        result["choices"][0]["message"]["tool_calls"][0]["id"] = f"logo-abstract-{index}"
        return result

    def respond(messages, index):
        if index == 0:
            attached = _attached(messages)
            state["model_attachments"] = attached
            if not has_source:
                assert not attached, attached
                return call(index, "ask_user", {"questions": [ASK]})
            [source] = attached
            assert source["id"] == state["source"]["shape"], source
            args = {"skill": SKILL, "prompt": PROMPT, "ratio": "1:1", "count": 1,
                    "refs": [source["id"]], "ref_modes": ["content"]}
            state["planned"] = args
            return call(index, "quote_plan", {"steps": [
                {"tool": "generate_image", "text": TITLE, "arguments": args}
            ]})
        assert has_source, "the fixture must stay paused until the user answers the missing-source ask"
        if index == 1:
            return call(index, "generate_image", state["planned"])
        if index == 2:
            result = _last_tool_json(messages, "ids")
            assert result and len(result["ids"]) == 1 and result.get("submitted", True), result
            return call(index, "wait_generation", {"ids": result["ids"]})
        assert index == 3, index
        response = _last_tool_json(messages, "results")
        assert response and response["status"] == "done" and len(response["results"]) == 1, response
        [placed] = response["results"]
        assert placed["placed"] and placed["generation_succeeded"], placed
        [shape] = placed["shapes"]
        state["placed"] = {"shape": shape, "src": placed["urls"][0]}
        return _reply(RESULT)

    return respond
