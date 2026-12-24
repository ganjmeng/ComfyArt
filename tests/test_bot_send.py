from __future__ import annotations

import zipfile
from fractions import Fraction

import av
import pytest
from PIL import Image

from ComfyArt.api import bot_send
from ComfyArt.api.bot_media import loop_frames, video_frames, view_path
from ComfyArt.api.bot_turns import format_ref_lines, refs_from_blocks


def _image(base, name="a.png"):
    folder = base / "output" / "comfyart"
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (2048, 1024), (200, 10, 10)).save(folder / name)
    return f"/api/view?filename={name}&subfolder=comfyart&type=output"


def test_parse_refs_and_kits_validate_shapes():
    assert bot_send.parse_refs([{"src": "/v", "id": "shape:a"}])[0]["kind"] == "image"
    with pytest.raises(ValueError):
        bot_send.parse_refs([{"id": "shape:a"}])
    with pytest.raises(ValueError):
        bot_send.parse_kits([{"name": "k", "images": [1]}])


def test_reference_purpose_stays_with_its_image_on_send_and_history():
    note = 'Preserve the subject’s glasses and "expression".'
    src = "/api/view?filename=portrait.png&type=input"
    other_src = "/api/view?filename=paper.png&type=input"
    current = bot_send.parse_refs([
        {"id": "loose:0", "src": src, "name": "Portrait", "notes": note},
        {"id": "loose:1", "src": other_src, "name": "Paper"},
    ])
    history = refs_from_blocks([
        {"type": "image", "shape": "loose:0", "url": src, "name": "Portrait", "notes": note},
        {"type": "image", "shape": "loose:1", "url": other_src, "name": "Paper"},
    ])
    lines = format_ref_lines(current)
    assert lines == format_ref_lines(history)
    assert 'shape id loose:0' in lines[0] and 'Preserve the subject' in lines[0]
    assert 'shape id loose:1' in lines[1] and 'intended use' not in lines[1]


def test_view_path_stays_inside_the_folder(fresh_user_dir):
    _image(fresh_user_dir)
    with pytest.raises(ValueError):
        view_path("/api/view?filename=../../secret.txt&type=output")
    with pytest.raises(ValueError):
        view_path("/api/view?filename=a.png&type=models")


async def test_attachments_are_downscaled_and_bad_kit_images_skipped(fresh_user_dir):
    src = _image(fresh_user_dir)
    refs = bot_send.parse_refs([{"src": src, "id": "shape:a", "name": "poster-differentiated-compiler"}])
    kits = bot_send.parse_kits([{"name": "Brand", "description": "Brand kit", "images": [src, "/api/view?filename=missing.png&type=output"]}])
    attachments, lines = await bot_send.prepare_attachments(refs, kits)
    assert len(attachments) == 2 and attachments[0]["media_type"] == "image/jpeg"
    assert "shape id shape:a" in lines[0]
    assert "could not be attached" in lines[-1]


async def test_a_missing_canvas_ref_is_an_error(fresh_user_dir):
    with pytest.raises(ValueError):
        await bot_send.prepare_attachments(bot_send.parse_refs([{"src": "/api/view?filename=nope.png&type=output"}]), [])


def _video(base, name="clip.mp4", seconds=2, fps=10, ticks=None, *, rotation=None, sar=None):
    folder = base / "output" / "comfyart"
    folder.mkdir(parents=True, exist_ok=True)
    with av.open(str(folder / name), "w") as out:
        stream = out.add_stream("mpeg4", rate=fps)
        stream.width, stream.height, stream.pix_fmt = 64, 48, "yuv420p"
        if sar is not None:
            stream.codec_context.sample_aspect_ratio = sar
        if rotation is not None:
            if not hasattr(stream, "set_display_rotation"):
                pytest.skip("PyAV cannot write display matrices")
            stream.set_display_rotation(*rotation)
        for i in (range(seconds * fps) if ticks is None else ticks):
            image = Image.new("RGB", (64, 48), (i * 10 % 255, 0, 0))
            if rotation is not None:
                image.paste("white", (0, 0, 16, 16))
            frame = av.VideoFrame.from_image(image)
            if ticks is not None:
                frame.pts, frame.time_base = i, Fraction(1, fps)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    return f"/api/view?filename={name}&subfolder=comfyart&type=output"


def _docx(base, name="brief.docx"):
    folder = base / "input"
    folder.mkdir(parents=True, exist_ok=True)
    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = (f'<w:document xmlns:w="{w}"><w:body>'
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Spring launch</w:t></w:r></w:p>'
            '<w:p><w:r><w:t>Use warm </w:t></w:r><w:r><w:t>colors.</w:t></w:r></w:p></w:body></w:document>')
    with zipfile.ZipFile(folder / name, "w") as z:
        z.writestr("word/document.xml", body)
    return f"/api/view?filename={name}&type=input"


async def test_audio_refs_send_their_transcript_and_no_picture(fresh_user_dir):
    refs = bot_send.parse_refs([{"src": "/api/view?filename=v.mp3&type=input", "id": "shape:s", "kind": "audio", "transcript": "hello there"}])
    attachments, lines = await bot_send.prepare_attachments(refs, [])
    assert attachments == []
    assert 'Transcript: "hello there"' in lines[0] and "reference_audios" in lines[0]


async def test_video_refs_attach_a_frame_sheet(fresh_user_dir):
    src = _video(fresh_user_dir)
    attachments, lines = await bot_send.prepare_attachments(bot_send.parse_refs([{"src": src, "kind": "video"}]), [])
    assert len(attachments) == 1 and "view_video" in lines[0]
    frames, duration = video_frames(view_path(src), 4)
    assert len(frames) == 4 and 1.5 < duration <= 2.1
    assert [at for at, _ in frames] == [0.2, 0.7, 1.2, 1.7]


async def test_documents_send_their_text(fresh_user_dir):
    src = _docx(fresh_user_dir)
    docs = bot_send.parse_docs([{"src": src, "name": "brief.docx"}])
    attachments, lines = await bot_send.prepare_attachments([], [], docs)
    assert attachments == []
    assert "# Spring launch\nUse warm colors." in lines[0] and 'Attached document "brief.docx"' in lines[0]
    with pytest.raises(ValueError):
        bot_send.parse_docs([{"name": "x"}])


def _png_ihdr(width: int, height: int) -> bytes:
    import struct
    import zlib

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IEND", b"")


def _view_file(base, name: str, data: bytes, kind: str = "input") -> str:
    folder = base / kind
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(data)
    return f"/api/view?filename={name}&type={kind}"


async def test_chat_send_downscales_a_16384_jpeg_into_the_llm_request(fresh_user_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("COMFYART_LLM_USD_GATE", "1")
    """The chat attachment path drafts the JPEG, then the planner request carries that copy."""
    import base64
    import io

    from PIL import Image

    from ComfyArt.api import provider_admin
    from ComfyArt.bot.local_llm import LocalLlmProvider
    from ComfyArt.bot.providers import TurnHandle, TurnRequest
    from test_llm_usd_gate import _route

    frame = Image.new("RGB", (16384, 12288), (30, 60, 90))
    blob = io.BytesIO()
    frame.save(blob, format="JPEG", quality=20)
    del frame
    src = _view_file(fresh_user_dir, "wide.jpg", blob.getvalue())
    attachments, _lines = await bot_send.prepare_attachments(
        bot_send.parse_refs([{"src": src, "id": "shape:wide"}]), [])
    assert attachments[0]["media_type"] == "image/jpeg"
    with Image.open(io.BytesIO(base64.b64decode(attachments[0]["data"]))) as sent:
        assert max(sent.size) <= 1568

    posted = []

    async def transport(session, method, url, *, headers, json_body=None, timeout=120):
        if str(url).endswith("/chat/completions"):
            posted.append(json_body)
            return {"choices": [{"message": {"role": "assistant", "content": "ok"}}]}
        if (json_body or {}).get("method") == "tools/list":
            return {"result": {"tools": []}}
        return {"data": [{"id": "deepseek-flash", "context_length": 1000000}]}

    provider = LocalLlmProvider(base_url=lambda: "https://api.deepseek.com")

    async def _request_json(session, method, url, *, headers, json_body=None, timeout=120):
        return await provider_admin.gated_llm_http(
            session, method, url, headers=headers, json_body=json_body, timeout=timeout,
            transport=transport, ledger_path=str(tmp_path / "send.json"), bound_fn=None)

    provider._request_json = _request_json
    provider._run_store = lambda: None

    async def _emit(_event):
        return None

    token = provider_admin._llm_lock.set(_route())
    try:
        result = await provider.send(TurnRequest(
            chat_id="send-wide", user_text="look", lang="en", model="deepseek-flash",
            mcp_endpoint="http://mock-no-network/mcp", project_id="local",
            attachments=attachments), _emit, TurnHandle())
    finally:
        provider_admin._llm_lock.reset(token)
    assert not result.error, result.error
    assert posted
    url = posted[0]["messages"][-1]["content"][1]["image_url"]["url"]
    assert url.startswith("data:image/jpeg;base64,")
    with Image.open(io.BytesIO(base64.b64decode(url.split(",", 1)[1]))) as im:
        assert max(im.size) <= 1568


async def _chat(client, provider="fake-test"):
    resp = await client.post("/comfyart/bot/chats", json={"project": "p", "provider": provider})
    assert resp.status == 200, await resp.text()
    return (await resp.json())["chat"]


async def test_chat_send_still_accepts_a_4000_png(fresh_user_dir):
    import base64
    import io

    from PIL import Image

    frame = Image.new("RGB", (4000, 4000), (200, 10, 10))
    blob = io.BytesIO()
    frame.save(blob, format="PNG")
    src = _view_file(fresh_user_dir, "fourk.png", blob.getvalue())
    attachments, _lines = await bot_send.prepare_attachments(
        bot_send.parse_refs([{"src": src}]), [])
    assert attachments[0]["media_type"] == "image/jpeg"
    with Image.open(io.BytesIO(base64.b64decode(attachments[0]["data"]))) as im:
        assert max(im.size) <= 1568


@pytest.mark.parametrize("lang", ["zh", "en"])
async def test_header_only_png_and_remote_url_are_unreadable(bot_client, fake_provider, fresh_user_dir, lang):
    from conftest import write_settings
    from ComfyArt.bot.llm_usd_gate import official_input_bound, price_snapshot, user_notice
    import base64

    write_settings(**{"enable-mcp": True, "enable-bot": True})

    raw = _png_ihdr(12000, 9000)
    src = _view_file(fresh_user_dir, f"hdr-{lang}.png", raw)
    data_url = "data:image/png;base64," + base64.b64encode(raw).decode()
    bound = official_input_bound(
        {"messages": [{"role": "user", "content": [
            {"type": "text", "text": "look"},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]}]},
        price_snapshot("deepseek-flash"),
    )
    assert bound.code == "unbounded_multimodal"

    header = await bot_client.post(
        f"/comfyart/bot/chats/{(await _chat(bot_client))['id']}/send",
        json={"text": "look", "lang": lang, "refs": [{"src": src}]})
    assert header.status == 400
    assert (await header.json())["error"] == user_notice("unbounded_multimodal", lang)
    assert fake_provider.last_turn is None

    remote = await bot_client.post(
        f"/comfyart/bot/chats/{(await _chat(bot_client))['id']}/send",
        json={"text": "look", "lang": lang, "refs": [{"src": "https://example.com/photo.png"}]})
    assert remote.status == 400
    body = await remote.json()
    assert body["error"] == user_notice("unbounded_multimodal", lang)
    assert "not a ComfyUI file URL" not in body["error"]
    assert "这次生成没有完成" not in body["error"]
    assert fake_provider.last_turn is None


async def test_declared_over_250mp_chat_ref_is_too_large_with_zero_posts(bot_client, fake_provider, fresh_user_dir):
    from conftest import write_settings
    from ComfyArt.bot.llm_usd_gate import user_notice

    write_settings(**{"enable-mcp": True, "enable-bot": True})

    src = _view_file(fresh_user_dir, "huge.png", _png_ihdr(20000, 15000))
    chat = await _chat(bot_client)
    resp = await bot_client.post(
        f"/comfyart/bot/chats/{chat['id']}/send",
        json={"text": "look", "lang": "zh", "refs": [{"src": src}]})
    assert resp.status == 400
    assert (await resp.json())["error"] == user_notice("image_too_large", "zh")
    assert fake_provider.last_turn is None


def test_compose_puts_memory_first_and_skill_instruction_before_the_text():
    text = bot_send.compose_provider_text("make it", skill_name="Poster", memory="MEM", lines=["[ref]"])
    assert text.startswith("MEM\n\nUse the ComfyArt skill 'Poster'")
    assert text.endswith("make it\n\n[ref]")


async def test_selected_skill_id_reaches_the_agent_and_survives_history(bot_client, fake_provider):
    from ComfyArt.api.skill_param_guard import context_from_chat
    from ComfyArt.bot.agent_loop import current_skill_from_chat, current_skill_from_messages
    from conftest import wait_bot_done, write_settings

    write_settings(**{"enable-mcp": True, "enable-bot": True})
    chat_id = (await _chat(bot_client))["id"]
    response = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={
        "text": "Lay out the confirmed event title.", "skill": "Portrait Studio", "skill_id": "event-layout-2",
    })
    assert response.status == 200
    blocks = (await response.json())["user_message"]["blocks"]
    assert blocks[0] == {"type": "skill", "name": "Portrait Studio", "skill_id": "event-layout-2"}
    history = await wait_bot_done(bot_client, chat_id)
    assert history["messages"][0]["blocks"] == blocks
    provider_text = fake_provider.last_turn.user_text
    assert "action='read' and id='event-layout-2'" in provider_text
    assert current_skill_from_chat(chat_id) == "event-layout-2"
    assert not context_from_chat(chat_id).portrait()
    assert current_skill_from_messages([
        {"role": "user", "content": bot_send.compose_provider_text("older turn", skill_name="Portrait Studio")},
        {"role": "user", "content": provider_text},
        {"role": "user", "content": "Only update the confirmed price."},
    ]) == "event-layout-2"


@pytest.mark.parametrize("skill", ["", "external-textile"])
async def test_audio_only_turn_does_not_claim_images(bot_client, fake_provider, skill):
    from conftest import wait_bot_done

    chat_id = (await _chat(bot_client))["id"]
    response = await bot_client.post(f"/comfyart/bot/chats/{chat_id}/send", json={
        "skill_id": skill, "refs": [{"kind": "audio", "src": "/api/view?filename=v.mp3&type=input",
                                     "id": "shape:s", "transcript": "warm amber light"}],
    })
    assert response.status == 200
    await wait_bot_done(bot_client, chat_id)
    prompt = fake_provider.last_turn.user_text
    assert "warm amber light" in prompt and "attached images" not in prompt
    assert ("selected skill" in prompt) == bool(skill)


async def test_kit_preview_positions_count_document_pages_and_skip_missing_images(monkeypatch):
    monkeypatch.setattr(bot_send, "ATTACH_MAX_COUNT", 4)
    monkeypatch.setattr(bot_send, "read_document", lambda _: ("brief", 1, [{"data": "page"}]))
    reads = []

    def render(src):
        reads.append(src)
        if src == "missing":
            raise FileNotFoundError(src)
        return {"data": src}

    monkeypatch.setattr(bot_send, "render_attachment", render)
    refs = bot_send.parse_refs([{"src": "pose"}])
    kits = bot_send.parse_kits([{"name": "A", "images": ["missing"]},
                                {"name": "B", "images": ["outfit", "extra"]}])
    images, lines = await bot_send.prepare_attachments(refs, kits, [{"name": "brief", "src": "doc"}])
    assert reads == ["pose", "missing", "outfit"]
    assert [im["data"] for im in images] == ["pose", "page", "outfit"]
    assert "could not be attached: missing" in lines[-2]
    assert "attached image 3: outfit" in lines[-1]
    assert "not attached (limit): extra" in lines[-1]


@pytest.mark.parametrize("rotation, size, point", [
    ((90, False), (48, 64), (8, 56)),
    ((-90, False), (48, 64), (40, 8)),
    ((180, False), (64, 48), (56, 40)),
    ((90, True), (48, 64), (40, 56)),
])
def test_video_samples_match_display_matrix(fresh_user_dir, rotation, size, point):
    from ComfyArt.api.thumbs import thumb_for

    src = _video(fresh_user_dir, fps=2, rotation=rotation)
    frames, duration = video_frames(view_path(src), 4)
    loop, loop_duration = loop_frames(view_path(src))
    assert duration == loop_duration == 2
    assert [at for at, _ in frames] == [0, 0.5, 1, 1.5]
    assert [at for at, _ in loop] == [1, 1.5, 0, 0.5]
    for at, image in loop:
        assert image.size == size and min(image.getpixel(point)) > 230
        assert image.tobytes() == dict(frames)[at].tobytes()
    with Image.open(thumb_for(src, 256)) as thumb:
        assert thumb.size == size and min(thumb.getpixel(point)) > 220


@pytest.mark.parametrize("name", ["clip.mp4", "clip.mkv"])
def test_video_frames_use_relative_time_and_hold_until_the_next_pts(fresh_user_dir, name):
    src = _video(fresh_user_dir, name=name, fps=10, ticks=[5, 6, 11, 12])
    # Matroska can include the leading gap in its container duration.
    full, duration = video_frames(view_path(src), 4)
    assert duration == pytest.approx(0.8)
    assert [at for at, _ in full] == [0.1, 0.1, 0.1, 0.7]
    # The frame at 0.1 stays on screen until 0.6. The final target is exactly 0.6.
    frames, _ = video_frames(view_path(src), 3, start=0.1, end=0.7)
    assert [at for at, _ in frames] == [0.1, 0.1, 0.6]

    boundary, loop_duration = loop_frames(view_path(src))
    assert loop_duration == duration
    assert [at for at, _ in boundary] == pytest.approx([0.6, 0.7, 0.0, 0.1])
    assert [frame.getpixel((32, 24))[0] for _, frame in boundary] == pytest.approx(
        [110, 120, 50, 60], abs=6
    )


async def test_view_video_samples_the_frames_visible_at_requested_times(fresh_user_dir):
    import base64
    import io
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    src = _video(fresh_user_dir, fps=30)
    # The two sample midpoints are 1.9175 and 1.9725 seconds.
    result = await view({"url": src, "start": 1.89, "end": 2, "frames": 2})
    assert result["frames_at_s"] == [1.9, 1.966667]
    with Image.open(io.BytesIO(base64.b64decode(result["_images"][0]["data"]))) as sheet:
        w, h = sheet.width // 2, sheet.height
        for column, frame_index in enumerate((57, 59)):
            red = sheet.getpixel((column * w + w // 2, h // 2))[0]
            assert red == pytest.approx(frame_index * 10 % 255, abs=6)


@pytest.mark.parametrize("fps, frame_indices", [(24, [0, 3, 46, 47, 47]), (30, [0, 3, 57, 59, 59])])
async def test_view_video_at_s_compares_the_same_moments_across_frame_rates(fresh_user_dir, fps, frame_indices):
    import base64
    import io
    from ComfyArt.api.mcp_tools.media import TOOLS

    moments = [0, 0.125, 1.9175, 1.9725, 1.9999999]
    view = TOOLS["view_video"]["handler"]
    result = await view({"url": _video(fresh_user_dir, fps=fps), "at_s": moments})
    assert result["requested_at_s"] == moments
    assert result["frames_at_s"] == [round(index / fps, 6) for index in frame_indices]
    with Image.open(io.BytesIO(base64.b64decode(result["_images"][0]["data"]))) as sheet:
        w, h = sheet.width // 3, sheet.height // 2
        for i, frame_index in enumerate(frame_indices):
            red = sheet.getpixel(((i % 3) * w + w // 2, (i // 3) * h + h // 2))[0]
            assert red == pytest.approx(frame_index * 10 % 255, abs=6)


@pytest.mark.parametrize("fps,index", [(24, 2), (30, 1)])
async def test_view_video_recheck_preserves_fractional_frame(fresh_user_dir, fps, index):
    from ComfyArt.api.mcp_tools.media import TOOLS

    url = _video(fresh_user_dir, fps=fps)
    view = TOOLS["view_video"]["handler"]
    sheet = await view({"url": url, "start": index / fps, "end": (index + 1) / fps, "frames": 2})
    assert sheet["frames_at_s"] == [round(index / fps, 6)] * 2
    first, second = sheet["recheck_at_s"]
    assert first == second
    assert Fraction(index, fps) <= Fraction(str(first)) < Fraction(index + 1, fps)
    detail = await view({"url": url, "crop": dict(x=8, y=8, width=32, height=24), "at_s": [first]})
    assert detail["frames_at_s"] == sheet["frames_at_s"][:1]
    assert detail["requested_at_s"] == [first] and "recheck_at_s" not in detail
    # Explicit seconds still mean exactly those seconds. Do not round up the user's seek.
    earlier = await view({"url": url, "at_s": sheet["frames_at_s"][:1]})
    assert earlier["frames_at_s"] == [round((index - 1) / fps, 6)]


async def test_view_video_at_s_uses_relative_pts_and_holds_sparse_frames(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    url = _video(fresh_user_dir, name="clip.mkv", fps=10, ticks=[5, 6, 11, 12])
    moments = [0, 0.1, 0.5999, 0.6, 0.7999]
    result = await view({"url": url, "at_s": moments})
    assert result["requested_at_s"] == moments
    assert result["frames_at_s"] == [0, 0.1, 0.1, 0.6, 0.7]
    for count in (1, 16):
        moments = [i / 100 for i in range(count)]
        result = await view({"url": url, "at_s": moments, "loop_boundary": False})
        assert result["requested_at_s"] == moments
        assert len(result["frames_at_s"]) == count


async def test_view_video_at_s_rejects_invalid_requests(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    url = _video(fresh_user_dir)
    for times in (0, None, [], list(range(17)), ["0"], [False], [float("nan")], [float("inf")],
                  [-0.1], [0.1, 0], [0, 0], [2], [2.1]):
        with pytest.raises(ValueError, match="at_s"):
            await view({"url": url, "at_s": times})
    for conflict in ({"start": 0}, {"end": 1}, {"frames": 2}, {"loop_boundary": True}):
        with pytest.raises(ValueError, match="at_s"):
            await view({"url": url, "at_s": [0], **conflict})


@pytest.mark.parametrize(("seconds", "fps", "times"), [
    (2, 10, [1.8, 1.9, 0.0, 0.1]), (2, 1, [1.0, 0.0]), (3, 1, [2.0, 0.0, 1.0]),
])
async def test_loop_boundary_shows_actual_tail_then_head(fresh_user_dir, seconds, fps, times):
    import base64
    import io
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    args = {"url": _video(fresh_user_dir, seconds=seconds, fps=fps), "loop_boundary": True}
    result = await view(args)
    assert result["frames_at_s"] == times
    assert result["loop_cut_after"] == len(times) // 2
    assert "play_count" not in result and "seam_timing_ms" not in result
    with Image.open(io.BytesIO(base64.b64decode(result["_images"][0]["data"]))) as sheet:
        w, h = sheet.width // 2, sheet.height // ((len(times) + 1) // 2)
        for i, t in enumerate(times):
            red = sheet.getpixel(((i % 2) * w + w // 2, (i // 2) * h + h // 2))[0]
            assert red == pytest.approx(t * fps * 10, abs=6)
    with pytest.raises(ValueError, match="loop_boundary"):
        await view({**args, "start": 0})


@pytest.mark.parametrize("sar,size", [
    (None, [48, 64]),
    pytest.param(Fraction(2, 1), [48, 128], id="wide-pixels"),
    pytest.param(Fraction(8, 9), [54, 64], id="tall-pixels"),
])
async def test_video_detail_uses_display_pixels_and_keeps_timestamp_outside_image(fresh_user_dir, sar, size):
    import base64
    import io
    from ComfyArt.api.mcp_tools.media import TOOLS

    view = TOOLS["view_video"]["handler"]
    url = _video(fresh_user_dir, fps=2, rotation=(90, False), sar=sar)
    # The white corner rotates to bottom left after correcting the pixel aspect.
    crop = {"x": 2, "y": size[1] - 14, "width": 12, "height": 12}
    for mode in ({"frames": 2}, {"at_s": [0, .75]}, {"loop_boundary": True}):
        full = await view({"url": url, **mode})
        detail = await view({"url": url, "crop": crop, **mode})
        assert detail["source_px"] == full["source_px"] == size
        assert detail["crop_px"] == [2, size[1] - 14, 14, size[1] - 2]
        assert detail["frames_at_s"] == full["frames_at_s"]
        assert detail.get("loop_change") == full.get("loop_change")
        with Image.open(io.BytesIO(base64.b64decode(detail["_images"][0]["data"]))) as sheet:
            assert max(sheet.size) <= 1536
            # A black time tag here would obscure this mark on every frame.
            assert min(sheet.getpixel((4, 4))) > 230


def test_thumbnail_timestamps_leave_the_art_intact():
    from ComfyArt.api.bot_media import contact_sheet

    art = Image.new("RGB", (384, 216), "red")
    frames = [(3599.127 + i, art) for i in range(16)]
    sheet = contact_sheet(frames, 1536, precise=True)
    assert sheet.width == 1536 and sheet.height <= 1536
    row = sheet.height // 4
    assert sheet.crop((1152, 3 * row, 1536, 3 * row + 216)).tobytes() == art.tobytes()
    # At 600 px wide, measure visible ink in the last timestamp, not font size.
    thumb = sheet.resize((600, round(sheet.height * 600 / 1536)), Image.Resampling.LANCZOS)
    ink = thumb.getchannel("G").point(lambda v: 255 if v > 100 else 0)
    left, top, right, bottom = ink.crop((450, 3 * thumb.height // 4, 600, thumb.height)).getbbox()
    assert 0 < left < right < 150
    assert bottom - top >= 8


def test_narrow_video_details_keep_time_labels_in_separate_rows():
    from ComfyArt.api.bot_media import contact_sheet

    frames = [(100.125 + i, Image.new("RGB", (1, 96), "red")) for i in range(16)]
    sheet = contact_sheet(frames, 1024, precise=True)
    w, h = sheet.width // 4, sheet.height // 4
    assert max(sheet.size) <= 1024
    for row in range(4):
        for col in range(4):
            x, y = col * w, row * h
            cell = sheet.crop((x, y, x + w, y + h))
            assert cell.getpixel((w // 2, 0)) == (255, 0, 0)
            # Green only occurs in the white caption. No label bleeds across a tile boundary.
            left, top, right, bottom = cell.getchannel("G").getbbox()
            assert left > 0 and right < w and top > h * .9 and bottom < h


async def test_video_detail_rejects_invalid_or_padded_regions(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    url = _video(fresh_user_dir)
    crop = {"x": 0, "y": 0, "width": 64, "height": 48}
    for invalid in (None, {}, {**crop, "x": False}, {**crop, "height": 0}, {**crop, "x": 1},
                    {**crop, "width": 4.5}, {**crop, "y": -1}, {**crop, "extra": 0}):
        with pytest.raises(ValueError, match="crop"):
            await TOOLS["view_video"]["handler"]({"url": url, "crop": invalid})


def test_loop_change_locates_a_local_jump_and_ignores_a_steady_ramp():
    from ComfyArt.api.bot_media import loop_change

    frames = [(i, Image.new("L", (80, 64), 10 * i)) for i in range(4)]
    assert loop_change(frames) is None
    for _, im in frames[2:]:
        im.paste(210, (30, 16, 40, 24))
    assert loop_change(frames) == {"box_px": [30, 16, 40, 24], "source_px": [80, 64],
                                   "before": 10, "cut": 200, "after": 0}


async def test_view_video_loop_boundary_locates_equal_luma_color_change(fresh_user_dir):
    from ComfyArt.api.mcp_tools.media import TOOLS

    size = (32, 24)
    color_box = (4, 3, 8, 6)
    gray_box = (24, 15, 28, 18)
    colors = [(255, 0, 0), (235, 10, 1), (20, 90, 152), (0, 100, 153)]
    swatches = [Image.new("RGB", (1, 1), color) for color in colors]
    assert {swatch.convert("L").getpixel((0, 0)) for swatch in swatches} == {76}
    frames = []
    for color, gray in zip(colors, (235, 215, 40, 50)):
        frame = Image.new("RGB", size, (128, 128, 128))
        frame.paste(color, color_box)
        frame.paste((gray, gray, gray), gray_box)
        frames.append(frame)
    folder = fresh_user_dir / "output" / "comfyart"
    folder.mkdir(parents=True, exist_ok=True)
    frames[0].save(folder / "color-loop.webp", save_all=True, append_images=frames[1:],
                   lossless=True, duration=100, loop=0)

    view = TOOLS["view_video"]["handler"]
    url = "/api/view?filename=color-loop.webp&subfolder=comfyart&type=output"
    result = await view({"url": url, "loop_boundary": True})
    assert result["frames_at_s"] == [0.2, 0.3, 0, 0.1]
    assert result["loop_change"] == {"box_px": list(gray_box), "source_px": list(size),
                                     "before": 10, "cut": 185, "after": 20}
    cr = [swatches[i].convert("YCbCr").getpixel((0, 0))[2] for i in (2, 3, 0, 1)]
    before, cut, after = [abs(a - b) for a, b in zip(cr, cr[1:])]
    assert result["loop_color_change"] == {"box_px": list(color_box), "source_px": list(size),
                                           "before": before, "cut": cut, "after": after, "channel": "Cr"}
