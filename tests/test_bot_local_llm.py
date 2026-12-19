from __future__ import annotations

import os
import json
import pytest

from ComfyArt.bot import lms
from ComfyArt.bot.guide import CORE_MCP_TOOLS
from ComfyArt.bot.local_llm import LocalLlmProvider, _user_content
from ComfyArt.bot.providers import BotEvent, TurnHandle, TurnRequest


class TestConfig:
    async def test_probe_without_url(self):
        provider = LocalLlmProvider(base_url=lambda: "")
        st = await provider.probe()
        assert st.available is False
        assert "Settings" in st.detail

    async def test_send_without_url(self):
        provider = LocalLlmProvider(base_url=lambda: "")
        result = await provider.send(
            TurnRequest(chat_id="c", user_text="hi",
                        mcp_endpoint="http://x/mcp"),
            _collect([]), TurnHandle())
        assert "endpoint" in result.error

    def test_stateless_caps(self):
        caps = LocalLlmProvider(base_url=lambda: "http://x/v1").capabilities()
        assert caps.stateful is False
        assert caps.attachments is True

    def test_api_key_from_env_only(self, monkeypatch):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        assert "Authorization" not in provider._api_headers()
        monkeypatch.setenv("COMFYART_LOCAL_LLM_API_KEY", "local")
        assert provider._api_headers()["Authorization"] == "Bearer local"


class TestUserContent:
    def test_plain_string_without_attachments(self):
        assert _user_content("hi", None) == "hi"
        assert _user_content("hi", [{"media_type": "image/jpeg"}]) == "hi"

    def test_multimodal_parts_with_attachments(self):
        content = _user_content("what is this?", [
            {"data": "QUJD", "media_type": "image/jpeg"},
            {"data": "REVG"},
        ])
        assert content[0] == {"type": "text", "text": "what is this?"}
        assert content[1]["image_url"]["url"] == "data:image/jpeg;base64,QUJD"
        assert content[2]["image_url"]["url"] == "data:image/jpeg;base64,REVG"


class TestHistory:
    def test_roles_and_order(self):
        history = [
            {"role": "user", "text": "q1"},
            {"role": "assistant", "text": "a1"},
            {"role": "tool", "text": "ignored"},
            {"role": "user", "text": ""},
        ]
        msgs = LocalLlmProvider._history_messages(history)
        assert msgs == [
            {"role": "user", "content": "q1"},
            {"role": "assistant", "content": "a1"},
        ]

    def test_under_default_window_keeps_every_turn(self):
        # #234: the fixed 16_000-character chop is gone. Four ~9k-token messages
        # still fit in 70% of the 270k fallback, so the recent ones are not dropped.
        history = [{"role": "user", "text": f"m{i}" + "x" * 9000}
                   for i in range(4)]
        msgs = LocalLlmProvider._history_messages(history)
        assert [m["content"][:2] for m in msgs] == ["m0", "m1", "m2", "m3"]

    def test_none_history(self):
        assert LocalLlmProvider._history_messages(None) == []


class TestToolPlumbing:
    def test_build_tools_shape(self):
        from ComfyArt.api.mcp_tools.bot_tools import ASK_USER_SCHEMA

        preview = {"name": "view_canvas", "description": "Preview pixels."}
        tools = LocalLlmProvider._build_tools([
            {"name": "get_canvas", "description": " d ",
             "inputSchema": {"type": "object", "properties": {}}},
            {"name": "bare"},
            {"name": "ask_user", "inputSchema": ASK_USER_SCHEMA},
            preview,
        ])
        assert tools[3]["function"]["description"].startswith("Preview pixels. Only the latest 2 tool screenshots")
        assert preview["description"] == "Preview pixels."
        assert tools[0]["function"]["name"] == "get_canvas"
        assert tools[0]["function"]["description"] == "d"
        assert tools[1]["function"]["parameters"] == {
            "type": "object", "properties": {}}

        params = tools[2]["function"]["parameters"]
        assert "anyOf" in ASK_USER_SCHEMA and "anyOf" not in params
        choice, free_text = params["properties"]["questions"]["items"]["anyOf"]
        assert choice["properties"]["options"]["minItems"] == 2
        assert free_text["properties"]["allow_other"]["const"] is True

    async def test_list_tools_filters_to_core(self, monkeypatch):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")

        async def fake_request(session, method, url, *, headers,
                               json_body=None, timeout=120):
            return {"result": {"tools": [
                {"name": "get_canvas"}, {"name": "generate_image"},
                {"name": "not_a_registered_tool"}, {"name": "update_shapes"},
            ]}}

        monkeypatch.setattr(provider, "_request_json", fake_request)
        tools = await provider._mcp_list_tools(None, "http://x/mcp")
        assert [t["name"] for t in tools] == [
            "get_canvas", "generate_image", "update_shapes"]
        assert all(t["name"] in CORE_MCP_TOOLS for t in tools)


class TestWaitLoop:
    async def test_slices_until_done(self, monkeypatch):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        calls = []

        async def fake_call(session, endpoint, name, arguments):
            assert name == "wait_generation"
            calls.append(dict(arguments))
            if len(calls) < 3:
                return json.dumps({"status": "running"}), []
            return json.dumps({"status": "done", "results": []}), []

        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        monkeypatch.setattr(lms, "lms_bin", lambda: "")
        raw = await provider._wait_stage_done(
            None, "http://x/mcp", {"ids": ["shape:a"]}, "m", TurnHandle())
        assert json.loads(raw)["status"] == "done"
        assert len(calls) == 3
        assert calls[0]["timeout_s"] == 170


class TestAgentLoop:
    def test_crop_sheet_preserves_scale_or_falls_back(self):
        import base64
        import io
        from PIL import Image
        from ComfyArt.api.bot_media import planner_crop_sheet

        def png(width, height=800):
            data = io.BytesIO()
            Image.new("RGB", (width, height)).save(data, "PNG")
            return data.getvalue()

        order, url, sizes = planner_crop_sheet(png(780), png(780))
        assert sizes == [(780, 800)] * 2
        assert order == "left to right"
        assert Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))).size == (1568, 800)
        assert planner_crop_sheet(png(781), png(780)) is None
        assert planner_crop_sheet(*[png(517)] * 3)[0] == "left to right"
        assert planner_crop_sheet(*[png(518)] * 3) is None
        order, url, sizes = planner_crop_sheet(*[png(780, 780)] * 3)
        assert order == "top left, top right, bottom left"
        assert sizes == [(780, 780)] * 3
        assert Image.open(io.BytesIO(base64.b64decode(url.split(",")[1]))).size == (1568, 1568)
        assert planner_crop_sheet(*[png(781, 781)] * 3) is None

    def test_crop_labels_use_planner_pixels_and_reject_a_changed_grid(self):
        import base64
        import io
        from PIL import Image
        from ComfyArt.bot.local_llm import _review_sheet

        def crop(i, width, source=2048):
            buf = io.BytesIO()
            Image.new("RGB", (width, 256)).save(buf, "PNG")
            key = ("shape:art", source, 256, 0, 0, width, 256)
            url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
            return dict(id=str(i), review_crop=(key, url))

        pair = [crop(0, 2048), crop(1, 128)]
        assert "2048x256 at 1568x196" in _review_sheet(pair)["content"][0]["text"]
        assert _review_sheet([*pair, crop(2, 64, source=1024)]) is None

    async def test_parallel_review_keeps_thumbnail_with_medium_and_native_detail(self, monkeypatch):
        import base64
        import io
        from PIL import Image

        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        calls = [_tc(i, "view_canvas", dict(ids=["shape:print"], max_px=limit,
                                           crop=dict(x=0, y=0, width=w, height=2 * w)))
                 for i, (limit, w) in enumerate([(32, 128), (96, 128), (256, 40)])]
        requests = []

        async def request(session, method, url, *, headers, json_body=None, timeout=120):
            if not url.endswith("/chat/completions"):
                return {"result": {"tools": [{"name": "view_canvas"}]}}
            requests.append(json_body["messages"])
            batch = calls if len(requests) == 1 else []
            return {"choices": [{"message": {"content": "" if batch else "done", "tool_calls": batch}}]}

        async def crop(session, endpoint, name, args):
            h = min(args["max_px"], args["crop"]["height"])
            buf = io.BytesIO()
            Image.new("RGB", (h // 2, h), {32: "red", 96: "lime", 80: "blue"}[h]).save(buf, "PNG")
            data = dict(id="shape:print", source_width=128, source_height=256,
                        width=h // 2, height=h, crop=args["crop"])
            return json.dumps(data), ["data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()]

        monkeypatch.setattr(provider, "_request_json", request)
        monkeypatch.setattr(provider, "_mcp_call_tool", crop)
        turn = TurnRequest(chat_id="proof", user_text="[Review: ON]\n\nCheck the printed material.",
                           mcp_endpoint="http://x/mcp", model="m1")
        result = await provider.send(turn, _collect([]), TurnHandle())
        assert not result.error and len(requests) == 2
        assert [m["tool_call_id"] for m in requests[-1] if m["role"] == "tool"] == [c["id"] for c in calls]
        [parts] = [m["content"] for m in requests[-1] if m["role"] == "user" and isinstance(m["content"], list)]
        caption = parts[0]["text"]
        assert "128x256 at 16x32" in caption and "128x256 at 48x96" in caption and "40x80" in caption
        with Image.open(io.BytesIO(base64.b64decode(parts[1]["image_url"]["url"].split(",")[1]))) as im:
            assert im.size == (120, 96)
            for i, x in enumerate((8, 48, 100)):
                assert im.getpixel((x, 16))[i] > 230

    @pytest.mark.parametrize("review,comparison", [(False, "ac"), (True, "ac"), (True, "ca")])
    async def test_paired_crops_keep_previous_details_at_preview_scale(self, monkeypatch, review, comparison):
        import base64
        import io
        from PIL import Image, ImageDraw

        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        requests, reads = [], []

        async def request(session, method, url, *, headers, json_body=None, timeout=120):
            if not url.endswith("/chat/completions"):
                return {"result": {"tools": [{"name": "view_canvas"}, {"name": "get_canvas"}]}}
            requests.append(json_body)
            # Labels, then headings. Compare an older label with a new one, then revisit its partner.
            calls = []
            for key in ("ab", "ab", comparison, "b", "")[len(requests) - 1]:
                y = 0 if len(requests) == 2 else 96
                args = dict(ids=["shape:" + key], crop=dict(x=0, y=y, width=160, height=64))
                call_id = "bad\nlabel" if key == "b" else f"{key}{len(requests)}"
                calls.append(dict(id=call_id, type="function",
                                  function=dict(name="view_canvas", arguments=json.dumps(args))))
            if len(requests) == 3 and comparison == "ca":
                calls.insert(1, dict(id="context", type="function", function=dict(name="get_canvas", arguments="{}")))
            return {"choices": [{"message": dict(content="" if calls else "done", tool_calls=calls)}]}

        async def crop(session, endpoint, name, args):
            if name == "get_canvas":
                return "{}", []
            target = args["ids"][0]
            reads.append(target)
            data = io.BytesIO()
            im = Image.new("RGB", (160, 64), "red" if target.endswith("a") else "blue")
            # A legitimate repeat is evidence of a shape, never a spelling verdict.
            draw = ImageDraw.Draw(im)
            for x in (8, 36):
                draw.rectangle((x, 16, x + 19, 35), outline="white", width=3)
            if target.endswith("b"):
                draw.rectangle((41, 21, 50, 30), fill="white")
            im.save(data, "PNG")
            reply = dict(id=target, source_width=160, source_height=160, width=160, height=64, crop=args["crop"])
            return json.dumps(reply), ["data:image/png;base64," + base64.b64encode(data.getvalue()).decode()]

        monkeypatch.setattr(provider, "_request_json", request)
        monkeypatch.setattr(provider, "_mcp_call_tool", crop)
        user = ("[Review: ON]\n\n" if review else "") + "Read the labels and headings."
        result = await provider.send(TurnRequest(chat_id="labels", user_text=user, mcp_endpoint="http://x/mcp",
                                                 model="m1"), _collect([]), TurnHandle())
        assert not result.error
        rows = [m["content"] for m in requests[2]["messages"][2:] if m["role"] == "user"
                and m["content"][1]["type"] == "image_url"]
        assert len(rows) == 2
        replies = [json.loads(m["content"]) for m in requests[2]["messages"] if m["role"] == "tool"]
        assert len(replies) == 4
        assert [r["similar_marks"] for r in replies if "similar_marks" in r] == (
            [dict(x=8, y=y, next_x=36, width=20, height=20) for y in (112, 16)] if review else [])
        if review:
            for index, ((caption, part), y) in enumerate(zip(rows, [96, 0]), 1):
                assert f"tool_call_id=a{index}" in caption["text"] and "Tool call #2" in caption["text"]
                assert "bad" not in caption["text"]
                assert caption["text"].endswith(f"shape:a (0,{y}) 160x64, shape:b (0,{y}) 160x64")
                panel = Image.open(io.BytesIO(base64.b64decode(part["image_url"]["url"].split(",")[1])))
                assert panel.size == (160, 136)
                assert panel.getpixel((80, 32))[0] > 240 and panel.getpixel((80, 104))[2] > 240
            batch = requests[3]["messages"]
            visible = [m["content"] for m in batch[2:] if m["role"] == "user"
                       and m["content"][1]["type"] == "image_url"]
            assert len(visible) == 2 and visible[0] == rows[0]
            assert "shape:c (0,96)" in visible[1][0]["text"]
            ids = ["a3", "c3"] if comparison == "ac" else ["c3", "context", "a3"]
            replies = batch[-(len(ids) + 2):-2]
            assert [m["tool_call_id"] for m in replies] == ids
            assert "1/2" in replies[ids.index("a3")]["content"]
        assert reads == ["shape:" + key for key in ("ababc" if review else "ababacb")]

    @pytest.mark.parametrize("review", [False, True], ids=["review-off", "review-on"])
    @pytest.mark.parametrize(("targets", "widths", "sheets", "batches"), [
        ("aaabb", [64] * 5, [(0, 1, 2), (3, 4)], [1] * 5),
        ("aaabbb", [64] * 6, [(0, 1, 2), (3, 4, 5)], [2, 1, 1, 2]),
        ("abc", [64, 80, 96], [(0, 1, 2)], [1] * 3),
        ("aba", [64, 80, 96], [(0, 1), (2,)], [1] * 3),  # A changed size between reads.
    ])
    async def test_serial_canvas_crops_keep_two_ordered_review_sheets(self, monkeypatch, review, targets, widths, sheets, batches):
        import base64
        import io
        from PIL import Image

        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        requests = []
        colors = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (255, 0, 255), (0, 255, 255)]
        calls = [_tc(i, "view_canvas", dict(ids=["shape:" + target], crop=dict(x=i, y=0, width=32, height=24)))
                 for i, target in enumerate(targets)]

        async def request(session, method, url, *, headers, json_body=None, timeout=120):
            if not url.endswith("/chat/completions"):
                return {"result": {"tools": [{"name": "view_canvas"}]}}
            i = len(requests)
            requests.append(json_body["messages"])
            batch = calls[sum(batches[:i]):sum(batches[:i + 1])]
            return {"choices": [{"message": dict(content="" if batch else "done", tool_calls=batch)}]}

        async def crop(session, endpoint, name, args):
            data = io.BytesIO()
            Image.new("RGB", (32, 24), colors[args["crop"]["x"]]).save(data, "PNG")
            reply = dict(id=args["ids"][0], source_width=widths[args["crop"]["x"]], source_height=64,
                         width=32, height=24, crop=args["crop"])
            return json.dumps(reply), ["data:image/png;base64," + base64.b64encode(data.getvalue()).decode()]

        monkeypatch.setattr(provider, "_request_json", request)
        monkeypatch.setattr(provider, "_mcp_call_tool", crop)
        flag = "ON" if review else "OFF"
        turn = TurnRequest(chat_id="serial", user_text=f"[Review: {flag}]\n\nRead these crops.",
                           mcp_endpoint="http://x/mcp", model="m1")
        result = await provider.send(turn, _collect([]), TurnHandle())
        assert not result.error and len(requests) == len(batches) + 1
        assert [m["tool_call_id"] for m in requests[-1] if m["role"] == "tool"] == [c["id"] for c in calls]
        rows = [(m["content"][0]["text"], part["image_url"]["url"]) for m in requests[-1]
                if m["role"] == "user" and isinstance(m["content"], list)
                for part in m["content"] if part["type"] == "image_url"]
        groups = sheets if review else [(len(calls) - 2,), (len(calls) - 1,)]
        for (caption, url), group in zip(rows, groups, strict=True):
            image = Image.open(io.BytesIO(base64.b64decode(url.split(",")[1])))
            assert image.size == (32, 32 * len(group) - 8)
            for row, i in enumerate(group):
                if review:
                    assert f"tool_call_id=t{i}" in caption and f"shape:{targets[i]} ({i},0) 32x24" in caption
                assert image.getpixel((16, 12 + 32 * row)) == pytest.approx(colors[i], abs=12)

    @pytest.mark.parametrize("include_canvas_read", [False, True], ids=["crops-only", "mixed-read"])
    @pytest.mark.parametrize("split_batch", [False, True], ids=["same-batch", "across-batches"])
    async def test_parallel_canvas_crops_send_tool_replies_before_images(self, monkeypatch, split_batch, include_canvas_read):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        requests = []
        mcp_widths = []
        crops = [{"ids": ["shape:board"], "max_px": width,
                  "crop": {"x": 10, "y": 10, "width": 400, "height": 100}}
                 for width in (280, 320, 390, 480)]
        calls = [
            {"id": f"crop-{args['max_px']}", "type": "function",
             "function": {"name": "view_canvas", "arguments": json.dumps(args)}}
            for args in crops
        ]

        if include_canvas_read:
            calls[2]["id"] = "invalid\ninjected-title"
        retry = [dict(call, id="retry-" + call["id"]) for call in (calls[0], calls[2], calls[1])]
        batches = [calls[:2], calls[2:3]] if split_batch else [calls[:3]]
        pair = [dict(call, id="pair-" + call["id"]) for call in (calls[0], calls[3])]
        repeat_pair = [dict(call, id="repeat-" + call["id"]) for call in pair]
        if include_canvas_read:
            name = "get_canvas" if split_batch else "update_plan"
            args = {} if split_batch else {"steps": [{"text": "Inspect crops", "status": "active"}]}
            pair.insert(1, {"id": "context", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}})
            if split_batch:
                pair.insert(2, _tc("skill-context", "skill", {"action": "read", "id": "review-guide"}))
        responses = iter(batches + [retry, pair, repeat_pair, []])

        async def fake_request(session, method, url, *, headers, json_body=None, timeout=120):
            if not url.endswith("/chat/completions"):
                return {"result": {"tools": [{"name": "view_canvas"}, {"name": "get_canvas"},
                                               {"name": "update_plan"}, {"name": "skill"}]}}
            requests.append(json_body)
            tool_calls = next(responses)
            if tool_calls:
                return {"choices": [{"message": {"content": "", "tool_calls": tool_calls}}]}
            return {"choices": [{"message": {"content": "three crops reviewed"}}]}

        async def fake_call(session, endpoint, name, arguments):
            if name in ("get_canvas", "update_plan"):
                return "{}", []
            if name == "skill":
                assert arguments == {"action": "read", "id": "review-guide"}
                return json.dumps({"id": "review-guide", "instructions": "Compare both crops."}), []
            assert name == "view_canvas"
            width = arguments["max_px"]
            mcp_widths.append(width)
            return json.dumps({"width": width}), [f"https://example.com/crop-{width}.jpg"]

        monkeypatch.setattr(provider, "_request_json", fake_request)
        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        result = await provider.send(
            TurnRequest(chat_id="crop-batch", user_text="Review three widths",
                        mcp_endpoint="http://x/mcp", model="m1"),
            _collect([]), TurnHandle())

        assert result.error == ""
        assert len(requests) == len(batches) + 4
        assert [message["role"] for message in requests[0]["messages"]] == ["system", "user"]
        messages = requests[-4]["messages"]
        offset = 2
        for calls_in_batch in batches:
            count = len(calls_in_batch)
            batch = messages[offset:offset + 1 + 2 * count]
            assert [message["role"] for message in batch] == ["assistant"] + ["tool"] * count + ["user"] * count
            assert [message["tool_call_id"] for message in batch[1:1 + count]] == [
                call["id"] for call in calls_in_batch
            ]
            offset += len(batch)

        image_messages = [message["content"] for message in messages[2:] if message["role"] == "user"]
        screenshots = [content[1] for content in image_messages]
        assert screenshots[0]["text"] == "[older screenshot omitted]"
        assert [part["image_url"]["url"] for part in screenshots[1:]] == [
            "https://example.com/crop-320.jpg", "https://example.com/crop-390.jpg"]
        assert "tool_call_id=crop-320" in image_messages[1][0]["text"]
        title = image_messages[2][0]["text"]
        if include_canvas_read:
            assert f"Tool call #{len(batches[-1])} in this batch." in title
            assert "injected-title" not in title
        else:
            assert "tool_call_id=crop-390" in title
        # Re-reading 280 displaces 320 within this batch. Only 390 is still visible.
        first, unchanged, last, raw, target = requests[-3]["messages"][-5:]
        assert [m["role"] for m in (first, unchanged, last, raw, target)] == ["tool"] * 3 + ["user"] * 2
        assert [m["tool_call_id"] for m in (first, unchanged, last)] == [call["id"] for call in retry]
        assert "[unchanged]" in unchanged["content"]
        assert [m["content"][1]["image_url"]["url"] for m in (raw, target)] == [
            "https://example.com/crop-280.jpg", "https://example.com/crop-320.jpg"]
        assert "tool_call_id=retry-crop-280" in raw["content"][0]["text"]
        assert "tool_call_id=retry-crop-320" in target["content"][0]["text"]
        # The exact repeat of 280 must stay visible when the new 480 crop arrives.
        for request, widths in zip(requests[-3:], [(280, 320), (280, 480), (280, 480)]):
            assert [
                part["image_url"]["url"]
                for message in request["messages"]
                if isinstance(message["content"], list)
                for part in message["content"]
                if part["type"] == "image_url"
            ] == [f"https://example.com/crop-{width}.jpg" for width in widths]

        cached = requests[-2]["messages"][-2]["content"][0]["text"]
        assert "(cached)" in cached and "tool_call_id=pair-crop-280" in cached
        assert "max_px" not in cached  # Exact crop, not whole-view zoom reuse.
        if include_canvas_read and split_batch:
            replies = [message for message in requests[-2]["messages"] if message["role"] == "tool"][-len(pair):]
            assert [reply["tool_call_id"] for reply in replies] == [call["id"] for call in pair]
            assert json.loads(replies[2]["content"])["instructions"] == "Compare both crops."
        repeated_replies = requests[-1]["messages"][-2:]
        assert [reply["tool_call_id"] for reply in repeated_replies] == [
            call["id"] for call in repeat_pair
        ]
        assert all("[unchanged]" in reply["content"] for reply in repeated_replies)
        assert mcp_widths == [280, 320, 390, 280, 320, 480]

    @pytest.mark.parametrize("ask_first", [True, False], ids=["implicit", "explicit-legacy"])
    @pytest.mark.parametrize(("ask_name", "read_name", "read_args"), [
        ("ask_user", "get_canvas", {}),
        ("mcp__comfyart__ask_user", "get_canvas", {}),
        ("ask_human", "get_canvas", {}),
        ("mcp__comfyart__ask_human", "get_canvas", {}),
        ("mcp__comfyart__ask_user", "mcp__comfyart__get_canvas", {}),
        ("mcp__comfyart__ask_user", "mcp__comfyart__view_canvas", {}),
        *[pytest.param("mcp__comfyart__ask_user", "mcp__comfyart__skill", args, id=f"skill-{args['action']}")
          for args in ({"action": "list", "query": "poster"},
                       {"action": "read", "id": "poster"},
                       {"action": "resources", "id": "poster"})],
    ])
    async def test_ask_user_discards_same_batch_operations(self, monkeypatch, ask_first, ask_name, read_name, read_args):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        if not ask_first:
            monkeypatch.setenv("COMFYART_AGENT_BUDGET_LOOP", "0")
        old_image = {"model": "m1", "prompt": "old orange poster"}
        new_image = {"model": "m1", "prompt": "new blue poster"}
        answer = json.dumps({"status": "answered", "selected": ["blue"]})
        ask_args = {"prompt": "Which color?", "options": [
            {"id": "blue", "label": "Blue"}, {"id": "orange", "label": "Orange"},
        ]}
        ask = _tc(3, ask_name, ask_args)
        retry_ask = ask_name in ("ask_human", "mcp__comfyart__ask_human")
        old = [_tc(2, "generate_image", old_image), _tc(5, "add_text", {"text": "orange"}),
               _tc(6, "skill", {"action": "save", "name": "orange"})]
        if not ask_first:
            old.insert(0, _tc(1, "quote_plan", {"steps": [{"tool": "generate_image", "arguments": old_image}]}))
        read = _tc(0, read_name, read_args)
        canonical_read_name = read_name.removeprefix("mcp__comfyart__")
        first = [ask, read, *old] if ask_first else [*old, ask, read]
        after_answer = [_tc(7, "add_text", {"text": "blue"})]
        if read_args:
            first.append(_tc(9, "mcp__other__skill", read_args))
            after_answer.append(_tc(10, "mcp__comfyart__skill", {
                "action": "save", "name": "blue", "instructions": "Draw in blue",
            }))
        first_call_identity = [(call["id"], call["function"]["name"]) for call in first]
        retry = [[_tc(8, "ask_user", ask_args)]] if retry_ask else []
        batches = iter([first, *retry, [_tc(4, "generate_image", new_image)], after_answer, []])
        requests = []
        operations = []

        async def fake_request(session, method, url, *, headers, json_body=None, timeout=120):
            if not url.endswith("/chat/completions"):
                return {"result": {"tools": [{"name": name} for name in
                                             ("ask_user", "get_canvas", "view_canvas", "generate_image", "add_text", "skill")]}}
            requests.append(list(json_body["messages"]))
            calls = next(batches)
            return {"choices": [{"message": {
                "content": "" if calls else "Done", "tool_calls": calls,
            }}]}

        async def fake_call(session, endpoint, name, arguments):
            if name.endswith("__skill"):
                return "[tool error] Unknown tool", []
            if name == "skill" and arguments.get("action") in ("list", "read", "resources"):
                assert arguments == read_args
                operations.append((name, arguments["action"]))
                return json.dumps({"fixture_action": arguments["action"]}), []
            operations.append((name, arguments.get("prompt", arguments.get("text"))))
            if name in ("add_text", "skill"):
                return '{"id":"title"}', []
            return {
                "get_canvas": '{"shapes":[]}', "view_canvas": '{"preview":"ready"}',
                "ask_user": answer, "generate_image": '{"ids":["job-new"]}',
            }[name], []

        async def fake_quote(steps, lang, **kwargs):
            operations.append(("quote", len(requests)))
            return None

        monkeypatch.setattr(provider, "_request_json", fake_request)
        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        monkeypatch.setattr(provider, "_quote_steps", fake_quote)
        events = []
        result = await provider.send(
            TurnRequest(chat_id="ask-batch", user_text="Make a poster", lang="en",
                        mcp_endpoint="http://x/mcp", model="m1"),
            _collect(events), TurnHandle())

        assert result.error == ""
        ask_op, read_op = ("ask_user", "Which color?"), (canonical_read_name, read_args.get("action"))
        assert operations[:2] == ([read_op, ask_op] if retry_ask else [ask_op, read_op])
        assert operations[2:] == [("quote", 3 if retry_ask else 2),
                                  ("generate_image", new_image["prompt"]), ("add_text", "blue")]
        assistant_calls = next(message["tool_calls"] for message in requests[1] if message.get("tool_calls"))
        assert [(call["id"], call["function"]["name"]) for call in assistant_calls] == first_call_identity
        receipts = [message for message in requests[1] if message["role"] == "tool"]
        assert [row["tool_call_id"] for row in receipts] == [tc["id"] for tc in first]
        by_id = {row["tool_call_id"]: row["content"] for row in receipts}
        if retry_ask:
            assert by_id["t3"].startswith("[tool error]")
            assert "call ask_user" in by_id["t3"]
            retry_receipt = requests[2][-1]
            assert retry_receipt["role"] == "tool"
            assert retry_receipt["tool_call_id"] == "t8"
            assert retry_receipt["content"] == answer
        else:
            assert by_id["t3"] == answer
        if read_args:
            assert json.loads(by_id["t0"]) == {"fixture_action": read_args["action"]}
            assert by_id["t9"].startswith("[tool error]")
            save_receipt, = [message for message in requests[-1] if message.get("tool_call_id") == "t10"]
            assert save_receipt["content"].startswith("[tool error]")
        assert all("ask_user" in by_id[tc["id"]] and "not run" in by_id[tc["id"]] for tc in old)
        assert not any(e.id in {tc["id"] for tc in old} for e in events if e.t in ("tool_use", "tool_result"))

    async def test_tool_call_then_answer(self, monkeypatch):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        chat_responses = [
            {"choices": [{"message": {
                "content": "",
                "tool_calls": [{"id": "t1", "function": {
                    "name": "server_info", "arguments": "{}"}}],
            }}]},
            {"choices": [{"message": {"content": "all good",
                                      "tool_calls": []}}]},
        ]

        async def fake_request(session, method, url, *, headers,
                               json_body=None, timeout=120):
            if url.endswith("/chat/completions"):
                return chat_responses.pop(0)
            return {"result": {"tools": [{"name": "server_info"}]}}

        async def fake_call(session, endpoint, name, arguments):
            return '{"comfyart_version": "1.9.0"}', []

        monkeypatch.setattr(provider, "_request_json", fake_request)
        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        events: list[BotEvent] = []
        result = await provider.send(
            TurnRequest(chat_id="c", user_text="check the server",
                        mcp_endpoint="http://x/mcp", model="m1"),
            _collect(events), TurnHandle())
        assert result.error == ""
        assert [e.t for e in events] == ["tool_use", "tool_result", "delta"]
        assert events[0].name == "server_info"
        assert events[1].text == '{"comfyart_version": "1.9.0"}'
        assert events[-1].text == "all good"

    async def test_reasoning_streams_as_thinking(self, monkeypatch):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        chat_responses = [
            {"choices": [{"message": {"content": "", "reasoning_content": "check first",
                                      "tool_calls": [{"id": "t1", "function": {"name": "server_info", "arguments": "{}"}}]}}]},
            {"choices": [{"message": {"content": "<think>looks fine</think>all good", "tool_calls": []}}]},
        ]

        async def fake_request(session, method, url, *, headers, json_body=None, timeout=120):
            if url.endswith("/chat/completions"):
                return chat_responses.pop(0)
            return {"result": {"tools": [{"name": "server_info"}]}}

        async def fake_call(session, endpoint, name, arguments):
            return "{}", []

        monkeypatch.setattr(provider, "_request_json", fake_request)
        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        events: list[BotEvent] = []
        await provider.send(TurnRequest(chat_id="c", user_text="hi", mcp_endpoint="http://x/mcp", model="m1"),
                            _collect(events), TurnHandle())
        assert [(e.t, e.text) for e in events if e.t in ("thinking", "delta")] == [
            ("thinking", "check first"), ("thinking", "looks fine"), ("delta", "all good")]

    async def test_usage_accumulates_and_tool_ids_flow(self, monkeypatch):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        chat_responses = [
            {"choices": [{"message": {
                "content": "",
                "tool_calls": [{"id": "t1", "function": {
                    "name": "server_info", "arguments": "{}"}}],
            }}],
             "usage": {"prompt_tokens": 100, "completion_tokens": 5}},
            {"choices": [{"message": {"content": "all good",
                                      "tool_calls": []}}],
             "usage": {"prompt_tokens": 120, "completion_tokens": 8}},
        ]

        async def fake_request(session, method, url, *, headers,
                               json_body=None, timeout=120):
            if url.endswith("/chat/completions"):
                return chat_responses.pop(0)
            return {"result": {"tools": [{"name": "server_info"}]}}

        async def fake_call(session, endpoint, name, arguments):
            raise RuntimeError("mcp down")

        monkeypatch.setattr(provider, "_request_json", fake_request)
        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        events: list[BotEvent] = []
        result = await provider.send(
            TurnRequest(chat_id="c", user_text="check",
                        mcp_endpoint="http://x/mcp", model="m1"),
            _collect(events), TurnHandle())
        assert result.usage == {"input_tokens": 220, "output_tokens": 13}
        tool_use = next(e for e in events if e.t == "tool_use")
        tool_result = next(e for e in events if e.t == "tool_result")
        assert tool_use.id == "t1"
        assert tool_result.id == "t1"
        assert tool_result.is_error is True
        assert "[error]" in tool_result.text

    async def test_stop_aborts(self, monkeypatch):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        handle = TurnHandle()

        async def fake_request(session, method, url, *, headers,
                               json_body=None, timeout=120):
            if url.endswith("/chat/completions"):
                handle.stop_requested = True
                return {"choices": [{"message": {
                    "content": "",
                    "tool_calls": [{"id": "t1", "function": {
                        "name": "get_canvas", "arguments": "{}"}}],
                }}]}
            return {"result": {"tools": [{"name": "get_canvas"}]}}

        monkeypatch.setattr(provider, "_request_json", fake_request)
        result = await provider.send(
            TurnRequest(chat_id="c", user_text="look",
                        mcp_endpoint="http://x/mcp", model="m1"),
            _collect([]), handle)
        assert result.aborted is True


def _collect(events: list[BotEvent]):
    async def emit(ev: BotEvent) -> None:
        if not ev.t.startswith("run_"):  # #391 run_budget / run_stop / run_compress: covered in test_agent_budget_391
            events.append(ev)
    return emit


def _tc(i, name, args):
    return {"id": f"t{i}", "function": {"name": name,
                                         "arguments": json.dumps(args)}}


class TestLoopGuard:
    async def _run(self, monkeypatch, steps, user_text="做一张海报", lang="", *, image_receipt=False):
        # #391: these pin the legacy loop guard; agent.budget_loop off is the fallback path
        monkeypatch.setenv("COMFYART_AGENT_BUDGET_LOOP", "0")
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        responses = [{"choices": [{"message": {"content": "", "tool_calls": [
            _tc(i, n, a)]}}]} for i, (n, a) in enumerate(steps)]
        responses.append({"choices": [{"message": {"content": "done",
                                                   "tool_calls": []}}]})
        llm_calls: list[int] = []
        mcp_calls: list[tuple] = []

        async def fake_request(session, method, url, *, headers,
                               json_body=None, timeout=120):
            if url.endswith("/chat/completions"):
                llm_calls.append(1)
                return responses.pop(0)
            return {"result": {"tools": [{"name": "skill"},
                                         {"name": "generate_image"}]}}

        async def fake_call(session, endpoint, name, arguments):
            mcp_calls.append((name, dict(arguments)))
            if name == "generate_image" and image_receipt:
                return json.dumps({"ids": [f"job-{len(mcp_calls)}"]}), []
            return f"ok {name}", []

        monkeypatch.setattr(provider, "_request_json", fake_request)
        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        from test_agent_budget_391 import pin_offline_plan_quote
        pin_offline_plan_quote(monkeypatch, provider)
        events: list[BotEvent] = []
        result = await provider.send(
            TurnRequest(chat_id="c", user_text=user_text, lang=lang,
                        mcp_endpoint="http://x/mcp", model="m1"),
            _collect(events), TurnHandle())
        return result, events, llm_calls, mcp_calls

    async def test_identical_call_three_times_stops(self, monkeypatch):
        gen = ("generate_image", {"prompt": "cat"})
        result, events, llm, mcp = await self._run(
            monkeypatch, [("skill", {"action": "list"}), gen, gen, gen, gen], image_receipt=True)
        assert len(llm) == 4  # no further LLM spend after the stop
        assert [c[0] for c in mcp] == ["skill", "generate_image",
                                       "generate_image"]
        # stop text goes out as the turn error -> red error notice in the panel
        assert result.error == ("任务卡在重复步骤，已停止，未继续扣费。"
                                "已完成：技能、生成图像 ×2。")
        assert not any(e.t == "delta" for e in events)

    async def test_stop_message_follows_ui_language_en(self, monkeypatch):
        gen = ("generate_image", {"prompt": "cat"})
        read = ("skill", {"action": "read", "name": "poster-design"})
        # UI language wins over the message text
        result, events, llm, mcp = await self._run(
            monkeypatch, [read, gen, gen, gen], user_text="做海报", lang="en")
        assert result.error == (
            "The task got stuck repeating a step and was stopped; no further "
            "charges. Done so far: Read skill: poster-design, "
            "Generate image.")
        assert result.error.startswith(
            "The task got stuck repeating a step and was stopped; no further "
            "charges.")

    async def test_stop_message_follows_ui_language_zh(self, monkeypatch):
        gen = ("generate_image", {"prompt": "cat"})
        read = ("skill", {"action": "read", "name": "海报设计"})
        result, events, llm, mcp = await self._run(
            monkeypatch, [read, gen, gen, gen], user_text="poster", lang="zh")
        assert result.error == ("任务卡在重复步骤，已停止，未继续扣费。"
                                "已完成：读取技能：海报设计、生成图像。")

    async def test_no_ui_language_falls_back_to_message_text(self, monkeypatch):
        gen = ("generate_image", {"prompt": "cat"})
        result, *_ = await self._run(monkeypatch, [gen, gen, gen],
                                     user_text="make a poster")
        assert result.error.startswith("The task got stuck")

    async def test_ab_alternating_skill_reads_stop_at_third_cache_hit(
            self, monkeypatch):
        a = ("skill", {"action": "read", "name": "poster"})
        b = ("skill", {"action": "read", "name": "social"})
        result, events, llm, mcp = await self._run(monkeypatch, [a, b] * 40)
        # A, B run; A, B are cache hits 1-2; A (3rd hit) stops. Far below 80.
        assert len(llm) == 5
        assert [x[1]["name"] for x in mcp] == ["poster", "social"]
        assert [e.t for e in events].count("tool_use") == 4
        # done list: only reads that actually ran, cached ones not counted
        assert result.error.endswith("已完成：读取技能：poster、读取技能：social。")

    async def test_different_args_do_not_stop(self, monkeypatch):
        result, events, llm, mcp = await self._run(monkeypatch, [
            ("generate_image", {"prompt": p}) for p in "abc"])
        assert result.error == "" and len(mcp) == 3
        assert events[-1].text == "done"

    async def test_skill_read_once_per_turn(self, monkeypatch):
        read = ("skill", {"action": "read", "name": "poster"})
        result, events, llm, mcp = await self._run(monkeypatch, [
            read, ("generate_image", {"prompt": "x"}),
            read,
            ("skill", {"action": "read", "name": "social"})])
        assert result.error == ""
        reads = [a["name"] for n, a in mcp if n == "skill"]
        assert reads == ["poster", "social"]
        results = [e.text for e in events if e.t == "tool_result"]
        # #960: a cached re-read keeps the content and now leads with the recovery note.
        assert results[2].startswith("[cached]") and results[2].endswith("ok skill")
        assert events[-1].text == "done"


class TestStepLabels:
    def test_every_core_tool_has_readable_label(self):
        from bot.guide import CORE_MCP_TOOLS
        from bot.local_llm import _STEP_LABELS
        assert set(CORE_MCP_TOOLS) <= set(_STEP_LABELS)

    def test_labels_and_fallback(self):
        from bot.local_llm import _step_label
        assert _step_label("generate_image", {}, "zh") == "生成图像"
        assert _step_label("mcp__comfyart__generate_video", {}, "en") == \
            "Generate video"
        assert _step_label("skill", {"action": "list"}, "zh") == "技能"
        assert _step_label("nodes", {}, "zh") == "其他步骤"
        assert _step_label("nodes", {}, "en") == "Other step"

    def test_reply_lang(self):
        from bot.local_llm import _reply_lang
        assert _reply_lang("做一张海报") == "zh"
        assert _reply_lang("make a poster") == "en"
        hint = ("Use the ComfyArt skill '海报' for this task: first call the "
                "comfyart MCP tool skill with action='read' and name='海报', "
                "then follow those instructions.\n\nmake a poster")
        assert _reply_lang(hint) == "en"

    def test_ask_card_lang_follows_ui_when_empty_and_user_when_typed(self):
        from bot.local_llm import (
            _ASK_CARD_LANG_RULE, _SYSTEM_PROMPT, ask_card_lang,
            system_prompt_for_turn,
        )
        # Empty typed text (goal_text) follows the UI language, not the
        # English injected provider line that would fool _reply_lang.
        assert ask_card_lang("", "zh") == "zh"
        assert ask_card_lang("   ", "zh") == "zh"
        assert ask_card_lang("", "en") == "en"
        assert ask_card_lang("", "") == "zh"  # UI unknown -> product default zh
        # Typed text follows the user, even when it disagrees with the UI.
        assert ask_card_lang("整套上身都换成它", "en") == "zh"
        assert ask_card_lang("replace the whole upper body", "zh") == "en"
        # Injected English provider line is not the user's text — callers pass goal_text.
        injected = "Process the attached images with the selected skill."
        assert ask_card_lang(injected, "zh") == "en"  # if mis-passed, detects English
        assert ask_card_lang("", "zh") == "zh"

        assert "when the user typed no text" in _ASK_CARD_LANG_RULE
        assert "in the UI language" in _ASK_CARD_LANG_RULE
        assert "when the user typed text" in _ASK_CARD_LANG_RULE
        assert "in the user's language" in _ASK_CARD_LANG_RULE
        assert _ASK_CARD_LANG_RULE in _SYSTEM_PROMPT

        zh_prompt = system_prompt_for_turn("", "zh")
        en_prompt = system_prompt_for_turn("swap the top", "zh")
        assert "Ask-card language for this turn is Chinese (zh)" in zh_prompt
        assert "Ask-card language for this turn is English (en)" in en_prompt
        assert _ASK_CARD_LANG_RULE in zh_prompt and _ASK_CARD_LANG_RULE in en_prompt

    def test_empty_summary(self):
        from bot.local_llm import _stop_summary
        assert _stop_summary([], "zh").endswith("已完成：无。")
        assert _stop_summary([], "en").endswith("Done so far: nothing.")


class TestRetry232:
    """#232: LLM timeout / 429 / 5xx retried twice with a retry row; tool calls (paid) never retried."""

    async def _run(self, monkeypatch, faults, lang="zh", env_steps=None):
        from ComfyArt.bot import local_llm
        from ComfyArt.bot.local_llm import LlmHttpError
        monkeypatch.setattr(local_llm, "_RETRY_BACKOFF_S", (0.0, 0.0))
        monkeypatch.setattr(local_llm, "_RATE_LIMIT_WAIT_S", (0.0, 0.0))
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        script = [{"choices": [{"message": {"content": "", "tool_calls": [_tc(0, "generate_image", {"prompt": "cat"})]}}]},
                  *faults, {"choices": [{"message": {"content": "ok", "tool_calls": []}}]}]
        llm, paid = [], []

        async def fake_request(session, method, url, *, headers, json_body=None, timeout=120):
            if url.endswith("/chat/completions"):
                llm.append(1)
                step = script.pop(0)
                if isinstance(step, BaseException):
                    raise step
                return step
            return {"result": {"tools": [{"name": "generate_image"}]}}

        async def fake_call(session, endpoint, name, arguments):
            paid.append(name)
            return "{}", []

        monkeypatch.setattr(provider, "_request_json", fake_request)
        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        from test_agent_budget_391 import pin_offline_plan_quote
        pin_offline_plan_quote(monkeypatch, provider)
        events: list[BotEvent] = []
        result = await provider.send(TurnRequest(chat_id="c", user_text="画猫", lang=lang,
                                                 mcp_endpoint="http://x/mcp", model="m"),
                                     _collect(events), TurnHandle())
        return result, events, llm, paid, LlmHttpError

    async def test_429_retry_after_and_rows(self, monkeypatch):
        from ComfyArt.bot.local_llm import LlmHttpError
        result, events, llm, paid, _ = await self._run(
            monkeypatch, [LlmHttpError(429, "slow down", 0.0), LlmHttpError(503, "busy")])
        assert result.error == "" and len(llm) == 4 and paid == ["generate_image"]
        rows = [e for e in events if e.t == "retry"]
        from ComfyArt.bot.llm_call_guard import max_attempts
        assert [(e.name, e.input["attempt"], e.input["max"]) for e in rows] == [("429", 1, max_attempts()), ("5xx", 2, max_attempts())]

    async def test_exhausted_is_bilingual_with_done_steps(self, monkeypatch):
        import asyncio
        for lang, want in (("zh", "模型响应超时，本步已用完 3 次请求上限，没有继续发送，请稍后再试。已完成：生成图像"),
                           ("en", "The model timed out. This step used its 3-request cap and was not sent again. "
                                  "Please try again later. Done so far: Generate image.")):
            result, _, llm, paid, _ = await self._run(
                monkeypatch, [asyncio.TimeoutError()] * 3, lang=lang)
            assert result.error == want and len(llm) == 4 and paid == ["generate_image"]

    async def test_4xx_not_retried(self, monkeypatch):
        from ComfyArt.bot.local_llm import LlmHttpError
        result, events, llm, _, _ = await self._run(monkeypatch, [LlmHttpError(401, "bad key")])
        assert len(llm) == 2 and "HTTP 401" in result.error
        assert not any(e.t == "retry" for e in events)

    async def test_cancel_text_marks_step_cancelled(self, monkeypatch):
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        script = [{"choices": [{"message": {"content": "", "tool_calls": [_tc(0, "generate_image", {"prompt": "c"})]}}]},
                  {"choices": [{"message": {"content": "ok", "tool_calls": []}}]}]

        async def fake_request(session, method, url, *, headers, json_body=None, timeout=120):
            return script.pop(0) if url.endswith("/chat/completions") else {"result": {"tools": [{"name": "generate_image"}]}}

        async def fake_call(session, endpoint, name, arguments):
            return "[tool error] 已取消该生成，未扣费。", []

        monkeypatch.setattr(provider, "_request_json", fake_request)
        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        from test_agent_budget_391 import pin_offline_plan_quote
        pin_offline_plan_quote(monkeypatch, provider)
        events: list[BotEvent] = []
        await provider.send(TurnRequest(chat_id="c", user_text="画", mcp_endpoint="http://x/mcp", model="m"),
                            _collect(events), TurnHandle())
        (res,) = [e for e in events if e.t == "tool_result"]
        assert res.detail == "cancelled"


class TestStepLimit232:
    def test_max_steps_clamped(self, monkeypatch):
        from ComfyArt.bot.local_llm import max_steps_from
        assert max_steps_from("30") == 30 and max_steps_from(0) == 300 and max_steps_from("x") == 300
        assert max_steps_from(9999) == 500
        monkeypatch.setenv("COMFYART_AGENT_MAX_STEPS", "5")
        assert LocalLlmProvider(base_url=lambda: "")._max_steps() == 5

    async def test_limit_message_lists_done_steps(self, monkeypatch):
        monkeypatch.setenv("COMFYART_AGENT_MAX_STEPS", "3")
        provider = LocalLlmProvider(base_url=lambda: "http://x/v1")
        n = iter(range(100))

        async def fake_request(session, method, url, *, headers, json_body=None, timeout=120):
            if url.endswith("/chat/completions"):
                return {"choices": [{"message": {"content": "", "tool_calls": [_tc(next(n), "get_canvas", {"p": next(n)})]}}]}
            return {"result": {"tools": [{"name": "get_canvas"}]}}

        async def fake_call(session, endpoint, name, arguments):
            return "{}", []

        monkeypatch.setattr(provider, "_request_json", fake_request)
        monkeypatch.setattr(provider, "_mcp_call_tool", fake_call)
        result = await provider.send(TurnRequest(chat_id="c", user_text="x", lang="en", mcp_endpoint="http://x/mcp",
                                                 model="m"), _collect([]), TurnHandle())
        if os.environ.get("COMFYART_AGENT_BUDGET_LOOP") == "0":   # legacy loop
            assert result.error == "Reached the 3-step limit and stopped; no further charges. Done so far: View canvas ×3."
        else:   # #391: no cap number shown to the user
            assert result.error == ("Paused automatically; progress is saved. Press Continue to keep going. "
                                    "Done so far: View canvas ×3.")


def test_system_prompt_says_wavespeed_not_local():
    from ComfyArt.bot.guide import AGENT_GUIDE
    assert "WaveSpeed, and ComfyUI is only the host app" in AGENT_GUIDE
    assert "local ComfyUI" not in AGENT_GUIDE


class TestPruneScreenshots233:
    """#233: only the latest 2 tool screenshots per round reach the LLM; older ones become a text line."""

    @staticmethod
    def _shot(name, *urls):
        return {"role": "user", "content": [{"type": "text", "text": f"Images returned by {name}:"},
                                            *({"type": "image_url", "image_url": {"url": u}} for u in urls)]}

    def test_keeps_latest_two_and_placeholders_older(self):
        from ComfyArt.bot.local_llm import _prune_screenshots
        user = {"role": "user", "content": [{"type": "text", "text": "hi"},
                                            {"type": "image_url", "image_url": {"url": "data:att"}}]}
        msgs = [{"role": "system", "content": "s"}, user,
                self._shot("a", "u1"), {"role": "tool", "content": "r"},
                self._shot("b", "u2", "u3"), self._shot("c", "u4")]
        out = _prune_screenshots(msgs)
        urls = [p["image_url"]["url"] for m in out if isinstance(m.get("content"), list)
                for p in m["content"] if p.get("type") == "image_url"]
        assert urls == ["data:att", "u3", "u4"]
        texts = [p["text"] for m in out[2:] if isinstance(m.get("content"), list)
                 for p in m["content"] if p.get("type") == "text"]
        assert texts.count("[older screenshot omitted]") == 2
        # the stored history is not mutated
        assert msgs[2]["content"][1]["image_url"]["url"] == "u1"
        assert len(out) == len(msgs) and out[3] is msgs[3]

    def test_fallback_images_displace_views_even_with_identical_pixels(self):
        from ComfyArt.bot.local_llm import _visible_previews
        board = self._shot("view_canvas", "a", "b")
        fallback = self._shot("fallback", "a")
        previous = [(("first",), board["content"][1]), (("second",), board["content"][2])]
        current = _visible_previews([board, fallback], previous, 2)
        assert [key for key, _ in current] == [("second",), ()]
        assert not _visible_previews([board, fallback], previous, 0)

    def test_comparison_allows_skill_lookups_but_not_writes_or_extra_pixels(self):
        from ComfyArt.bot.local_llm import _is_view_comparison
        view = {"name": "view_canvas", "args": {}}
        for action in ("list", "resources", "read", "save", "unknown", None):
            lookup = {"name": "skill", "args": {"action": action}}
            assert _is_view_comparison([view, lookup, view], 2) == (action in ("list", "resources", "read"))
        for name in ("update_shapes", "wait_generation", "view_video", "view_canvas"):
            assert not _is_view_comparison([view, {"name": name, "args": {}}, view], 2)
        assert not _is_view_comparison([view, view], 1)

    def test_comparison_uses_the_latest_valid_version_at_its_actual_zoom(self):
        from ComfyArt.bot.local_llm import _cached_preview
        a, b = "view:512:[]", "view:1024:[]"
        old, current, other = self._shot("view_canvas", "old", "current", "other")["content"][1:]
        previews = [((a,), old), ((a,), current), ((b,), other)]
        assert _cached_preview(a, {a, b}, previews) is current
        assert _cached_preview("view:900:[]", {a, b}, previews) is other
        assert _cached_preview("view:900:[]", {a}, previews) is current
        assert _cached_preview(a, set(), previews) is None

    def test_cached_caption_uses_the_source_limit_and_safe_batch_identity(self):
        from ComfyArt.bot.local_llm import _cached_view_caption
        source = 'view:512:["shape:a"]'
        label = _cached_view_caption(source, "retry-720", 2)
        assert "tool_call_id=retry-720" in label and "max_px=512" in label
        assert "shape:a" not in label
        label = _cached_view_caption(source, "bad\ncaption", 2)
        assert "caption" not in label and "#2" in label

    def test_noop_with_two_or_fewer(self):
        from ComfyArt.bot.local_llm import _prune_screenshots
        msgs = [self._shot("a", "u1"), self._shot("b", "u2")]
        assert _prune_screenshots(msgs) == msgs


class TestLocalLlmTest321:
    """#321: light probe for Settings → Local LLM「测试连接」."""

    async def test_no_url(self):
        from ComfyArt.bot.local_llm import test_local_llm
        assert await test_local_llm(base_url="") == {"ok": False, "code": "no_url"}
        assert await test_local_llm(base_url="   ") == {"ok": False, "code": "no_url"}

    async def test_ok_and_model_missing(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        from ComfyArt.bot.local_llm import test_local_llm

        app = web.Application()
        seen = {}

        async def models(request):
            seen["auth"] = request.headers.get("Authorization")
            return web.json_response({"data": [{"id": "alpha"}, {"id": "beta"}]})

        app.router.add_get("/v1/models", models)
        server = TestServer(app)
        await server.start_server()
        try:
            base = str(server.make_url("/v1"))
            ok = await test_local_llm(base_url=base, api_key="k", model="alpha")
            assert ok["ok"] and ok["code"] == "ok" and "alpha" in ok["models"]
            assert seen["auth"] == "Bearer k"
            miss = await test_local_llm(base_url=base, model="nope")
            assert miss == {"ok": False, "code": "model_missing", "model": "nope",
                            "models": ["alpha", "beta"]}
            # empty model list: cannot verify → still ok
            empty_ok = await test_local_llm(base_url=base, model="")
            assert empty_ok["ok"] and empty_ok["code"] == "ok"
        finally:
            await server.close()

    async def test_auth_failed(self):
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        from ComfyArt.bot.local_llm import test_local_llm

        app = web.Application()

        async def models(request):
            return web.Response(status=401, text="unauthorized")

        app.router.add_get("/v1/models", models)
        server = TestServer(app)
        await server.start_server()
        try:
            r = await test_local_llm(base_url=str(server.make_url("/v1")), api_key="bad")
            assert r["ok"] is False and r["code"] == "auth_failed" and r["status"] == 401
        finally:
            await server.close()

    async def test_unreachable(self):
        from ComfyArt.bot.local_llm import test_local_llm
        r = await test_local_llm(base_url="http://127.0.0.1:1/v1", timeout=0.5)
        assert r["ok"] is False and r["code"] == "unreachable"

    async def test_timeout(self, monkeypatch):
        import asyncio
        from ComfyArt.bot import local_llm

        class SlowSession:
            def __init__(self, *a, **k): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): pass
            def get(self, *a, **k):
                raise asyncio.TimeoutError()

        monkeypatch.setattr(local_llm.aiohttp, "ClientSession", SlowSession)
        r = await local_llm.test_local_llm(base_url="http://x/v1")
        assert r == {"ok": False, "code": "timeout"}


class TestLocalLlmTestRoute321:
    async def test_route_uses_draft_and_codes(self, bot_client):
        from aiohttp import web
        from aiohttp.test_utils import TestServer
        from conftest import write_settings

        app = web.Application()

        async def models(request):
            auth = request.headers.get("Authorization")
            if auth != "Bearer draft-key":
                return web.Response(status=403, text="no")
            return web.json_response({"data": [{"id": "m1"}]})

        app.router.add_get("/v1/models", models)
        server = TestServer(app)
        await server.start_server()
        try:
            base = str(server.make_url("/v1"))
            write_settings(**{"bot-local-llm-url": "http://old/v1", "bot-model-local-llm": "old",
                              "bot-local-llm-key": "saved-key"})
            # draft overrides saved; wrong key → auth_failed
            res = await bot_client.post("/comfyart/bot/local-llm/test",
                                        json={"url": base, "key": "wrong", "model": "m1"})
            assert res.status == 200
            body = await res.json()
            assert body["ok"] is False and body["code"] == "auth_failed"
            # draft key works
            res = await bot_client.post("/comfyart/bot/local-llm/test",
                                        json={"url": base, "key": "draft-key", "model": "m1"})
            assert (await res.json()) == {"ok": True, "code": "ok", "models": ["m1"]}
            # model missing
            res = await bot_client.post("/comfyart/bot/local-llm/test",
                                        json={"url": base, "key": "draft-key", "model": "ghost"})
            body = await res.json()
            assert body["code"] == "model_missing" and body["model"] == "ghost"
            # empty url in draft
            res = await bot_client.post("/comfyart/bot/local-llm/test", json={"url": "", "key": "", "model": ""})
            assert (await res.json())["code"] == "no_url"
        finally:
            await server.close()
