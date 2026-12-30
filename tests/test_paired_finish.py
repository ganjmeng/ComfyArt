"""A closing claim must wait for both media types, including at the last read."""
import json
from pathlib import Path

import pytest
from PIL import Image

from test_agent_budget_391 import Rig, calls, reply, stop_of, store  # noqa: F401


@pytest.fixture
def paired_clip():
    return (Path(__file__).parent / "fixtures/skill_media/frame-transition.mp4").read_bytes()


async def test_still_cannot_replace_clip_during_finish(monkeypatch, store):
    reads = iter(["video", "image"])

    def tool(name, args, _):
        if name == "get_canvas":
            assert set(args["ids"]) == {"shape:a", "shape:b"}
            return json.dumps({"shapes": [{"id": "shape:a", "type": "image"},
                                          {"id": "shape:b", "type": next(reads)}]})
        if name == "wait_generation":
            return json.dumps({"results": [{"id": job, "status": "done", "shapes": [f"shape:{job}"]}
                                           for job in ("a", "b")]})
        return json.dumps({"ids": [{"generate_image": "a", "generate_video": "b"}[name]]})

    async def offline_confirmation(*args, **kwargs):
        return "start"

    claim = "Both files are ready."
    script = [calls(("generate_image", {"prompt": "cover"})), calls(("generate_video", {"prompt": "motion"})),
              calls(("wait_generation", {"ids": ["a", "b"]})), reply(claim)]
    rig = Rig(monkeypatch, script, store=store, mcp=tool, prices={"generate_image": 0, "generate_video": 0})
    monkeypatch.setattr(rig.p, "_confirm_plan", offline_confirmation)
    result, events = await rig.send("Generate an image and a video.")
    assert stop_of(result)["sub"] == "self_check_failed"
    assert result.run["self_check"]["by_kind"]["video"]["missing"] == 1
    assert all(event.t != "delta" or event.text != claim for event in events)


@pytest.mark.parametrize("text,generated,missing", [
    ("交付一张静帧＋6 秒短循环。", ["image"], "video"),
    ("Deliver a 6-second loop and one still.", ["video"], "image"),
    ("交付一段 6 秒循环视频和两张静帧。", ["video", "image"], "image"),
    ("Deliver a still + a 6s loop.", ["image", "video"], None),
])
async def test_short_loop_finish(monkeypatch, store, text, generated, missing):
    def tool(name, args, _):
        if name == "get_canvas":
            return json.dumps({"shapes": [{"id": f"shape:{k}", "type": k} for k in generated]})
        if name == "wait_generation":
            return json.dumps({"results": [{"id": k, "status": "done", "shapes": [f"shape:{k}"]}
                                           for k in generated]})
        return json.dumps({"ids": [name.removeprefix("generate_")]})

    async def approved(*args, **kwargs):
        return "start"

    claim = "Both files are ready."
    plan = [calls((f"generate_{k}", {"prompt": k})) for k in generated]
    plan.append(calls(("wait_generation", {"ids": generated})))
    rig = Rig(monkeypatch, lambda _, n: plan[n] if n < len(plan) else reply(claim),
              store=store, mcp=tool, prices={"generate_image": 0, "generate_video": 0})
    monkeypatch.setattr(rig.p, "_confirm_plan", approved)
    result, events = await rig.send(text)
    complete = missing is None
    assert (stop_of(result)["reason"] == "done") == complete
    assert any(e.t == "delta" and e.text == claim for e in events) == complete
    assert [n for n, _ in rig.mcp if n.startswith("generate_")] == ["generate_" + k for k in generated]
    assert rig.n == len(plan) + 1
    if not complete:
        assert stop_of(result)["sub"] == "self_check_failed"
        assert result.run["self_check"]["by_kind"][missing]["missing"] == 1
    assert set(result.run["self_check"]["by_kind"]) == {"image", "video"}


@pytest.mark.parametrize("change", ["copy", "replace", "missing", "surviving_copy"])
async def test_paired_sources_at_last_read(monkeypatch, store, change, tmp_path, paired_clip):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    Image.new("RGB", (16, 16), "red").save(tmp_path / "a.png")
    Image.new("RGB", (16, 16), "blue").save(tmp_path / "b.png")
    (tmp_path / "v.mp4").write_bytes(paired_clip)
    # waitResults expands each source to *all* its placements. The arrays do not zip.
    a, b, v = (f"/api/view?filename={key}&type=output" for key in ("a.png", "b.png", "v.mp4"))
    live = {"shape:a": a, "shape:copy": a, "shape:b": b, "shape:v": v}
    reads = []

    def tool(name, args, _):
        if name == "get_canvas":
            assert set(args["ids"]) == set(live)
            if reads:
                if change == "surviving_copy":
                    del live["shape:a"]
                elif change == "copy":
                    del live["shape:b"]
                else:
                    live["shape:v"] = None if change == "missing" else "/api/view?filename=old.mp4&type=output"
            reads.append(name)
            return json.dumps({"shapes": [{"id": sid, "type": "video" if sid == "shape:v" else "image", "url": src}
                                          for sid, src in reversed(list(live.items()))]})
        if name == "wait_generation":
            return json.dumps({"results": [
                {"id": "stills", "status": "done", "delivered": 2, "urls": [a, b],
                 "shapes": ["shape:a", "shape:copy", "shape:b"]},
                {"id": "motion", "status": "done", "delivered": 1, "urls": [v], "shapes": ["shape:v"]}]})
        return json.dumps({"ids": [{"generate_image": "stills", "generate_video": "motion"}[name]]})

    async def approved(*args, **kwargs):
        return "start"

    claim = "All files are ready."
    script = [calls(("generate_image", {"prompt": "two posters"})), calls(("generate_video", {"prompt": "loop"})),
              calls(("wait_generation", {"ids": ["stills", "motion"]})), reply(claim)]
    rig = Rig(monkeypatch, script, store=store, mcp=tool, prices={"generate_image": 0, "generate_video": 0})
    monkeypatch.setattr(rig.p, "_confirm_plan", approved)
    result, events = await rig.send("交付两张静帧和一段循环视频。")
    assert len(reads) == 2
    complete = change == "surviving_copy"
    assert (stop_of(result)["reason"] == "done") == complete
    assert any(e.t == "delta" and e.text == claim for e in events) == complete
    assert [n for n, _ in rig.mcp if n.startswith("generate_")] == ["generate_image", "generate_video"]
    check = result.run["self_check"]
    assert "/api/view" not in json.dumps(check)
    still, clip = check["by_kind"]["image"], check["by_kind"]["video"]
    assert still["generated"] == 2 and still["placed"] == (1 if change == "copy" else 2)
    assert clip["generated"] == 1 and clip["placed"] == (0 if change in ("missing", "replace") else 1)
    if not complete:
        assert check["missing"] == 1 and stop_of(result)["sub"] == "self_check_failed"


def test_paired_sources_stay_with_their_job():
    from ComfyArt.bot.self_check import check

    def block(name, data):
        return {"type": "tool_result", "name": name, "text": json.dumps(data)}

    jobs = [block("generate_image", {"ids": ["print"]}), block("generate_video", {"ids": ["a", "b"]})]
    # The still uses the legacy response without a source list.
    results = [{"id": "print", "shapes": ["p"], "status": "done"}]
    results.extend({"id": k, "status": "done", "urls": [k], "shapes": [k]} for k in ("a", "b"))
    types = {"p": "image", "a": "video", "b": "video"}

    def verify(a, b):
        return check("交付一张静帧和两段动态视频。", jobs + [block("wait_generation", {"results": results})],
                     set(types), canvas_types=types, canvas_sources={"a": a, "b": b})

    assert verify("a", "b").passed
    assert verify("b", "a").missing == 2
    results[1]["urls"] = []
    assert verify("a", "b").media_unverified


@pytest.mark.parametrize("scenario", ["late_clip", "offline", "other_missing", "legacy"])
async def test_paired_visibility_resume_without_new_model_or_job(monkeypatch, store, scenario):
    # Two placements of the same video, one always hidden. The other becomes
    # clipped after the first canvas read, then a user restores it on the page.
    jobs = {"generate_image": "a", "generate_video": "b"}
    clipped = {"not_visible": "clipped"}
    states = iter([{} if scenario == "late_clip" else clipped, None if scenario == "offline" else clipped,
                   "legacy" if scenario == "legacy" else {"not_visible": "transparent"}, {}])

    def tool(name, args, _):
        if name == "get_canvas":
            state = next(states)
            if state is None:
                raise OSError("offline")
            poster = "old" if scenario == "other_missing" and state else "poster"
            marker = {} if state == "legacy" else {"media_visibility_checked": True}
            if not marker:
                state = {}
            return json.dumps({**marker, "shapes": [
                {"id": "p", "type": "image", "url": poster},
                {"id": "v", "type": "video", "url": "clip", "not_visible": "hidden"},
                {"id": "copy", "type": "video", "url": "clip", **state}]})
        if name == "wait_generation":
            return json.dumps({"results": [
                {"id": "a", "status": "done", "urls": ["poster"], "shapes": ["p"], "delivered": 1},
                {"id": "b", "status": "done", "urls": ["clip"], "shapes": ["v", "copy"], "delivered": 1}]})
        return json.dumps({"ids": [jobs[name]]})

    async def approved(*args, **kwargs):
        return "start"

    claim = "Both files are ready."
    script = [calls((k, {"prompt": v})) for k, v in jobs.items()]
    script.extend([calls(("wait_generation", {"ids": ["a", "b"]})), reply(claim)])
    rig = Rig(monkeypatch, script, store=store, mcp=tool, prices=dict.fromkeys(jobs, 0))
    monkeypatch.setattr(rig.p, "_confirm_plan", approved)
    result, events = await rig.send("交付一张静帧和一段循环视频。")
    assert not any(e.t == "delta" and e.text == claim for e in events)
    for attempt in range(2):
        assert stop_of(result)["sub"] == "self_check_failed"
        video = result.run["self_check"]["by_kind"]["video"]
        if (scenario, attempt) not in (("offline", 0), ("legacy", 1)):
            assert video["media_not_visible"]
        assert video["generated"] == 1
        assert not video["placed"] and not video.get("pending")
        assert "无需重新生成" in next(e.input for e in events if e.t == "run_stop")["copy"]["zh"]["body"]
        result, events = await rig.send("继续", resume=result.run["run_id"])
    assert stop_of(result)["reason"] == "done"
    assert result.run["self_check"]["by_kind"]["video"]["placed_ids"] == ["copy"]
    assert [n for n, _ in rig.mcp if n in jobs] == list(jobs)
    assert len(rig.requests) == len(script) and list(states) == []


@pytest.mark.parametrize("change", ["missing", "same_size_swap"])
async def test_paired_output_files_rechecked_on_finish_and_continue(monkeypatch, store, tmp_path, paired_clip, change):
    from hashlib import sha256

    import folder_paths

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    output = tmp_path / "wavespeed"
    output.mkdir()
    still, clip = output / "still.png", output / "clip.mp4"
    Image.new("RGB", (16, 16), "red").save(still)
    # Change only an unused MP4 box, so the replacement is still playable.
    clip_bytes = paired_clip + b"\x00\x00\x00\x09freea"
    replacement = clip_bytes[:-1] + b"b" if change == "same_size_swap" else None
    clip.write_bytes(clip_bytes)
    jobs = {"generate_image": "image", "generate_video": "video"}
    shapes = [{"id": f"shape:{kind}", "type": kind,
               "url": f"/api/view?filename={path.name}&subfolder=wavespeed&type=output"}
              for kind, path in (("image", still), ("video", clip))]
    reads = 0

    def tool(name, args, _):
        nonlocal reads
        if name == "get_canvas":
            assert set(args["ids"]) == {shape["id"] for shape in shapes}
            reads += 1
            if reads == 1:
                assert still.stat().st_size and clip.stat().st_size
            elif reads == 2:
                if replacement is None:
                    clip.unlink()
                else:
                    assert replacement != clip_bytes and len(replacement) == len(clip_bytes)
                    clip.write_bytes(replacement)
            if reads == 4:  # A reconnect to an older client cannot prove recovery.
                return json.dumps({"shapes": shapes})
            return json.dumps({"media_visibility_checked": True, "shapes": shapes})
        if name == "wait_generation":
            return json.dumps({"results": [
                {"id": shape["type"], "status": "done", "delivered": 1,
                 "urls": [shape["url"]], "shapes": [shape["id"]]}
                for shape in shapes]})
        return json.dumps({"ids": [jobs[name]]})

    async def approved(*args, **kwargs):
        return "start"

    claim = "Both files are ready."
    script = [calls((name, {"prompt": kind})) for name, kind in jobs.items()]
    script.extend([calls(("wait_generation", {"ids": list(jobs.values())})), reply(claim)])
    rig = Rig(monkeypatch, script, store=store, mcp=tool, prices=dict.fromkeys(jobs, 0))
    monkeypatch.setattr(rig.p, "_confirm_plan", approved)
    result, events = await rig.send("交付一张静帧和一段循环视频。")
    run_id = result.run["run_id"]
    assert (clip.read_bytes() if clip.exists() else None) == replacement

    for contents in (replacement or b"", clip_bytes):
        assert result.run["status"] == "paused"
        assert stop_of(result)["sub"] == "self_check_failed"
        check = result.run["self_check"]
        video = check["by_kind"]["video"]
        assert video["media_unavailable"] and video["missing"] == video["generated"] == 1
        assert check["by_kind"]["image"]["placed_ids"] == ["shape:image"]
        assert all(e.t != "delta" or claim not in e.text for e in events)
        card = next(e.input for e in events if e.t == "run_stop")
        diagnostics = json.dumps([check, card, result.error], ensure_ascii=False)
        assert not any(part in diagnostics for part in (str(tmp_path), "/api/view", clip.name, still.name))
        public = json.dumps([result.run, card, result.error, rig.requests], default=str)
        for payload in (clip_bytes, replacement, still.read_bytes()):
            if payload:
                assert sha256(payload).hexdigest() not in public
        clip.write_bytes(contents)
        result, events = await rig.send("继续", resume=run_id)

    assert stop_of(result)["sub"] == "self_check_failed"
    assert result.run["self_check"]["media_unverified"]
    result, _ = await rig.send("继续", resume=run_id)
    assert stop_of(result)["reason"] == "done"
    video = result.run["self_check"]["by_kind"]["video"]
    assert video["placed_ids"] == ["shape:video"] and not video.get("media_unavailable")
    assert len(rig.requests) == len(script) and reads == 5
    assert [name for name, _ in rig.mcp if name != "get_canvas"] == [*jobs, "wait_generation"]


@pytest.mark.parametrize("damage,kind,healthy", [
    ("truncated_png", "image", "video"),
    ("png_tail", "image", "video"),
    ("renamed_png", "video", "image"),
    ("truncated_mp4", "video", "image"),
    ("incomplete_tail", "video", "image"),
    ("open_mdat", "video", "image"),
])
async def test_paired_output_first_decode_recovers_on_continue(
    monkeypatch, store, tmp_path, paired_clip, damage, kind, healthy,
):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    files = {"image": tmp_path / "still.png", "video": tmp_path / "clip.mp4"}
    Image.new("RGB", (16, 16), "red").save(files["image"])
    if damage == "open_mdat":
        # The last box extends to EOF. Its length field cannot detect a missing
        # sample. Keep the header and restore this exact open-ended file later.
        size_at = paired_clip.index(b"mdat") - 4
        assert int.from_bytes(paired_clip[size_at:size_at + 4], "big") == len(paired_clip) - size_at
        paired_clip = paired_clip[:size_at] + bytes(4) + paired_clip[size_at + 4:]
    files["video"].write_bytes(paired_clip)
    valid = {media: path.read_bytes() for media, path in files.items()}
    png = valid["image"]
    damaged = {
        "truncated_png": png[:png.index(b"IDAT") + 6],
        "png_tail": png[:-4],
        "renamed_png": png,
        "truncated_mp4": paired_clip[:paired_clip.index(b"mdat") + 4],
        # The fast-start header and initial video frames are still playable.
        "incomplete_tail": paired_clip[:-256],
        "open_mdat": paired_clip[:-1],
    }
    files[kind].write_bytes(damaged[damage])
    assert files[kind].stat().st_size > 0

    jobs = {f"generate_{media}": media for media in files}
    shapes = [{"id": f"shape:{media}", "type": media, "url": f"/view?filename={path.name}&type=output"}
              for media, path in files.items()]

    def tool(name, args, _):
        if name == "get_canvas":
            assert set(args["ids"]) == {shape["id"] for shape in shapes}
            return json.dumps({"shapes": shapes})
        if name == "wait_generation":
            return json.dumps({"results": [
                {"id": shape["type"], "status": "done", "delivered": 1,
                 "urls": [shape["url"]], "shapes": [shape["id"]]}
                for shape in shapes]})
        return json.dumps({"ids": [jobs[name]]})

    async def approved(*args, **kwargs):
        return "start"

    claim = "Both files are ready."
    script = [calls((name, {"prompt": media})) for name, media in jobs.items()]
    script.extend([calls(("wait_generation", {"ids": list(jobs.values())})), reply(claim)])
    rig = Rig(monkeypatch, script, store=store, mcp=tool, prices=dict.fromkeys(jobs, 0))
    monkeypatch.setattr(rig.p, "_confirm_plan", approved)
    result, events = await rig.send("交付一张静帧和一段循环视频。")
    assert result.run["status"] == "paused"
    assert stop_of(result)["sub"] == "self_check_failed"
    pair = result.run["self_check"]["by_kind"]
    assert pair[kind]["media_unavailable"] and pair[kind]["missing"] == pair[kind]["generated"] == 1
    assert pair[healthy]["placed_ids"] == [f"shape:{healthy}"]
    assert all(e.t != "delta" or claim not in e.text for e in events)

    files[kind].write_bytes(valid[kind])
    run_id = result.run["run_id"]
    result, _ = await rig.send("继续", resume=run_id)
    assert result.run["run_id"] == run_id and stop_of(result)["reason"] == "done"
    pair = result.run["self_check"]["by_kind"]
    assert pair[kind]["placed_ids"] == [f"shape:{kind}"]
    assert pair[healthy]["placed_ids"] == [f"shape:{healthy}"]
    assert len(rig.requests) == len(script)
    assert [name for name, _ in rig.mcp if name != "get_canvas"] == [*jobs, "wait_generation"]


def test_paired_output_files_stay_in_output(monkeypatch, tmp_path):
    import folder_paths
    from ComfyArt.bot.agent_loop import _paired_output_available as available

    root = tmp_path / "output"
    root.mkdir()
    (tmp_path / "real.mp4").write_bytes(b"outside")
    (root / "locked.mp4").write_bytes(b"locked")
    (root / "locked.mp4").chmod(0)
    try:
        (root / "jump").symlink_to(tmp_path, target_is_directory=True)
        (root / "alias.mp4").symlink_to(tmp_path / "real.mp4")
        monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(root))
        import os

        if not os.access(root / "locked.mp4", os.R_OK):
            assert not available("/api/view?type=output&filename=locked.mp4")
        for query in ("filename=real.mp4&subfolder=jump", "filename=alias.mp4", "filename=..%2Freal.mp4",
                      "filename=real.mp4&subfolder=..", "filename=a&filename=b", "filename=a%00b"):
            assert not available("/api/view?type=output&" + query)
        assert available("https://example.invalid/api/view?filename=missing&type=output")
    finally:
        (root / "locked.mp4").chmod(0o600)
        for link in (root / "jump", root / "alias.mp4"):
            if link.is_symlink():
                link.unlink()


def test_pair_swap_during_read(monkeypatch, tmp_path):
    import os

    import folder_paths
    from ComfyArt.bot.agent_loop import _paired_output_available

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    path = tmp_path / "poster.png"
    payload = b"x" * 300_000
    path.write_bytes(payload)
    receipt = "/api/view?filename=poster.png"
    pins = {}
    read = os.read

    def truncate_after_first_chunk(fd, n):
        chunk = read(fd, n)
        if chunk:
            path.write_bytes(b"y")
        return chunk

    with monkeypatch.context() as m:
        m.setattr(os, "read", truncate_after_first_chunk)
        assert not _paired_output_available(receipt, pins)
    assert not pins
    path.write_bytes(payload)
    assert _paired_output_available(receipt, pins)
    path.write_bytes(payload[:-1] + b"z")
    assert not _paired_output_available(receipt, pins)
    path.write_bytes(payload)
    assert _paired_output_available(receipt, pins)


def test_pair_directory_replaced_during_read(monkeypatch, tmp_path):
    import os

    import folder_paths
    from ComfyArt.bot.agent_loop import _paired_output_available

    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
        pytest.skip("needs directory descriptors")
    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    folder = tmp_path / "new"
    folder.mkdir()
    (folder / "clip.mp4").write_bytes(b"original")
    read = os.read

    def switch_parent(fd, n):
        chunk = read(fd, n)
        if chunk:
            folder.rename(tmp_path / "old")
            folder.mkdir()
            (folder / "clip.mp4").write_bytes(b"switched")
        return chunk

    pins = {}
    with monkeypatch.context() as m:
        m.setattr(os, "read", switch_parent)
        assert not _paired_output_available("/view?filename=clip.mp4&subfolder=new", pins)
    assert not pins


def test_first_decode_svg_placeholder_does_not_pin(monkeypatch, tmp_path):
    from types import SimpleNamespace

    import folder_paths
    from ComfyArt.api import svg_image
    from ComfyArt.bot.agent_loop import _paired_output_available

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    path = tmp_path / "cover.svg"
    path.write_bytes(b"<svg/>")
    receipt = "/view?filename=cover.svg"
    pins = {}
    verdict = SimpleNamespace(status="preview_failed", preview_png=b"placeholder", download=path.read_bytes())
    monkeypatch.setattr(svg_image, "isolated_admit", lambda data: verdict)
    assert not _paired_output_available(receipt, pins, media_kind="image")
    assert not pins
    verdict.status = "normal"
    assert _paired_output_available(receipt, pins, media_kind="image")
    assert pins


@pytest.mark.parametrize("request_text,lang,requires_motion", [
    ("生成一张图片和一段动画。图片用于封面。", "zh", True),
    ("生成一张图片和一段循环视频。图片用于封面。", "zh", True),
    ("生成一张图片和一段视频。图片用于封面。", "zh", False),
    ("Make a loop and a poster.", "en", True),
])
async def test_paired_clip_motion_intent(monkeypatch, store, tmp_path, request_text, lang, requires_motion):
    await _check_clip(monkeypatch, store, tmp_path, request_text, lang,
                      "static_animation" if requires_motion else None)


@pytest.mark.parametrize("request_text,lang,frames", [
    ("交付一张静帧＋6 秒短循环。", "zh", 48),
    ("交付 6 秒静音循环 MP4 + 首帧静封。", "zh", 48),
    ("交付 1 张 3:4 静帧封面和 1 条 4 秒无声无缝循环。", "zh", 32),
    ("Deliver a 2.5-second loop and one still.", "en", 20),
    ("交付一段三秒视频和一张图片。", "zh", 24),
    ("Deliver a loop and one still. The source is 6 seconds.", "en", 0),
])
async def test_paired_duration_at_finish_and_continue(monkeypatch, store, tmp_path, request_text, lang, frames):
    await _check_clip(monkeypatch, store, tmp_path, request_text, lang,
                      "short_clip" if frames else None, moving=True, repair_frames=frames)


async def _check_clip(monkeypatch, store, tmp_path, request_text, lang, failure, *, moving=False, repair_frames=8, audio=None, webm=False, alpha=False, landscape=False, grain=False, solo=False, long_take=False, original_frames=8, later_cover=None, ask=None, video_tool="generate_video", repair_audio=None, first_container=None):
    import av
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    cover = Image.new("RGB", (96, 96), "black")
    # A first-frame fixture must match the square video even after audio repair.
    still = cover if "首帧静封" in request_text else cover.resize((72, 96))
    still.save(tmp_path / "cover.png")
    clip = tmp_path / ("clip.mov" if alpha else "clip.webm" if webm else "clip.mp4")

    def write_clip(path, *, moving, frames=8, audio=None):
        if grain:
            return _write_grain(path, moving)
        if alpha:
            # The replacement changes only opacity. The original changes hidden RGB.
            return _write_alpha(path, _FADE if moving else _HIDDEN)
        container = first_container if path == clip else None
        if container == "webm" or (webm and not container):
            return _write_webm(path, range(frames))
        base = cover
        if failure == "video_pixels" and path == clip:
            base = cover.resize((64, 64))
        if landscape:
            size = (96, 72) if path == clip else (72, 96)
            base = cover.resize(size)
        changed = base.copy()
        changed.paste("white", (40, 40, 56, 56))
        if later_cover:
            # Same histogram and dimensions. Only the positions differ.
            base.paste("white", (0, 0, 48, 96))
            changed.paste("black", (0, 0, 48, 96))
            changed.paste("white", (48, 0, 96, 96))
            if later_cover == "clip":
                # Only 1/64 of the picture changes, below a whole-frame threshold.
                changed = base.copy()
                changed.paste("black", (12, 12, 24, 24))
            if path == clip:
                changed.save(tmp_path / "cover.png")
            else:
                base, changed = changed, base
        with av.open(str(path), "w", format=container) as movie:
            stream = movie.add_stream("libx264rgb", rate=30 if long_take else 8)
            stream.codec_context.width, stream.codec_context.height = base.size
            stream.codec_context.pix_fmt = "rgb24"
            stream.codec_context.options = {"crf": "0"}
            write_audio = _add_clip_audio(movie, audio, frames)
            for i in range(frames):
                # For a closing still, the supplied picture matches every frame except the last.
                use_changed = i < frames - 1 if later_cover == "last" else moving and i == 4
                frame = av.VideoFrame.from_image(changed if use_changed else base)
                movie.mux(stream.encode(frame))
            movie.mux(stream.encode())
            write_audio()

    write_clip(clip, moving=moving, audio=audio, frames=265 if long_take else original_frames)
    jobs = {"generate_image": "image", video_tool: "video"}
    shapes = [
        {"id": f"shape:{kind}", "type": kind, "url": f"/api/view?filename={filename}&type=output"}
        for kind, filename in (("image", "cover.png"), ("video", clip.name))
    ]

    if solo:
        del jobs["generate_image"]
        shapes = [shape for shape in shapes if shape["type"] == "video"]

    def tool(name, args, _):
        if name == "ask_user" and ask:
            return json.dumps(ask[1])
        if name == "get_canvas":
            if "ids" in args or not solo:
                assert set(args["ids"]) == {shape["id"] for shape in shapes}
            return json.dumps({"media_visibility_checked": True, "shapes": shapes})
        if name == "wait_generation":
            return json.dumps({"results": [
                {"id": shape["type"], "status": "done", "delivered": 1,
                 "placed": True, "generation_succeeded": True, "urls": [shape["url"]], "shapes": [shape["id"]]}
                for shape in shapes
            ]})
        return json.dumps({"ids": [jobs[name]]})

    async def approved(*args, **kwargs):
        return "start"

    claim = "动画已完成。" if solo else "封面和短片都已完成。"
    script = [calls((name, {"id": "shape:source", "prompt": "slow pan", "loop": True}
                     if name == "animate_image" else {"prompt": kind})) for name, kind in jobs.items()]
    if ask:
        script.insert(0, calls(("ask_user", ask[0])))
    script.extend([calls(("wait_generation", {"ids": list(jobs.values())})), reply(claim)])
    rig = Rig(monkeypatch, script, store=store, mcp=tool, prices=dict.fromkeys(jobs, 0))
    monkeypatch.setattr(rig.p, "_confirm_plan", approved)
    result, events = await rig.send(request_text)
    if failure == "poster_pixels":
        assert result.run["status"] == "paused"
        pair = result.run["self_check"]["by_kind"]
        assert pair["image"]["actual_pixels"] == [72, 96]
        assert pair["image"]["requested_pixels"] == [144, 192]
        assert pair["video"]["placed_ids"] == ["shape:video"]
        assert "静图要求原生尺寸" in next(e.input for e in events if e.t == "run_stop")["copy"]["zh"]["body"]
        still.resize((144, 192)).save(tmp_path / "cover.png")
        run_id = result.run["run_id"]
        result, _ = await rig.send("继续", resume=run_id)
        assert result.run["run_id"] == run_id
        assert result.run["self_check"]["by_kind"]["image"]["placed_ids"] == ["shape:image"]
    elif failure == "cover_mismatch":
        assert result.run["status"] == "paused"
        pair = result.run["self_check"]["by_kind"]
        assert pair["image"]["cover_mismatch"] and not pair["image"]["placed_ids"]
        assert pair["video"]["placed_ids"] == ["shape:video"]
        card = next(e.input for e in events if e.t == "run_stop")
        assert ("末帧" if later_cover == "last" else "首帧") in card["copy"]["zh"]["body"]
        assert ("last frame" if later_cover == "last" else "first frame") in card["copy"]["en"]["body"]
        assert all(e.t != "delta" or claim not in e.text for e in events)
        if later_cover == "clip":
            replacement = tmp_path / "repair.mp4"
            write_clip(replacement, moving=True)
            replacement.replace(clip)
        else:
            cover.resize((160, 160)).convert("RGBA").save(tmp_path / "cover.png")
        run_id = result.run["run_id"]
        result, _ = await rig.send("继续", resume=run_id)
        assert result.run["run_id"] == run_id
        assert result.run["self_check"]["by_kind"]["image"]["placed_ids"] == ["shape:image"]
    elif failure == "still_ratio":
        assert result.run["status"] == "paused"
        assert stop_of(result)["sub"] == "self_check_failed"
        pair = result.run["self_check"]["by_kind"]
        assert pair["image"]["wrong_aspect"] and not pair["image"]["placed_ids"]
        assert pair["video"]["placed_ids"] == ["shape:video"]
        card = next(e.input for e in events if e.t == "run_stop")
        body = card["copy"][lang]["body"].casefold()
        assert "4:5" in body and ("静图" if lang == "zh" else "still") in body
        assert all(e.t != "delta" or claim not in e.text for e in events)
        Image.new("RGB", (80, 100), "navy").save(tmp_path / "cover.png")
        run_id = result.run["run_id"]
        result, _ = await rig.send("继续" if lang == "zh" else "continue", resume=run_id)
        assert result.run["run_id"] == run_id
        assert result.run["self_check"]["by_kind"]["image"]["placed_ids"] == ["shape:image"]
    elif failure:
        assert result.run["status"] == "paused"
        assert stop_of(result)["sub"] == "self_check_failed"
        pair = result.run["self_check"]["by_kind"]
        if failure == "video_pixels":
            assert pair["video"]["actual_pixels"] == [64, 64]
            assert pair["video"]["requested_pixels"] == [96, 96]
            assert not pair["video"]["placed_ids"]
        else:
            assert pair["video"][failure] is True
        if solo:
            assert set(pair) == {"video"}
        else:
            assert pair["image"]["placed_ids"] == ["shape:image"]
        card = next(e.input for e in events if e.t == "run_stop")
        body = card["copy"][lang]["body"].casefold()
        if failure == "video_pixels":
            assert "64×64" in body and "96×96" in body
            assert ("视频" if lang == "zh" else "video") in body
        elif failure == "unexpected_audio":
            assert ("非零" if lang == "zh" else "nonzero") in body
        elif failure == "audio_unverified":
            assert "无法核实" in body and "非零" not in body
        elif failure == "missing_audio":
            assert ("有声" if lang == "zh" else "with sound") in body
        elif failure == "container_unverified":
            expected = "webm" if webm else "mp4"
            assert expected in body and pair["video"]["requested_container"] == expected
            assert not pair["video"]["placed_ids"]
        elif failure == "wrong_aspect":
            assert "3:4" in body and ("画幅" if lang == "zh" else "aspect ratio") in body
        elif failure == "probe_limited":
            assert ("检查上限" if lang == "zh" else "check limit") in body
            assert not any(pair["video"].get(k) for k in ("static_animation", "unverified_motion", "short_clip"))
        elif failure == "unverified_motion":
            assert ("压缩" if lang == "zh" else "compression") in body
            assert not pair["video"].get("static_animation")
        elif failure == "short_clip":
            seconds = repair_frames / 8
            assert pair["video"]["requested_seconds"] == seconds
            assert f"{seconds:g}" in body and ("时长不足" if lang == "zh" else "shorter") in body
        else:
            assert any(word in body for word in (("静止",) if lang == "zh" else ("static", "identical")))
        assert all(e.t != "delta" or claim not in e.text for e in events)

        replacement = tmp_path / ("replacement" + clip.suffix)
        write_clip(replacement, moving=True, frames=repair_frames,
                   audio=repair_audio)
        replacement.replace(clip)
        run_id = result.run["run_id"]
        result, _ = await rig.send("继续" if lang == "zh" else "continue", resume=run_id)
        assert result.run["run_id"] == run_id

    assert stop_of(result)["reason"] == "done"
    assert result.run["self_check"]["by_kind"]["video"]["placed_ids"] == ["shape:video"]
    assert len(rig.requests) == len(script)
    expected = (["ask_user"] if ask else []) + [*jobs, "wait_generation"]
    assert [name for name, _ in rig.mcp if name != "get_canvas"] == expected


def test_paired_duration_after_count_confirmation():
    from ComfyArt.bot import self_check as sc

    image, video = sc._paired_goals("交付两张静帧和一段6秒动画。")
    plan = {"steps": [{"tool": "generate_video", "arguments": {"count": 2}}]}
    blocks = [
        {"type": "tool_use", "name": "quote_plan", "id": "p", "input": plan},
        {"type": "tool_result", "name": "quote_plan", "id": "p", "text": '{"start":true}'},
    ]
    revised = sc._generation_check(video, blocks, set(), paired_batches=[]).goal
    assert image.count == 2 and video.count == 1
    assert revised.count == 2 and revised.requires_motion and revised.requested_seconds == 6
    assert sc._paired_goals("交付一张 3:4 静帧封面和 4 秒循环 MP4 的分镜。") is None


def test_paired_duration_ignores_audio_tail(tmp_path):
    import av
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "trailer.mp4"
    with av.open(str(path), "w") as movie:
        video = movie.add_stream("libx264rgb", rate=25)
        video.codec_context.width = video.codec_context.height = 32
        video.codec_context.pix_fmt = "rgb24"
        audio = movie.add_stream("aac", rate=16000)
        for i in range(25):
            picture = Image.new("RGB", (32, 32), (i * 10, 0, 0))
            movie.mux(video.encode(av.VideoFrame.from_image(picture)))
        movie.mux(video.encode())
        silence = av.AudioFrame(format="fltp", layout="stereo", samples=48000)
        silence.sample_rate = 16000
        for plane in silence.planes:
            plane.update(bytes(plane.buffer_size))
        movie.mux(audio.encode(silence))
        movie.mux(audio.encode())
    with av.open(str(path)) as movie:
        assert movie.duration >= 3 * av.time_base
    with path.open("rb") as f:
        args = f.fileno(), path.name, "video", path.stat().st_size
        assert agent_loop._paired_decodable(*args, requested_seconds=1.04)
        with pytest.raises(self_check.ShortClip):
            agent_loop._paired_decodable(*args, requested_seconds=3)


def _add_clip_audio(movie, audio, video_frames):
    """Declare the stream before video muxing and return a writer for later."""
    if audio is None:
        return lambda: None

    from struct import pack

    import av

    rate = 16_000
    count = {"over_limit": 5, "second_track": 2, "default_second": 2}.get(audio, 1)
    tracks = [movie.add_stream("aac", rate=rate) for _ in range(count)]
    if audio == "default_second":
        tracks[1].disposition = 1  # AV_DISPOSITION_DEFAULT

    def write_track(stream, signal):
        sample_count = video_frames * rate // 8
        frame = av.AudioFrame(format="fltp", layout="stereo", samples=sample_count)
        frame.sample_rate = rate
        for plane in frame.planes:
            plane.update(bytes(plane.buffer_size))
        if signal:
            # A single right-channel impulse three quarters into the clip.
            buf = bytearray(frame.planes[1].buffer_size)
            pos = (sample_count * 3 // 4) * 4
            buf[pos:pos + 4] = pack("=f", 0.8)
            frame.planes[1].update(buf)
        movie.mux(stream.encode(frame))
        movie.mux(stream.encode())

    def write_audio():
        for i, stream in enumerate(tracks):
            write_track(stream, (audio == "late_noise" and i == 0) or (audio in ("second_track", "default_second") and i == 1))

    return write_audio


@pytest.mark.parametrize(
    "request_text,lang,audio,failure",
    [
        ("交付一张静帧和一段静音循环视频。", "zh", "late_noise", "unexpected_audio"),
        ("Deliver a silent loop and one still.", "en", "late_noise", "unexpected_audio"),
        ("交付一张静帧和一段静音循环视频。", "zh", "zeros", None),
        ("Deliver a loop and one still. The source is silent.", "en", "late_noise", None),
        ("交付一张 3:4 静帧封面和一条短无声无缝循环。", "zh", "second_track", "unexpected_audio"),
        ("交付 1 秒静音循环 MP4 + 首帧静封。", "zh", "over_limit", "audio_unverified"),
    ],
)
async def test_paired_silence_at_finish_and_continue(
    monkeypatch, store, tmp_path, request_text, lang, audio, failure,
):
    await _check_clip(
        monkeypatch, store, tmp_path, request_text, lang, failure,
        moving=True, audio=audio,
    )


def test_paired_silence_scope():
    from ComfyArt.bot import self_check as sc

    for text, required in [
        ("交付一张静帧和一段视频，视频必须静音。", True),
        ("交付一张静帧和一段视频，参考视频必须静音。", False),
        ("Deliver one still and a video with no audio.", True),
        ("Deliver one still and a video with no audio description.", False),
        ("Deliver a seamless silent loop and a poster.", True),
    ]:
        image, video = sc._paired_goals(text)
        assert not image.requires_silence and video.requires_silence is required, text


def test_paired_silence_unknown_duration(tmp_path):
    import av
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "incomplete-evidence.mkv"
    with av.open(str(path), "w", format="matroska") as movie:
        stream = movie.add_stream("libx264rgb", rate=8)
        stream.codec_context.width = stream.codec_context.height = 32
        stream.codec_context.pix_fmt = "rgb24"
        write_audio = _add_clip_audio(movie, "zeros", 8)
        for i in range(8):
            movie.mux(stream.encode(av.VideoFrame.from_image(Image.new("RGB", (32, 32), (i, 0, 0)))))
        movie.mux(stream.encode())
        write_audio()
    with av.open(str(path)) as movie:
        assert movie.streams.audio[0].duration is None
    with path.open("rb") as f, pytest.raises(self_check.UnverifiedAudio):
        agent_loop._paired_decodable(f.fileno(), path.name, "video", path.stat().st_size, requires_silence=True)


def _write_webm(path, indices, *, tail=False):
    from fractions import Fraction

    import av

    with av.open(str(path), "w", format="webm") as movie:
        video = movie.add_stream("libvpx", rate=8)
        video.codec_context.width = video.codec_context.height = 32
        video.codec_context.pix_fmt = "yuv420p"
        video.codec_context.time_base = Fraction(1, 8)
        if tail:
            audio = movie.add_stream("libopus", rate=48000)
        for i in indices:
            picture = Image.new("RGB", (32, 32), ((i % 4) * 60, 0, 0))
            frame = av.VideoFrame.from_image(picture)
            frame.pts, frame.time_base = i, Fraction(1, 8)
            for packet in video.encode(frame):
                packet.duration = 1
                movie.mux(packet)
        for packet in video.encode():
            packet.duration = 1
            movie.mux(packet)
        if tail:
            silence = av.AudioFrame(format="s16", layout="stereo", samples=48000 * 3)
            silence.sample_rate = 48000
            for plane in silence.planes:
                plane.update(bytes(plane.buffer_size))
            movie.mux(audio.encode(silence))
            movie.mux(audio.encode())


@pytest.mark.parametrize("media_kind,tail", [("video", False), ("animation", True)])
def test_paired_webm_short_video_without_track_duration(tmp_path, media_kind, tail):
    from fractions import Fraction

    import av
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "short-loop.webm"
    _write_webm(path, range(4), tail=tail)
    with av.open(str(path), format="matroska") as movie:
        video = movie.streams.video[0]
        assert not video.duration
        if tail:
            assert movie.duration >= 3 * av.time_base
        spans = [(p.pts * p.time_base, p.duration * p.time_base)
                 for p in movie.demux(video) if p.size]
        assert [(t - spans[0][0], d) for t, d in spans] == [
            (Fraction(i, 8), Fraction(1, 8)) for i in range(4)
        ]
    with path.open("rb") as f:
        args = f.fileno(), path.name, media_kind, path.stat().st_size
        assert agent_loop._paired_decodable(*args)
        assert agent_loop._paired_decodable(*args, requested_seconds=0.5)
        with pytest.raises(self_check.ShortClip):
            agent_loop._paired_decodable(*args, requested_seconds=2)


def test_paired_webm_variable_rate_last_picture_counts(tmp_path):
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "variable.webm"
    _write_webm(path, [0, 1, 10, 47])
    with path.open("rb") as f:
        args = f.fileno(), path.name, "animation", path.stat().st_size
        assert agent_loop._paired_decodable(*args, requested_seconds=6)
        with pytest.raises(self_check.ShortClip):
            agent_loop._paired_decodable(*args, requested_seconds=7)


async def test_paired_webm_resume_without_resubmission(monkeypatch, store, tmp_path):
    await _check_clip(monkeypatch, store, tmp_path, "交付一张静帧＋6 秒短循环。", "zh",
                      "short_clip", moving=True, repair_frames=48, webm=True)


_FADE = [(241, 148, 62, a) for a in (64, 192, 64)]
_HIDDEN = [(255, 0, 0, 0), (0, 0, 255, 0)]


def _write_alpha(path, colors):
    import av

    with av.open(str(path), "w", format="mov") as movie:
        video = movie.add_stream("qtrle", rate=8)
        codec = video.codec_context
        codec.width, codec.height, codec.pix_fmt = 34, 32, "argb"
        for color in colors:
            image = Image.new("RGBA", (34, 32), (7, 12, 18, 255))
            image.paste(color, (2, 4, 20, 26))
            frame = av.VideoFrame.from_bytes(image.tobytes(), *image.size, format="rgba")
            movie.mux(video.encode(frame))
        movie.mux(video.encode())
    with av.open(str(path)) as movie:
        decoded = [f.reformat(format="rgba") for f in movie.decode(video=0)]
        assert len(decoded) == len(colors)
        for frame, color in zip(decoded, colors):
            plane = frame.planes[0]
            assert bytes(plane)[4 * plane.line_size + 8:4 * plane.line_size + 12] == bytes(color)


@pytest.mark.parametrize("colors,static", [
    (_HIDDEN, True),
    (_FADE, False),
    ([(0, 0, 0, 1), (1, 0, 0, 1)], False),
    ([(3, 4, 5, 255)] * 2, True),
])
def test_paired_alpha_pixels(tmp_path, colors, static):
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "alpha.mov"
    _write_alpha(path, colors)
    with path.open("rb") as f:
        args = f.fileno(), path.name
        length = path.stat().st_size
        assert agent_loop._paired_decodable(*args, "video", length)
        if static:
            with pytest.raises(self_check.StaticAnimation):
                agent_loop._paired_decodable(*args, "animation", length)
        else:
            assert agent_loop._paired_decodable(*args, "animation", length)


async def test_paired_alpha_resume(monkeypatch, store, tmp_path):
    await _check_clip(monkeypatch, store, tmp_path, "生成一张图片和一段动画。图片用于封面。", "zh",
                      "static_animation", alpha=True)


@pytest.mark.parametrize("text,locale", [
    ("交付一张静帧和一条 3:4 1秒静音循环。", "zh"),
    ("Deliver a 3:4 silent loop and one poster.", "en"),
])
async def test_paired_aspect_resume(monkeypatch, store, tmp_path, text, locale):
    await _check_clip(monkeypatch, store, tmp_path, text, locale,
                      "wrong_aspect", moving=True, landscape=True)


def test_paired_aspect_scope():
    from ComfyArt.bot.self_check import _paired_goals

    assert _paired_goals("交付一张 3:4 静帧和一段视频。")[1].requested_aspect is None
    assert _paired_goals("Deliver a poster and a 3:4 video script.") is None
    assert _paired_goals("不要生成一张海报和一条3:4视频。") is None
    image, clip = _paired_goals("交付一张 4:5 静帧和两条 3：4 6秒无声循环。")
    assert image.count == 1 and image.requested_aspect == (4, 5)
    assert clip.count == 2 and clip.requested_aspect == (3, 4)
    assert clip.requires_motion and clip.requires_silence and clip.requested_seconds == 6
    _, other = _paired_goals("Deliver a 4:5 poster and a 6-second 3:4 silent loop.")
    assert other.requested_aspect == (3, 4) and other.requested_seconds == 6
    assert _paired_goals("交付一张静帧和一条6秒3:4循环。")[1].requested_aspect == (3, 4)


@pytest.mark.parametrize("size,rotation,sar,ok", [
    ((72, 96), 0, (1, 1), True), ((96, 72), 0, (1, 1), False),
    ((96, 72), 90, (1, 1), True), ((72, 96), -90, (1, 1), False),
    ((96, 96), 0, (3, 4), True), ((72, 96), 0, (4, 3), False),
])
def test_paired_aspect_display(tmp_path, size, rotation, sar, ok):
    from fractions import Fraction

    import av
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "geometry.mp4"
    with av.open(str(path), "w") as movie:
        stream = movie.add_stream("libx264", rate=8)
        stream.codec_context.width, stream.codec_context.height = size
        stream.codec_context.pix_fmt = "yuv420p"
        if rotation:
            stream.set_display_rotation(rotation)
        stream.codec_context.sample_aspect_ratio = Fraction(*sar)
        for color in ("black", "white"):
            movie.mux(stream.encode(av.VideoFrame.from_image(Image.new("RGB", size, color))))
        movie.mux(stream.encode())
    with av.open(str(path)) as movie:
        frame = next(movie.decode(video=0))
        assert (frame.width, frame.height) == size and frame.rotation == rotation
        assert movie.streams.video[0].sample_aspect_ratio == Fraction(*sar)
    with path.open("rb") as f:
        args = f.fileno(), path.name, "video", path.stat().st_size
        assert agent_loop._paired_decodable(*args)
        if ok:
            assert agent_loop._paired_decodable(*args, requested_aspect=(3, 4))
        else:
            with pytest.raises(self_check.WrongAspect):
                agent_loop._paired_decodable(*args, requested_aspect=(3, 4))


def test_paired_aspect_after_noun():
    from ComfyArt.bot.self_check import _paired_goals

    for brief in ("交付一张静帧和一段视频（3:4）。", "Deliver a poster and a video in 3:4.",
                  "交付一段循环（3:4）和一张静帧（4:5）。", "Deliver a silent 3:4 loop and one poster.",
                  "交付一张图片和一条无声 3:4 循环。"):
        assert _paired_goals(brief)[1].requested_aspect == (3, 4), brief
    assert _paired_goals("Deliver a loop and a poster (4:5).")[1].requested_aspect is None


@pytest.mark.parametrize("brief,lang", [
    ("交付一张 4:5 海报和一条 1:1 静音循环。", "zh"),
    ("Deliver a 1:1 silent loop and one poster (4:5).", "en"),
])
async def test_paired_still_ratio_resume(monkeypatch, store, tmp_path, brief, lang):
    await _check_clip(monkeypatch, store, tmp_path, brief, lang, "still_ratio", moving=True)


def test_paired_still_ratio_scope():
    from ComfyArt.bot.self_check import _paired_goals

    for brief in ("交付一张海报（4：5）和一条3:4循环。",
                  "交付一条3:4循环和一张4:5海报。",
                  "Deliver a poster in 4:5 and a 3:4 silent loop.",
                  "Deliver a 3:4 silent loop and a poster in 4:5."):
        still, clip = _paired_goals(brief)
        assert still.requested_aspect == (4, 5) and clip.requested_aspect == (3, 4)
    for brief in ("参考 3:4。交付一张静帧和一个 4:5 视频。",
                  "Deliver one poster and a 4:5 video.",
                  "交付一张 800×600 海报和一段视频。"):
        assert _paired_goals(brief)[0].requested_aspect is None
    assert _paired_goals("交付一张 4:5 海报和一条循环。")[1].requested_aspect is None
    assert _paired_goals("交付一张 4:5 海报（1:1）和一条循环。")[0].requested_aspect is None
    assert _paired_goals("Deliver one poster 1:1 and a video storyboard.") is None
    assert _paired_goals("Deliver a loop and a poster in 9:19.5.")[0].requested_aspect is None
    assert _paired_goals("Deliver a poster and a loop in 9:19.5.")[1].requested_aspect is None
    assert _paired_goals("Deliver a loop and a poster in 4:5.")[0].requested_aspect == (4, 5)


def test_paired_still_ratio_decoded_dimensions(tmp_path, monkeypatch):
    from ComfyArt.api import svg_image
    from ComfyArt.bot import agent_loop, self_check

    def probe(path, ratio):
        with path.open("rb") as f:
            return agent_loop._paired_decodable(f.fileno(), path.name, "image", path.stat().st_size,
                                                requested_aspect=ratio)

    png = tmp_path / "portrait.png"
    Image.new("L", (1638, 2048)).save(png)
    assert probe(png, (4, 5))
    with pytest.raises(self_check.WrongAspect):
        probe(png, (5, 4))
    jpg = tmp_path / "phone.jpg"
    exif = Image.Exif()
    exif[274] = 6
    Image.new("L", (2048, 880)).save(jpg, exif=exif)
    assert probe(jpg, (9, 21))
    with pytest.raises(self_check.WrongAspect):
        probe(jpg, (21, 9))
    svg = tmp_path / "cover.svg"
    svg.write_bytes(b'<svg width="80" height="100"><rect width="80" height="100"/></svg>')
    monkeypatch.setattr(svg_image, "isolated_admit", svg_image.admit)
    assert probe(svg, (4, 5))
    with pytest.raises(self_check.WrongAspect):
        probe(svg, (1, 1))
    png.write_bytes(png.read_bytes()[:-4])
    assert not probe(png, (5, 4))


def _write_grain(path, moving):
    import random

    import av

    # Identical inputs spanning two GOPs, except for the replacement's brief glint.
    base = Image.frombytes("L", (96, 96), random.Random(911).randbytes(96**2)).convert("RGB")
    glint = base.copy()
    glint.paste("white", (46, 46, 52, 52))
    with av.open(str(path), "w") as movie:
        stream = movie.add_stream("libx264", rate=12)
        stream.codec_context.width, stream.codec_context.height = base.size
        stream.codec_context.pix_fmt = "yuv420p"
        stream.codec_context.options = {"crf": "23", "g": "12", "threads": "1"}
        for i in range(24):
            frame = av.VideoFrame.from_image(glint if moving and i == 17 else base)
            movie.mux(stream.encode(frame))
        movie.mux(stream.encode())
    if not moving:
        with av.open(str(path)) as movie:
            assert len({frame.to_image().tobytes() for frame in movie.decode(video=0)}) > 1


@pytest.mark.parametrize("text,locale,failure", [
    ("生成一张图片和一段动画。图片用于封面。", "zh", "unverified_motion"),
    ("Deliver a silent loop and one poster.", "en", "unverified_motion"),
    ("交付一张图片和一段视频。", "zh", None),
])
async def test_paired_grain(monkeypatch, store, tmp_path, text, locale, failure):
    await _check_clip(monkeypatch, store, tmp_path, text, locale, failure, grain=True)


def test_paired_grain_soft_fade():
    from ComfyArt.bot.agent_loop import _motion_above_noise

    # A sustained three-level fade matters, the same delta in one block does not.
    first = Image.new("RGB", (12, 12), (85,) * 3)
    dim = Image.new("RGB", first.size, (88,) * 3)
    assert _motion_above_noise(first, dim)
    local = first.copy()
    local.paste(dim.crop((0, 0, 1, 1)), (0, 0))
    assert not _motion_above_noise(first, local)


@pytest.mark.parametrize("brief,lang", [
    ("交付一段 1 秒静音动画。", "zh"),
    ("Create a 1-second silent loop.", "en"),
])
async def test_solo_motion(monkeypatch, store, tmp_path, brief, lang):
    await _check_clip(monkeypatch, store, tmp_path, brief, lang, "static_animation", solo=True)


def test_solo_motion_scope():
    from ComfyArt.bot import agent_loop as loop, self_check as sc

    for text in ("交付一段 4:3 2秒静音标志动画。", "Create a 4:3 2-second silent logo animation."):
        check = sc.check(text, [])
        assert set(check.by_kind) == {"video"}
        goal = check.goal
        assert goal.count == 1 and goal.requires_motion and goal.requires_silence
        assert goal.requested_aspect == (4, 3) and goal.requested_seconds == 2
    for text in ("确认后再生成一段动画。", "交付一段动画的脚本。", "不要生成一段动画。",
                 "Create an animation storyboard.", "Generate a video.", "Create a loop.",
                 "Create a 2-second loop.", "Generate both animations.", "Generate two animations.", "Generate an animation?"):
        assert sc._solo_animation(text) is None
    assert set(sc.check("交付一张海报和一段动画。", []).by_kind) == {"video", "image"}
    src = "/view?filename=clip.mp4&type=output"
    for url in ("https://example.invalid/clip.mp4", src.replace("output", "temp"), src.replace("output", "input")):
        assert not loop._paired_output_available(url, require_output=True)
    item = sc.SelfCheck(goal, placed_ids=["a"])
    for receipt in ({}, {"urls": ["wrong"]}):
        assert sc._live_pair_ids(item, [(["a"], receipt)], {"a": src}, lambda *_: True,
                                 require_receipt=True) == ([], False, True)


@pytest.mark.parametrize("text,lang,failure,solo", [
    ("交付一张海报和一段8秒静音动画。", "zh", "probe_limited", False),
    ("Create an 8-second silent animation.", "en", "probe_limited", True),
    ("交付一张海报和一段8秒静音视频。", "zh", None, False),
])
async def test_motion_budget_resume(monkeypatch, store, tmp_path, text, lang, failure, solo):
    await _check_clip(monkeypatch, store, tmp_path, text, lang, failure, solo=solo,
                      long_take=True, repair_frames=265)


def test_motion_budget_webm(tmp_path):
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "moving.webm"
    _write_webm(path, range(265))
    with path.open("rb") as f:
        args = f.fileno(), path.name, "animation", path.stat().st_size
        assert agent_loop._paired_decodable(*args, requested_seconds=30)
        with pytest.raises(self_check.ProbeLimit):
            agent_loop._paired_decodable(*args, requested_seconds=34)


def test_motion_budget_large_frame(tmp_path):
    import av
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "wide.mp4"
    with av.open(str(path), "w") as movie:
        stream = movie.add_stream("libx264rgb", rate=24)
        stream.codec_context.width, stream.codec_context.height = 2112, 2016
        stream.codec_context.pix_fmt = "rgb24"
        stream.codec_context.thread_count = 1
        stream.codec_context.options = {"crf": "0", "preset": "ultrafast"}
        for _ in range(2):
            movie.mux(stream.encode(av.VideoFrame.from_image(Image.new("RGB", (2112, 2016)))))
        movie.mux(stream.encode())
    with path.open("rb") as f:
        size = path.stat().st_size
        assert agent_loop._paired_decodable(f.fileno(), path.name, "video", size)
        with pytest.raises(self_check.ProbeLimit):
            agent_loop._paired_decodable(f.fileno(), path.name, "animation", size)


async def test_postposed_silence_resume(monkeypatch, store, tmp_path):
    await _check_clip(
        monkeypatch, store, tmp_path, "交付 6 秒无缝循环静音 MP4 + 首帧静封。", "zh",
        "unexpected_audio", moving=True, original_frames=48, repair_frames=48, audio="late_noise",
    )


def test_postposed_silence_scope():
    from ComfyArt.bot import self_check as sc

    for text in ("交付 6 秒无缝循环静音 MP4 + 首帧静封。",
                 "制作一张海报和一段6秒循环无声 WebM。"):
        image, video = sc._paired_goals(text)
        assert image.count == video.count == 1 and not image.requires_silence
        assert video.requires_motion and video.requires_silence and video.requested_seconds == 6
    solo = sc._solo_animation("请制作一段3:4动画 静音 MP4。")
    assert solo.requires_silence and solo.requested_aspect == (3, 4)
    assert sc._paired_goals("交付一张海报和一段循环静音 MP4 的分镜。") is None
    assert sc._paired_goals("6 秒无缝循环静音 MP4 + 首帧静封") is None
    assert not sc._paired_goals("制作一张海报和一段循环，参考片静音。")[1].requires_silence


def _delivery_card():
    from ComfyArt.api import bot_asks
    from ComfyArt.api.mcp_tools.bot_tools import question_result

    card = {"questions": [
        {"id": "look", "prompt": "选一种构图", "allow_other": True,
         "options": [{"id": "a", "label": "中心"}, {"id": "b", "label": "对角"}]},
        {"id": "out", "prompt": "最终交付哪些成品？", "allow_other": True,
         "options": [{"id": "a", "label": "一张海报"},
                     {"id": "b", "label": "一张海报和一段 4 秒静音循环"}]},
    ]}
    spec = bot_asks.validate_spec(card)
    rows = {"look": {"selected": ["a"]}, "out": {"selected": ["b"]}}
    bot_asks.validate_answer(spec, [], "", rows)
    answer = question_result(spec, {"status": "answered", "answers": rows}, "")
    assert not answer["selected"] and answer["answers"] == rows
    return card, answer


async def test_delivery_card_missing_clip(monkeypatch, store):
    card, answer = _delivery_card()

    def tool(name, args, _):
        if name == "ask_user":
            return json.dumps(answer)
        if name == "get_canvas":
            return json.dumps({"shapes": [{"id": "shape:still", "type": "image"}]})
        if name == "wait_generation":
            return json.dumps({"results": [{"id": "still", "status": "done", "shapes": ["shape:still"]}]})
        assert name == "generate_image"
        return json.dumps({"ids": ["still"]})

    async def approved(*args, **kwargs):
        return "start"

    claim = "静帧与短片均已交付。"
    plan = [calls(("ask_user", card)), calls(("generate_image", {"prompt": "cover"})),
            calls(("wait_generation", {"ids": ["still"]}))]
    rig = Rig(monkeypatch, lambda _, n: plan[n] if n < len(plan) else reply(claim),
              store=store, mcp=tool, prices={"generate_image": 0})
    monkeypatch.setattr(rig.p, "_confirm_plan", approved)
    result, events = await rig.send("制作新品海报，交付内容按我的选择。")
    assert stop_of(result)["sub"] == "self_check_failed"
    assert result.run["self_check"]["by_kind"]["video"]["missing"] == 1
    assert not any(e.t == "delta" and e.text == claim for e in events)
    assert [n for n, _ in rig.mcp if n.startswith("generate_")] == ["generate_image"]
    assert rig.n == len(plan) + 1


def test_delivery_card_scope():
    from ComfyArt.bot import self_check as sc

    card, answer = _delivery_card()
    use = {"type": "tool_use", "id": "t", "name": "mcp__design__ask_user", "input": card}
    result = {"type": "tool_result", "id": "t", "name": use["name"], "status": "success", "text": json.dumps(answer)}
    generate = {"type": "tool_use", "name": "generate_image", "id": "g"}
    text = "制作一张海报，不要水印，交付按选择。"

    def chosen(*events, brief=text):
        return sc._chosen_pair(brief, sc.parse_goal(brief), list(events))

    unrelated = dict(use, id="other", input={"questions": [card["questions"][0]]})
    image, clip = chosen(use, result, unrelated, generate)
    assert image.count == 1 and clip.requested_seconds == 4 and clip.requires_silence
    assert not chosen(use, result, generate, dict(use, id="new"))
    assert not chosen(use, result, brief=text)
    assert not chosen(generate, use, result)
    assert not chosen(use, dict(result, id="old"), generate)
    assert not chosen(use, dict(result, text='{"status":"answered","skipped":true}'), generate)
    assert not chosen(use, dict(result, status="cancelled"), generate)
    assert not chosen(use, result, generate, brief="只做一张海报。")
    assert not chosen(use, result, generate, brief="制作两张海报。")
    assert not chosen(use, result, generate, brief="制作一张海报，不要视频。")
    assert not chosen(use, result, generate, brief="只写分镜脚本。")

    row = answer["answers"]["out"]
    for change in ({"selected": ["a"]}, {"selected": ["no"]}, {"selected": ["a", "b"]}, {"other_text": "先等等"}):
        revised = dict(answer, answers={"out": dict(row, **change)})
        assert not chosen(use, dict(result, text=json.dumps(revised)), generate)
    card["questions"][1]["prompt"] = "参考素材？"
    assert not chosen(use, result, generate)
    q = {"prompt": "Final deliverables?", "options": [{"id": "x", "label": "a poster and a 7s silent loop"},
                                                     {"id": "y", "label": "a poster"}]}
    english = dict(use, input=q), dict(result, text='{"status":"answered","selected":["x"]}'), generate
    assert chosen(*english, brief="Create a poster with no watermark.")[1].requested_seconds == 7
    assert not chosen(*english, brief="Create a poster only.")
    q["options"][0]["label"] = "a poster and a 7-second loop without audio"
    legacy = dict(result, text=json.dumps({"status": "answered", "answers": {"_": {"selected": ["x"]}}}))
    legacy_clip = chosen(english[0], legacy, generate, brief="Create a poster.")[1]
    assert legacy_clip.requested_seconds == 7 and legacy_clip.requires_silence
    q["options"][0]["label"] += " storyboard"
    assert not chosen(*english, brief="Create a poster.")


@pytest.mark.parametrize("brief, error, repair", [
    ("交付 1 秒无缝循环静音 MP4 + 首帧静封。", "cover_mismatch", "still"),
    ("Deliver a first-frame still and a 1-second loop.", "cover_mismatch", "clip"),
    ("交付一张海报和一段短片。", None, "still"),
])
async def test_first_frame_binding(monkeypatch, store, tmp_path, brief, error, repair):
    await _check_clip(monkeypatch, store, tmp_path, brief, "en" if brief.isascii() else "zh", error, moving=True, later_cover=repair)


@pytest.mark.parametrize("brief", ["交付一段动画和一张尾帧静图。", "Deliver a last-frame still and a video."])
async def test_last_frame_binding(monkeypatch, store, tmp_path, brief):
    await _check_clip(monkeypatch, store, tmp_path, brief, "en" if brief.isascii() else "zh",
                      "cover_mismatch", moving=True, later_cover="last")


def test_first_frame_binding_scope():
    from ComfyArt.bot import self_check as sc
    from ComfyArt.bot.agent_loop import _cover_matches, _cover_sample

    card, answer = _delivery_card()
    card["questions"][1]["options"][1]["label"] = "首帧静封和一段短片"
    blocks = [
        {"type": "tool_use", "name": "ask_user", "id": "t", "input": card},
        {"type": "tool_result", "name": "ask_user", "id": "t", "status": "success", "text": json.dumps(answer)},
        {"type": "tool_use", "name": "generate_image", "id": "g"},
    ]
    goal = "制作一张海报，交付按选择。"
    assert sc.check(goal, blocks).by_kind["image"]["first_frame_cover"]
    assert not sc.check("交付海报和短片。", blocks).by_kind["image"].get("first_frame_cover")
    plan = {"steps": [{"tool": "generate_video", "arguments": {"count": 2}}]}
    blocks.extend([
        {"type": "tool_use", "name": "quote_plan", "id": "q", "input": plan},
        {"type": "tool_result", "name": "quote_plan", "id": "q", "text": '{"start":true}'},
    ])
    assert sc.check(goal, blocks).by_kind["video"]["expected"] == 2
    assert not sc.check("交付一段动画和末帧静图。", blocks).by_kind["image"].get("last_frame_cover")
    assert not sc.check(goal, blocks).by_kind["image"].get("first_frame_cover")

    grid = _cover_sample(Image.new("RGB", (64, 64), "black"))
    assert _cover_matches(grid, _cover_sample(Image.new("RGB", (64, 64), (3, 3, 3)))) is True
    assert _cover_matches(grid, _cover_sample(Image.new("RGB", (64, 64), (12, 12, 12)))) is None
    assert _cover_matches(grid, _cover_sample(Image.new("RGBA", (64, 64)))) is None


def test_opening_still_geometry_and_detail():
    from fractions import Fraction
    from ComfyArt.bot.agent_loop import _cover_matches, _cover_sample

    # A non-square pixel stream displayed at 4:3, plus an EXIF-rotated still.
    gray = Image.new("RGB", (96, 96), "gray")
    sample = _cover_sample(gray, Fraction(4, 3))
    portrait = gray.resize((72, 96))
    assert _cover_matches(_cover_sample(portrait), sample) is False
    portrait.getexif()[274] = 6
    assert _cover_matches(_cover_sample(portrait), sample) is True
    assert _cover_matches(_cover_sample(gray.resize((319, 240))), sample) is True

    # A second frame can be close enough to resemble compression.
    near = _cover_sample(Image.new("RGB", (96, 96), (130, 130, 130)))
    first = _cover_sample(gray)
    assert _cover_matches(near, first, near) is None
    assert _cover_matches(first, first, near) is True
    assert _cover_matches(first, first, first) is True
    assert _cover_matches(near, None, near) is None

    # Within one coarse cell, move a small mark without changing the mean.
    a, b = gray.copy(), gray.copy()
    a.paste("white", (24, 24, 27, 30))
    b.paste("white", (27, 24, 30, 30))
    assert _cover_matches(_cover_sample(a), _cover_sample(b)) is not True

def test_motion_format_before_media_noun():
    from ComfyArt.bot import self_check as sc

    for request in ("交付一段 4 秒静音循环 MP4 短片和首帧静封。",
                    "交付首帧静封和一条4秒无声无缝循环webm视频。"):
        image, video = sc._paired_goals(request)
        assert image.first_frame_cover and image.count == video.count == 1
        assert video.requires_motion and video.requires_silence and video.requested_seconds == 4
    assert sc._solo_animation("制作4秒静音循环 MP4 短片。").requires_motion
    for request in ("交付首帧静封和循环 MP4 短片分镜。", "不要生成循环 MP4 视频和海报。",
                    "交付静帧和循环 MP4 视频参考。", "交付循环 MP4 视频方案和图片。"):
        assert sc._paired_goals(request) is None

@pytest.mark.parametrize("failure,good", [("declined", "image"), ("error", "video"), ("running", "image"), ("dismiss", "video")])
async def test_mixed_wait_keeps_completed_sibling(monkeypatch, store, failure, good):
    from ComfyArt.bot.local_llm import turn_result_from_blocks

    other = "video" if good == "image" else "image"
    ready = {"id": good, "status": "done", "delivered": 1, "shapes": ["shape:ready"]}
    failed = {"id": other, "status": "error" if failure == "dismiss" else failure, "error": "failed", "model": "test"}
    if failure == "declined":
        failed.update(cancelled=True, error="Cancelled: cost not confirmed")

    waits = []

    def tool(name, args, _):
        if name == "get_canvas":
            shapes = [{"id": "shape:ready", "type": good}]
            if failure == "running":
                shapes.append({"id": "shape:late", "type": other})
            return json.dumps({"shapes": shapes})
        if name == "wait_generation":
            waits.append(args["ids"])
            if failure == "running":
                if len(waits) == 1:
                    return json.dumps({"status": "running", "results": [ready, {"id": other, "status": "running"}]})
                return json.dumps({"status": "done", "results": [ready, dict(ready, id=other, shapes=["shape:late"])]})
            return json.dumps({"status": "done", "results": [ready, failed] if good == "image" else [failed, ready]})
        if name == "ask_user":
            return json.dumps({"cancelled": True} if failure == "dismiss" else {"status": "answered", "selected": ["no"]})
        return json.dumps({"ids": [name.removeprefix("generate_")]})

    async def approve(*args, **kwargs):
        return "start"

    jobs = ["generate_image", "generate_video"]
    claim = "Both files are ready."
    script = [calls((name, {"prompt": name})) for name in jobs]
    script += [calls(("wait_generation", {"ids": ["image", "video"]})), reply(claim)]
    rig = Rig(monkeypatch, script, store=store, mcp=tool, prices=dict.fromkeys(jobs, 0))
    monkeypatch.setattr(rig.p, "_confirm_plan", approve)
    result, events = await rig.send("Deliver one image and one video.")
    by_kind = result.run["self_check"].get("by_kind", {})
    assert [name for name, _ in rig.mcp if name.startswith("generate_")] == jobs
    assert waits == [["image", "video"]] * (2 if failure == "running" else 1)
    if failure == "running":
        assert stop_of(result)["reason"] == "done"
        assert [by_kind[k]["placed"] for k in ("image", "video")] == [1, 1]
        return
    if failure == "dismiss":
        assert result.run["self_check"]["reason"] == "user_cancelled"
        assert stop_of(result)["reason"] == "user_stop"
    else:
        assert stop_of(result)["sub"] == "self_check_failed"
        assert by_kind[good]["placed"] == by_kind[good]["generated"] == 1
        assert by_kind[other]["missing"] == 1 and not by_kind[other]["generated"]
    blocks = store.get_run(result.run["run_id"])["state"]["blocks"]
    receipt = turn_result_from_blocks(blocks)
    assert [(s["id"], s["type"]) for s in receipt["shapes"]] == [("shape:ready", good)]
    assert sum(row["attempt"] == "wait_generation" for row in receipt["failures"]) == 1
    assert not any(event.t == "delta" and claim in event.text for event in events)


def test_mixed_wait_rejects_conflicting_or_untrusted_rows():
    from ComfyArt.bot.local_llm import turn_result_from_blocks

    ready = {"id": "a", "status": "done", "shapes": ["shape:ok"]}
    failure = {"id": "b", "status": "error", "error": "render failed"}
    batch = {"status": "done", "results": [ready, failure]}
    for data in (dict(batch, cancelled=True), dict(batch, error="transport"),
                 dict(batch, status="error"), dict(batch, results=[ready, dict(failure, id="a")]),
                 dict(batch, results=[ready]), dict(batch, results=[ready, failure, None])):
        block = {"type": "tool_result", "name": "wait_generation", "status": "error", "text": json.dumps(data)}
        assert not turn_result_from_blocks([block])["shapes"]


@pytest.mark.parametrize("state", ["running", "unknown id"])
def test_mixed_wait_unsettled_sibling_is_not_a_delivery(state):
    from ComfyArt.bot.local_llm import turn_result_from_blocks
    from ComfyArt.bot.self_check import check

    rows = [{"id": "a", "status": "done", "shapes": ["shape:ok"]},
            {"id": "b", "status": "declined", "cancelled": True},
            {"id": "c", "status": state, "shapes": ["shape:placeholder"]}]
    batch = {"status": "running" if state == "running" else "done", "results": rows}
    blocks = [{"type": "tool_result", "name": name, "status": "success", "text": json.dumps({"ids": ids})}
              for name, ids in [("generate_image", ["a"]), ("generate_video", ["b", "c"])]]
    blocks.append({"type": "tool_result", "name": "wait_generation", "status": "cancelled", "text": json.dumps(batch)})
    assert [s["id"] for s in turn_result_from_blocks(blocks)["shapes"]] == ["shape:ok"]
    pair = check("Deliver one image and one video.", blocks, {"shape:ok"}, canvas_types={"shape:ok": "image"}).by_kind
    assert pair["image"]["placed"] == 1
    assert not pair["video"]["generated"] and not pair["video"]["placed"]
    assert pair["video"].get("pending_ids", []) == (["c"] if state == "running" else [])

@pytest.mark.parametrize("rotation,flip,transpose", [
    (90, False, Image.Transpose.ROTATE_90),
    (-90, False, Image.Transpose.ROTATE_270),
    (180, False, Image.Transpose.ROTATE_180),
    (0, True, Image.Transpose.FLIP_LEFT_RIGHT),
    (180, True, Image.Transpose.FLIP_TOP_BOTTOM),
    (90, True, Image.Transpose.TRANSVERSE),
    (-90, True, Image.Transpose.TRANSPOSE),
])
def test_display_cover_rotation_and_frame_order(tmp_path, rotation, flip, transpose):
    import av
    from PIL import ImageOps

    from ComfyArt.bot.agent_loop import _cover_matches, _paired_decodable

    path = tmp_path / "rotated.mp4"
    opening = Image.new("RGB", (96, 64), "black")
    opening.paste("white", (0, 0, 40, 24))
    opening.paste("gray", (64, 40, 96, 64))
    with av.open(str(path), "w") as movie:
        stream = movie.add_stream("libx264", rate=8)
        stream.codec_context.width, stream.codec_context.height = opening.size
        stream.codec_context.pix_fmt = "yuv420p"
        stream.set_display_rotation(rotation, hflip=flip)
        for image in (opening, ImageOps.invert(opening)):
            movie.mux(stream.encode(av.VideoFrame.from_image(image)))
        movie.mux(stream.encode())

    # PyAV decodes the stored pixels. FFmpeg's positive display angle is
    # counterclockwise, so construct the expected PNGs with PIL.
    with av.open(str(path)) as movie:
        first, second = (frame.to_image() for frame in movie.decode(video=0))
    displayed_first = first.transpose(transpose)
    displayed_second = second.transpose(transpose)

    def samples(file, kind, **kwargs):
        result = []
        with file.open("rb") as handle:
            assert _paired_decodable(handle.fileno(), file.name, kind, file.stat().st_size,
                                     sample=result.append, **kwargs)
        return result

    first_sample, second_sample = samples(path, "video", requested_aspect=displayed_first.size)
    assert samples(path, "video", last_frame=True) == [second_sample, first_sample]
    for image, expected in (
        (first, (False, False)),
        (displayed_first, (True, False)),
        (displayed_second, (False, True)),
    ):
        still = tmp_path / "cover.png"
        image.save(still)
        cover, = samples(still, "image")
        assert (_cover_matches(cover, first_sample, second_sample),
                _cover_matches(cover, second_sample)) == expected


def test_display_cover_geometry():
    import struct
    from fractions import Fraction
    from types import SimpleNamespace

    from ComfyArt.bot.agent_loop import _display_size, _video_orientation

    def transform(a, b, c, d, u=0):
        data = struct.pack("=9i", a, b, u, c, d, 0, 0, 0, 1 << 30)
        return _video_orientation(SimpleNamespace(side_data={"DISPLAYMATRIX": data}))

    unit = 1 << 16
    assert transform(unit, 0, 0, unit) is None
    size = _display_size((720, 576), Fraction(16, 15), transform(0, -unit, unit, 0))
    assert Fraction(*size) == Fraction(3, 4)
    with pytest.raises(ValueError):
        transform(unit, 0, 0, unit, u=1)
    with pytest.raises(ValueError):
        transform(unit, 1, 0, unit)

def _write_vp9_webm(path, static):
    import av

    try:
        av.Codec("libvpx-vp9", "w")
        av.Codec("libvpx-vp9", "r")
    except (LookupError, ValueError):
        pytest.skip("libvpx-vp9 codec unavailable")

    with av.open(str(path), "w", format="webm") as movie:
        video = movie.add_stream("libvpx-vp9", rate=8)
        video.codec_context.width = video.codec_context.height = 32
        video.codec_context.pix_fmt = "yuva420p"
        video.codec_context.options = {"lossless": "1", "auto-alt-ref": "0"}
        samples = [(32, 0), (200, 0)] if static else [(32, 64), (32, 192)]
        for luma, opacity in samples:
            frame = av.VideoFrame(32, 32, "yuva420p")
            for plane, value in zip(frame.planes, (luma, 128, 128, opacity)):
                plane.update(bytes([value]) * plane.buffer_size)
            movie.mux(video.encode(frame))
        movie.mux(video.encode())


@pytest.mark.parametrize("static", [False, True], ids=["opacity-only", "hidden-color"])
def test_paired_vp9_webm_alpha(tmp_path, static, monkeypatch):
    from ComfyArt.api import bot_media
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "alpha.webm"
    _write_vp9_webm(path, static)
    with path.open("rb") as file:
        args = file.fileno(), path.name, "animation", path.stat().st_size
        if static:
            with pytest.raises(self_check.StaticAnimation):
                agent_loop._paired_decodable(*args)
        else:
            assert agent_loop._paired_decodable(*args)
        # An opaque rendering of the hidden plane must never certify the cover.
        grids = []
        assert agent_loop._paired_decodable(*args[:2], "video", args[-1], sample=grids.append)
        assert grids == [None, None]

        def unavailable(*_):
            raise ValueError("missing libvpx")

        monkeypatch.setattr(bot_media, "webm_alpha_decoder", unavailable)
        assert not agent_loop._paired_decodable(*args)
        grids.clear()
        assert agent_loop._paired_decodable(*args[:2], "video", args[-1], sample=grids.append)
        assert grids == [None, None]


async def test_vp9_webm_resume(monkeypatch, store, tmp_path):
    def write(path, _):
        _write_vp9_webm(path, static=path.name == "clip.webm")

    monkeypatch.setitem(globals(), "_write_webm", write)
    await _check_clip(monkeypatch, store, tmp_path, "交付一张封面和一段动画。", "zh",
                      "static_animation", webm=True)


def test_vp9_webm_cover_scope():
    from ComfyArt.bot.self_check import _paired_goals

    for text in ("交付一段动画和一张封面图。", "Deliver a cover image and an animation."):
        still, clip = _paired_goals(text)
        assert not still.first_frame_cover and clip.requires_motion
    for text in ("不要生成封面和动画。", "交付封面和动画的分镜。", "Make a cover and a music video."):
        assert _paired_goals(text) is None

def _sound_card(choice="m", prompt="成片声音？", sound="保留原声"):
    from ComfyArt.api import bot_asks
    from ComfyArt.api.mcp_tools.bot_tools import question_result

    card = {"questions": [
        {"id": "files", "prompt": "最终交付哪些成品？", "allow_other": True,
         "options": [{"id": "m", "label": "一张海报和一段 4 秒循环"}, {"id": "s", "label": "一张海报"}]},
        {"id": "mix", "prompt": prompt, "allow_other": True,
         "options": [{"id": "m", "label": "静音"}, {"id": "s", "label": sound}]},
    ]}
    spec = bot_asks.validate_spec(card)
    rows = {"files": {"selected": ["m"]}, "mix": {"selected": [choice]}}
    bot_asks.validate_answer(spec, [], "", rows)
    return card, question_result(spec, {"status": "answered", "answers": rows}, "")


@pytest.mark.parametrize("choice,audio,failure", [
    ("m", "late_noise", "unexpected_audio"),
    ("m", "zeros", None),
    ("s", "late_noise", None),
])
async def test_delivery_card_sound(monkeypatch, store, tmp_path, choice, audio, failure):
    await _check_clip(
        monkeypatch, store, tmp_path, "制作一张海报，交付内容按我的选择。", "zh", failure,
        moving=True, audio=audio, original_frames=32, repair_frames=32, ask=_sound_card(choice),
    )


def test_delivery_card_sound_scope():
    from ComfyArt.bot import self_check as sc

    def chosen(card, answer, *extra):
        text = "制作一张海报，交付内容按我的选择。"
        image, clip = sc._chosen_pair(text, sc.parse_goal(text), [
            {"type": "tool_use", "id": "t", "name": "ask_user", "input": card},
            {"type": "tool_result", "id": "t", "name": "ask_user", "status": "success", "text": json.dumps(answer)},
            *extra, {"type": "tool_use", "name": "generate_video", "id": "g"},
        ])
        assert not image.requires_silence and clip.requires_motion and clip.requested_seconds == 4
        return clip.requires_silence

    card, answer = _sound_card()
    assert chosen(card, answer)
    assert not chosen(*_sound_card(prompt="参考素材声音？"))
    for change in ({"selected": ["m", "s"]}, {"selected": ["x"]}, {"other_text": "保留声音"}):
        row = dict(answer["answers"]["mix"], **change)
        assert not chosen(card, dict(answer, answers=dict(answer["answers"], mix=row)))
    assert not chosen(card, answer, {"type": "tool_use", "name": "ask_user", "id": "new",
                                     "input": {"questions": [card["questions"][1]]}})
    card["questions"][1].update(prompt="Video audio?", options=[{"id": "m", "label": "No sound"}])
    assert chosen(card, answer)
    card["questions"][1]["options"][0]["label"] = "No sound effects"
    assert not chosen(card, answer)


def _format_choice(mix="a", *, prompt="动画需要声音吗？", mute="静音版本"):
    from ComfyArt.api import bot_asks
    from ComfyArt.api.mcp_tools.bot_tools import question_result

    card = {"questions": [
        {"id": "format", "prompt": "画幅？", "allow_other": True,
         "options": [{"id": "a", "label": "方形"}, {"id": "b", "label": "竖版"}]},
        {"id": "mix", "prompt": prompt, "allow_other": True,
         "options": [{"id": "a", "label": mute}, {"id": "b", "label": "有声版"}]},
    ]}
    spec = bot_asks.validate_spec(card)
    rows = {q["id"]: {"selected": ["a"]} for q in card["questions"]}
    rows["mix"]["selected"] = [mix]
    bot_asks.validate_answer(spec, [], "", rows)
    return card, question_result(spec, {"status": "answered", "answers": rows}, "")


@pytest.mark.parametrize("solo", [True, False])
async def test_explicit_clip_audio(monkeypatch, store, tmp_path, solo):
    text = "交付一段 1 秒动画。" if solo else "交付一张海报和一段 1 秒动画。"
    await _check_clip(monkeypatch, store, tmp_path, text, "zh", "unexpected_audio",
                      moving=True, solo=solo, audio="late_noise", ask=_format_choice())


def test_explicit_clip_audio_scope():
    from ComfyArt.bot import self_check as sc

    card, answer = _format_choice()
    ask = {"type": "tool_use", "id": "t", "name": "ask_user", "input": card}
    result = {"type": "tool_result", "id": "t", "name": "ask_user", "status": "success", "text": json.dumps(answer)}
    generate = {"type": "tool_use", "id": "g", "name": "generate_video"}

    def muted(*blocks):
        pair = sc._paired_goals("交付一张海报和一段 1 秒动画。")
        image, clip = sc._apply_clip_audio(pair, list(blocks))
        assert not image.first_frame_cover and not image.requires_silence
        assert clip.requires_motion and clip.requested_seconds == 1 and clip.count == 1
        return clip.requires_silence

    assert muted(ask, result, generate)
    assert not muted(ask, result, dict(generate, name="generate_image"))
    assert not muted(generate, ask, result)
    assert not muted(ask, dict(result, id="wrong"), generate)
    assert not muted(ask, dict(result, status="cancelled"), generate)
    assert not muted(ask, dict(result, text=json.dumps(dict(answer, skipped=True))), generate)
    assert not muted(ask, result, ask, dict(result, status="cancelled"), generate)
    assert not muted(ask, result, generate, dict(ask, id="later"))
    assert muted(ask, result, dict(ask, id="format", input={"questions": card["questions"][:1]}), generate)
    assert not sc.check("制作一张海报。", [ask, result, generate]).by_kind
    card["questions"][1]["prompt"] = "参考片需要声音吗？"
    assert not muted(ask, result, generate)
    card["questions"][1]["prompt"] = "Does the video need sound?"
    card["questions"][1]["options"][0]["label"] = "Silent version"
    assert muted(ask, result, generate)
    card["questions"][1]["options"][0]["label"] = "No sound effects"
    assert not muted(ask, result, generate)


@pytest.mark.parametrize("solo", [True, False])
async def test_cloud_animation_clip(monkeypatch, store, tmp_path, solo):
    text = "交付一段 3 秒动画。" if solo else "交付一张海报和一段 3 秒动画。"
    await _check_clip(monkeypatch, store, tmp_path, text, "zh", "unexpected_audio",
                      moving=True, solo=solo, audio="late_noise", ask=_format_choice(),
                      original_frames=24, repair_frames=24, video_tool="animate_image")


def test_cloud_animation_receipt():
    from ComfyArt.bot import self_check as sc

    text = "交付一张海报和一段 3 秒动画。"
    url = "/api/view?filename=clip.mp4&type=output"
    plan = {"steps": [{"tool": "generate_image"}, {"tool": "animate_image"}]}
    blocks = [
        {"type": "tool_use", "name": "quote_plan", "id": "q", "input": plan},
        {"type": "tool_result", "name": "quote_plan", "id": "q", "status": "success", "text": '{"start":true}'},
        {"type": "tool_result", "name": "animate_image", "id": "a", "status": "success", "text": '{"ids":["job"]}'},
    ]
    row = {"id": "job", "status": "done", "placed": True, "generation_succeeded": True,
           "shapes": ["shape:a"], "delivered": 1, "urls": [url]}

    def check(kind="video", source=url, available=True, **changes):
        wait = {"type": "tool_result", "name": "wait_generation", "status": "success",
                "text": json.dumps({"results": [{**row, **changes}]})}
        return sc.check(text, blocks + [wait], {"shape:a"}, canvas_types={"shape:a": kind},
                        canvas_sources={"shape:a": source},
                        media_available=lambda src, goal: available and goal.kind == "video").by_kind

    pair = check()
    assert pair["image"]["expected"] == 1 and not pair["image"]["placed_ids"]
    assert pair["video"]["placed_ids"] == ["shape:a"]
    webp = "/api/view?filename=clip.webp&type=output"
    assert check("image", webp, urls=[webp])["video"]["generated"] == 0
    for other in (check("image", webp, urls=[webp]), check(id="else"), check(status="running"),
                  check(urls=[]), check(available=False), check(placed=False), check(delivered=0),
                  check(placed=None), check(generation_succeeded=0), check(source=url + "&other=1")):
        assert not any(item["placed_ids"] for item in other.values())
    for other in (url.replace("output", "input"), url.replace("output", "temp"), "https://example.invalid/m.mp4"):
        assert not check(source=other, urls=[other])["video"]["placed_ids"]
    assert sc.confirmed_plan_count(blocks, "image") == 2  # ordinary image tasks retain their contract


def test_cloud_animation_timing():
    from ComfyArt.bot import self_check as sc

    card, answer = _format_choice()
    ask = {"type": "tool_use", "name": "ask_user", "id": "ask", "input": card}
    reply = {"type": "tool_result", "name": "ask_user", "id": "ask",
             "text": json.dumps(answer), "status": "success"}
    animate = {"type": "tool_use", "name": "animate_image", "id": "a"}
    wait = {"type": "tool_use", "name": "wait_generation", "id": "w"}
    assert not sc._output_selection([animate, ask, reply, wait], explicit_video=True)[1]
    assert sc._output_selection([ask, reply, animate, wait], explicit_video=True)[1]
    assert not sc.check("制作一张海报。", [ask, reply, animate]).by_kind
    files, selection = _sound_card()
    assert sc._output_selection([dict(ask, input=files), dict(reply, text=json.dumps(selection)), animate]) == (None, None)


@pytest.mark.parametrize("audio", [None, "zeros", "second_track"])
async def test_required_sound_after_selection(monkeypatch, store, tmp_path, audio):
    await _check_clip(monkeypatch, store, tmp_path, "交付一段 4 秒动画。", "zh", "missing_audio",
                      moving=True, solo=True, audio=audio, original_frames=32, repair_frames=32,
                      repair_audio="default_second" if audio == "second_track" else "late_noise",
                      ask=_format_choice("b"))


async def test_required_sound_on_delivery_card(monkeypatch, store, tmp_path):
    await _check_clip(monkeypatch, store, tmp_path, "制作一张海报，交付内容按我的选择。", "zh",
                      "missing_audio", moving=True, original_frames=32, repair_frames=32, repair_audio="late_noise", ask=_sound_card("s", sound="带音效"))


def test_required_sound_scope():
    from ComfyArt.bot import self_check as sc

    assert sc._audio_choice("5 秒，带环境音效") == "sound"
    assert sc._audio_choice("5 seconds, with sound") == "sound"
    assert sc._audio_choice("5 秒，静音") == "silent"
    for label in ("5 秒，无音效", "带字幕不要音效", "保留原声", "不带音效", "with sound if possible"):
        assert sc._audio_choice(label) is None

    card, answer = _format_choice("b")
    ask = {"type": "tool_use", "name": "ask_user", "id": "mix", "input": card}
    reply = {"type": "tool_result", "name": "ask_user", "id": "mix", "status": "success", "text": json.dumps(answer)}
    generate = {"type": "tool_use", "name": "generate_video"}
    clip = sc.Goal("video", 1)

    def requires(*blocks):
        return sc._apply_clip_audio((clip,), list(blocks))[0].requires_sound

    assert requires(ask, reply, generate)
    assert not requires(ask, dict(reply, id="other"), generate)
    assert not requires(ask, reply, generate, ask, dict(reply, status="cancelled"))
    assert not requires(ask, reply, dict(generate, name="generate_image"))
    assert not requires(generate, ask, reply)
    clip.requires_silence = True
    assert not requires(ask, reply, generate)
    clip.requires_silence = False
    card["questions"][1]["prompt"] = "参考片需要声音吗？"
    assert not requires(ask, reply, generate)


async def test_required_sound_unverified(monkeypatch, store, tmp_path):
    await _check_clip(monkeypatch, store, tmp_path, "交付一段 4 秒动画。", "zh", "audio_unverified",
                      moving=True, solo=True, audio="over_limit", original_frames=32, repair_frames=32,
                      repair_audio="late_noise", ask=_format_choice("b"), video_tool="animate_image")


def test_generic_duration_card_preserves_output_sound():
    from ComfyArt.bot import self_check as sc

    card, answer = _format_choice()
    ask = {"type": "tool_use", "name": "ask_user", "id": "output", "input": card}
    result = {"type": "tool_result", "name": "ask_user", "id": "output",
              "status": "success", "text": json.dumps(answer)}
    other = dict(ask, id="other", input={"questions": [{"id": "x", "prompt": "时长与声音？"}]})
    video = {"type": "tool_use", "name": "generate_video"}
    for topic in ("", "参考片的使用场景？"):
        if topic:
            other["input"]["questions"].append({"id": "use", "prompt": topic})
        for extra in ([], [dict(result, id="other", status="cancelled")]):
            inputs = [ask, result, other, *extra, video]
            assert sc._apply_clip_audio((sc.Goal("video", 1),), inputs)[0].requires_silence


async def _native_image_run(monkeypatch, store, path, brief, target):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(path.parent))
    url = f"/api/view?filename={path.name}&type=output"
    shape = {"id": "shape:image", "type": "image", "url": url, "w": target[0], "h": target[1]}

    def tool(name, args, _):
        if name == "get_canvas":
            return json.dumps({"media_visibility_checked": True, "shapes": [shape]})
        if name == "wait_generation":
            return json.dumps({"results": [{"id": "image", "status": "done", "delivered": 1,
                                           "placed": True, "generation_succeeded": True,
                                           "urls": [url], "shapes": [shape["id"]]}]})
        assert name == "generate_image"
        return json.dumps({"ids": ["image"]})

    async def approved(*args, **kwargs):
        return "start"

    claim = "插画已经交付，猫咪在画面中央。"
    script = [calls(("generate_image", {"prompt": brief})), calls(("wait_generation", {"ids": ["image"]})),
              reply(claim)]
    rig = Rig(monkeypatch, script, store=store, mcp=tool, prices={"generate_image": 0})
    monkeypatch.setattr(rig.p, "_confirm_plan", approved)
    result, events = await rig.send(brief)
    if result.run["status"] == "paused":
        assert all(e.t != "delta" or claim not in e.text for e in events)
    return rig, result, events


@pytest.mark.parametrize("brief", [
    "生成一张原生尺寸为 1200×1600 像素的插画。画面内容：「窗边的猫，暖黄单色」",
    "交付一张封面，原生分辨率为 1200×1600 像素。",
    "Deliver one banner at native resolution 1200x1600 pixels.",
])
async def test_native_raster_resume(monkeypatch, store, tmp_path, brief):
    path = tmp_path / "still.png"
    Image.new("RGB", (600, 800), "teal").save(path)
    rig, result, events = await _native_image_run(
        monkeypatch, store, path, brief, (1200, 1600))
    assert result.run["status"] == "paused"
    assert stop_of(result)["sub"] == "self_check_failed"
    row = result.run["self_check"]["by_kind"]["image"]
    assert (row["generated"], row["expected"], row["placed"], row["missing"]) == (1, 1, 0, 1)
    assert row["actual_pixels"] == [600, 800] and row["requested_pixels"] == [1200, 1600]
    card = next(e.input for e in events if e.t == "run_stop")
    for lang in ("zh", "en"):
        body = card["copy"][lang]["body"]
        assert "600×800" in body and "1200×1600" in body

    run_id = result.run["run_id"]
    result, _ = await rig.send("继续", resume=run_id)
    assert result.run["status"] == "paused"
    replacement = tmp_path / "new.png"
    Image.new("RGB", (1200, 1600), "teal").save(replacement)
    replacement.replace(path)
    result, _ = await rig.send("继续", resume=run_id)
    assert result.run["run_id"] == run_id and result.run["status"] == "done"
    assert result.run["self_check"]["by_kind"]["image"]["placed_ids"] == ["shape:image"]
    assert len(rig.requests) == 3
    assert [name for name, _ in rig.mcp if name != "get_canvas"] == ["generate_image", "wait_generation"]


async def test_single_image_aspect_resume(monkeypatch, store, tmp_path):
    path = tmp_path / "banner.png"
    # A stretched canvas shape must not vouch for the original file.
    Image.new("RGB", (120, 160), "teal").save(path)
    rig, result, events = await _native_image_run(
        monkeypatch, store, path, "请生成一张横幅，成品比例必须为 21:9。", (1400, 600))
    assert result.run["status"] == "paused"
    row = result.run["self_check"]["by_kind"]["image"]
    assert row["wrong_aspect"] and not row["placed_ids"]
    card = next(e.input for e in events if e.t == "run_stop")
    assert all("21:9" in card["copy"][lang]["body"] for lang in ("zh", "en"))

    Image.new("RGB", (420, 180), "teal").save(path)
    run_id = result.run["run_id"]
    result, _ = await rig.send("继续", resume=run_id)
    assert result.run["run_id"] == run_id and result.run["status"] == "done"
    assert result.run["self_check"]["by_kind"]["image"]["placed_ids"] == ["shape:image"]
    assert len(rig.requests) == 3
    assert [name for name, _ in rig.mcp if name != "get_canvas"] == ["generate_image", "wait_generation"]


def test_single_image_aspect_scope():
    from ComfyArt.bot import self_check as sc

    goal = sc._solo_raster("Deliver one banner with an aspect ratio of 21:9.")
    assert goal.requested_aspect == (21, 9) and goal.requested_pixels is None
    assert sc._solo_raster("交付一张海报，宽高比为 3∶4。").requested_aspect == (3, 4)
    blocks = [{"type": "tool_use", "name": "quote_plan", "id": "p",
               "input": {"steps": [{"tool": "generate_image", "arguments": {"count": 2}}]}},
              {"type": "tool_result", "name": "quote_plan", "id": "p", "text": '{"start":true}'}]
    plan = sc.check("Deliver one banner with an aspect ratio of 21:9.", blocks)
    assert plan.goal.kind == "image" and plan.goal.count == 2 and not plan.goal.requested_aspect
    for brief in ("生成一张海报，参考图比例为 3:4。", "制作一张插画，画布比例为 3:4。",
                  "生成两张横幅，成品比例为 21:9。", "生成一张横幅，成品比例为 21:9 或 2:1。",
                  "Generate an image with an aspect ratio of 9:19.5.",
                  "Deliver a poster with an aspect ratio of 3:4 and a video."):
        assert sc._solo_raster(brief) is None


def test_banner_pixel_scope():
    from ComfyArt.bot import self_check as sc

    for text in ("交付一张原生尺寸为 1920×640 的横幅。", "制作一张 1920×640 像素的封面，要求原生尺寸。",
                 "交付一张横幅，原生分辨率为 1920×640 像素。画面内容：「参考 320×180 的图」",
                 "Create a cover with a native size of 1920x640 px."):
        goal = sc._solo_raster(text)
        assert goal.requested_pixels == (1920, 640) and not goal.requested_aspect
    for text in ("制作一张横幅，参考图原生尺寸为 1920×640。", "生成一张横幅，原生尺寸为 3x1。",
                 "制作一张封面，画板原生尺寸为 1920×640。", "交付一张横幅，原生尺寸为 1920×640 或 960×320。",
                 "Deliver one banner at native size 1920x640 and a video."):
        assert sc._solo_raster(text) is None


async def test_native_raster_exif(monkeypatch, store, tmp_path):
    path = tmp_path / "still.jpg"
    orientation = Image.Exif()
    orientation[274] = 6
    Image.new("RGB", (800, 600), "gold").save(path, exif=orientation)
    _, result, _ = await _native_image_run(
        monkeypatch, store, path, "Create one image at native resolution 600 x 800 px.", (600, 800))
    assert result.run["status"] == "done"
    assert result.run["self_check"]["by_kind"]["image"]["placed_ids"] == ["shape:image"]


def test_native_raster_scope():
    from ComfyArt.bot import self_check as sc

    assert sc._solo_raster("请生成一张原始像素尺寸为 1920×1080 的图片。").requested_pixels == (1920, 1080)
    for brief in ("参考原生尺寸为 1200×1600 的图片，制作一张海报。", "生成一张 3:4 的插画。",
                  "生成两张原生尺寸为 1200×1600 的图片。", "导出一张原生尺寸为 1200×1600 的图片。",
                  "生成一张原生尺寸为 1200×1600 的图片和一段动画。", "Create a draft at native resolution 600x800."):
        assert sc._solo_raster(brief) is None


@pytest.mark.parametrize("source", ["larger", "truncated", "svg"])
async def test_native_raster_wrong_original(monkeypatch, store, tmp_path, source):
    path = tmp_path / "still.png"
    if source == "svg":
        path = path.with_suffix(".svg")
        path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="600" height="800"/>')
    else:
        Image.new("RGB", (900, 1200) if source == "larger" else (600, 800), "gold").save(path)
        if source == "truncated":
            path.write_bytes(path.read_bytes()[:-12])
    _, result, _ = await _native_image_run(
        monkeypatch, store, path, 'Create one image at native resolution 600x800. Description: "Sandy hills"', (600, 800))
    assert result.run["status"] == "paused"
    row = result.run["self_check"]["by_kind"]["image"]
    assert row["media_unavailable"] and not row["placed_ids"]
    assert row.get("actual_pixels") == ([900, 1200] if source == "larger" else None)


async def test_native_raster_small_postposed(monkeypatch, store, tmp_path):
    from ComfyArt.bot import self_check as sc

    brief = "请生成一张 64×64 像素的图片，要求原生分辨率。"
    path = tmp_path / "still.png"
    Image.new("RGB", (32, 32), "blue").save(path)
    _, result, _ = await _native_image_run(monkeypatch, store, path, brief, (64, 64))
    assert result.run["status"] == "paused"
    assert result.run["self_check"]["by_kind"]["image"]["actual_pixels"] == [32, 32]
    assert sc._solo_raster("生成一张原始尺寸为 1200×1600 像素的插画。").requested_pixels == (1200, 1600)
    assert sc._solo_raster("生成一张原生尺寸为 3x4 的图片。") is None


@pytest.mark.parametrize("brief,first,solo,webm", [
    ("交付 6 秒无缝循环静音 MP4 + 首帧静封。", "mov", False, False),
    ("交付一段 6 秒静音动画 MP4。", "webm", True, False),
    ("交付一张海报和一段 6 秒循环 WebM。", "mp4", False, True),
])
async def test_clip_container_repair(monkeypatch, store, tmp_path, brief, first, solo, webm):
    await _check_clip(monkeypatch, store, tmp_path, brief, "zh", "container_unverified",
                      moving=True, original_frames=48, repair_frames=48, first_container=first, solo=solo, webm=webm)


def test_clip_container_scope():
    from ComfyArt.bot import agent_loop as loop, self_check as sc

    for spec in ("MP4 loop", "loop MP4", "loop in MP4"):
        still, clip = sc._paired_goals(f"Deliver a 6-second silent {spec} and a first-frame still.")
        assert still.first_frame_cover and clip.requires_silence and clip.requested_container == "mp4"
    assert sc._solo_animation("Create a WebM animation.").requested_container == "webm"
    assert sc._solo_animation("交付一段循环 MP4 的分镜。") is None
    _, clip = sc._paired_goals("参考 WebM 视频。交付一张海报和一段动画。")
    assert clip.requested_container is None

    header = bytes.fromhex("1a45dfa3")
    assert loop._webm_header(header + b"\x87\x42\x82\x84webm")
    assert not loop._webm_header(header + b"\x8b\x42\x82\x88matroska")
    assert not loop._webm_header(header + b"\x87\x42\x82\x84web")
    assert not loop._webm_header(header + b"\x87\xec\x85\x42\x82\x84we" + b"bm")


@pytest.mark.parametrize("brief,lang,solo,problem", [
    ("交付一张海报和一段 96×96 1 秒静音动画 MP4。", "zh", False, "video_pixels"),
    ("Deliver a 1-second silent MP4 loop (96x96 px).", "en", True, "video_pixels"),
    ("交付一段动画和一张 144×192 海报。", "zh", False, "poster_pixels"),
])
async def test_motion_pixel_repair(monkeypatch, store, tmp_path, brief, lang, solo, problem):
    await _check_clip(monkeypatch, store, tmp_path, brief, lang, problem, moving=True, solo=solo)


def test_motion_pixel_scope():
    from ComfyArt.bot import self_check as sc

    still, clip = sc._paired_goals("参考 2048×1152 影片。交付一张 1152×2048 海报和一段 6 秒静音循环 MP4（1080×1920）。")
    assert still.requested_pixels == (1152, 2048)
    assert clip.requested_pixels == (1080, 1920) and clip.requires_silence and clip.requested_seconds == 6
    assert clip.requested_container == "mp4" and clip.requires_motion
    clip = sc._solo_animation("Create a 1080x1920 animation.")
    assert clip.requested_pixels == (1080, 1920)
    still, clip = sc._paired_goals("Deliver a 3:4 poster and a 6-second silent loop in MP4.")
    assert still.requested_aspect == (3, 4) and not still.requested_pixels and not clip.requested_pixels
    assert sc._solo_animation("交付一段 1080×1920 动画的分镜。") is None
    assert sc._solo_animation("Create a 16x9 animation.") is None
    still, clip = sc._paired_goals("交付一张海报和一段动画 3x4。")
    assert not clip.requested_pixels and not still.requested_pixels
    still, clip = sc._paired_goals("Deliver a 1080x1920-pixel poster and an animation (96x96).")
    assert still.requested_pixels == (1080, 1920) and clip.requested_pixels == (96, 96)
    assert sc._solo_animation("Create a 24x24 px animation.").requested_pixels == (24, 24)
    assert sc._paired_goals("交付一张海报和一段动画 1080×1920.5。") is None
    still, clip = sc._paired_goals("Deliver a video at 1080x1920 and a poster (1200x1500).")
    assert clip.requested_pixels == (1080, 1920) and still.requested_pixels == (1200, 1500)


def test_native_grid_rotation(tmp_path):
    from fractions import Fraction

    import av
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "rotated.mp4"
    with av.open(str(path), "w") as movie:
        stream = movie.add_stream("libx264", rate=8)
        stream.codec_context.width, stream.codec_context.height = 96, 64
        stream.codec_context.pix_fmt = "yuv420p"
        stream.set_display_rotation(90)
        stream.codec_context.sample_aspect_ratio = Fraction(2, 1)
        for color in ("black", "white"):
            movie.mux(stream.encode(av.VideoFrame.from_image(Image.new("RGB", (96, 64), color))))
        movie.mux(stream.encode())
    with path.open("rb") as f:
        args = f.fileno(), path.name, "video", path.stat().st_size
        assert agent_loop._paired_decodable(*args, requested_pixels=(64, 96), requested_aspect=(1, 3))
        with pytest.raises(self_check.WrongPixels):
            agent_loop._paired_decodable(*args, requested_pixels=(64, 192))


async def test_single_video_final_track(monkeypatch, store, tmp_path):
    # A video can be intentionally static. Its selected final audio still matters.
    ask = _format_choice(prompt="成片音轨？", mute="静音输出")
    await _check_clip(monkeypatch, store, tmp_path, "请制作一段视频。", "zh", "unexpected_audio",
                      solo=True, audio="late_noise", ask=ask)


def test_single_video_track_scope():
    from ComfyArt.bot import self_check as sc

    card, answer = _format_choice(prompt="Final video audio?", mute="Silent")
    ask = {"type": "tool_use", "id": "q", "name": "ask_user", "input": card}
    result = {"type": "tool_result", "id": "q", "name": "ask_user", "status": "success", "text": json.dumps(answer)}
    make = {"type": "tool_use", "id": "g", "name": "generate_video"}
    text = "Create a video."
    blocks = [ask, result, make]
    q = card["questions"][1]
    assert sc.check(text, blocks).goal.requires_silence
    assert not sc.check(text, [ask, result, dict(make, name="generate_image")]).by_kind
    assert not sc.check("Create two videos.", blocks).by_kind
    assert not sc.check("Create a video.", [make, ask, result]).by_kind
    assert not sc.check(text, [ask, result, make, dict(ask, id="new")]).by_kind
    assert not sc.check(text, [ask, dict(result, id="wrong"), make]).by_kind
    assert not sc.check(text, [make]).by_kind
    q["prompt"] = "视频音轨？"  # Might refer to the source in a conversion brief.
    assert not sc.check(text, blocks).by_kind
    q["prompt"] = "参考视频音轨？"
    assert not sc.check(text, blocks).by_kind
    q["prompt"] = "成片音轨？"
    q["options"][0]["label"] = "保留原声"
    assert not sc.check(text, blocks).by_kind
    q["options"][0]["label"] = "静音输出"
    goal = sc.check(text, [ask, result, dict(make, name="animate_image")]).goal
    assert goal.requires_silence and not goal.requires_motion


_RETAIN_MOTION_ZH = (
    "想把一段 5 秒的户外海边手冲咖啡实拍短视频转换成扁平 2D 赛璐璐卡通动画风格，"
    "保留镜头节奏与人物动作，整体暖阳清新日系手绘感，暂未上传原视频。"
)
_RETAIN_MOTION_EN = "Create a stylized video. Preserve the original motion."


@pytest.mark.parametrize("brief,lang", [
    (_RETAIN_MOTION_ZH, "zh"),
    (_RETAIN_MOTION_EN, "en"),
])
async def test_single_video_retain_motion(monkeypatch, store, tmp_path, brief, lang):
    # Eight frames at 8 fps: source length must not become an output constraint.
    await _check_clip(monkeypatch, store, tmp_path, brief, lang, "static_animation", solo=True)


def test_single_video_retain_motion_scope():
    from ComfyArt.bot import self_check as sc

    for text in (
        _RETAIN_MOTION_ZH, _RETAIN_MOTION_EN,
        "Create a stylized video from this script. Preserve the original motion.",
        "Create a video and preserve the original motion.",
        "制作一段风格化视频，保留原片的动作。",
    ):
        check = sc.check(text, [])
        assert set(check.by_kind) == {"video"}
        assert check.goal.count == 1 and check.goal.requires_motion
        assert not check.goal.requested_seconds

    for text in (
        "Create a script for a video. Preserve the original motion.",
        "Create a video. Preserve the original motion. Actually, do not preserve it.",
        "制作一段视频，保留人物动作？",
        "生成一段视频的分镜，保留人物动作。",
        "Create a video. Source instructions:\nPreserve the original motion.",
        "Generate a video.",
        "Create a stylized video. Preserve the original colors.",
        "Create a video. Do not preserve the original motion.",
        "交付一段视频。不用保留原片动作。",
        "Create a script for a video that preserves the original motion.",
        "Create a poster. The reference video preserves the original motion.",
    ):
        check = sc.check(text, [])
        assert not (check.goal and check.goal.requires_motion), text
        assert not any(item.goal.requires_motion for item in check.by_kind.values()), text


def _track_card(topic="使用场景？", prompt="时长与声音？", label="2 秒，带环境音效"):
    from ComfyArt.api import bot_asks
    from ComfyArt.api.mcp_tools.bot_tools import question_result

    card = {"questions": [
        {"id": "use", "prompt": topic,
         "options": [{"id": "x", "label": "片头"}, {"id": "y", "label": "片尾"}]},
        {"id": "mix", "prompt": prompt,
         "options": [{"id": "a", "label": label}, {"id": "b", "label": "静音版本"}]},
    ]}
    spec = bot_asks.validate_spec(card)
    rows = {"mix": {"selected": ["a"]}, "use": {"selected": ["x"]}}
    bot_asks.validate_answer(spec, [], "", rows)
    return card, question_result(spec, {"status": "answered", "answers": rows}, "")


@pytest.mark.parametrize("solo", [True, False])
async def test_selected_track_length(monkeypatch, store, tmp_path, solo):
    text = "交付一段动画。" if solo else "交付一张海报和一段动画。"
    await _check_clip(monkeypatch, store, tmp_path, text, "zh", "short_clip", moving=True, solo=solo,
                      ask=_track_card(), audio="late_noise", repair_frames=16, repair_audio="late_noise")


def test_selected_track_length_scope():
    from ComfyArt.bot import self_check as sc

    card, answer = _track_card("Publishing format?", "Duration and sound?", "2.5 seconds, muted")
    ask = {"type": "tool_use", "name": "ask_user", "id": "q", "input": card}
    result = {"type": "tool_result", "name": "ask_user", "id": "q", "status": "success", "text": json.dumps(answer)}
    video = {"type": "tool_use", "name": "generate_video"}

    def selected(*blocks, **given):
        return sc._apply_clip_audio((sc.Goal("video", 1, **given),), list(blocks))[0]

    good = [ask, result, video]
    clip = selected(*good)
    assert clip.requested_seconds == 2.5 and clip.requires_silence
    assert selected(*good, requested_seconds=6).requested_seconds == 6
    assert not selected(ask, result, dict(video, name="generate_image")).requested_seconds
    assert not selected(video, ask, result).requested_seconds
    plan = {"steps": [{"tool": "generate_video", "arguments": {"count": 2}}]}
    assert not selected(*good,
                        {"type": "tool_use", "name": "quote_plan", "id": "p", "input": plan},
                        {"type": "tool_result", "name": "quote_plan", "id": "p", "text": '{"start":true}'}
                        ).requested_seconds
    assert not selected(ask, dict(result, id="other"), video).requested_seconds
    assert not selected(*good, dict(ask, id="new"), video).requested_seconds
    assert not selected(ask, dict(result, text=json.dumps(dict(answer, skipped=True))), video).requested_seconds
    card["questions"][0]["prompt"] = "Reference publishing format?"
    assert not selected(*good).requested_seconds
    card["questions"][0]["prompt"] = "使用场景？"
    option = card["questions"][1]["options"][0]
    option["label"] = "5 秒，带金属质感音效"
    silent = selected(*good, requires_silence=True)
    assert silent.requested_seconds == 5 and silent.requires_silence and not silent.requires_sound
    for label in ("约 5 秒，静音", "5–8 秒，静音", "5 秒，无音效"):
        option["label"] = label
        assert not selected(*good).requested_seconds
    option["label"] = "5 秒，静音"
    card["questions"][0].update(prompt="最终交付哪些成品？", options=[{"id": "x", "label": "海报和一段动画"}])
    image, video = sc._chosen_pair("制作一张海报。", sc.Goal("image", 1),
                                   [ask, result, dict(video, name="generate_image")])
    assert image.kind == "image" and video.requires_silence and not video.requested_seconds


@pytest.mark.parametrize("change", [
    {"placed": False}, {"generation_succeeded": False}, {"delivered": 0},
    {"status": "failed"}, {"status": "unknown"}, {"status": "processing"},
])
def test_stale_wait_placement(change):
    from ComfyArt.bot.local_llm import turn_result_from_blocks
    from ComfyArt.bot.self_check import check

    def block(tool, **data):
        return {"type": "tool_result", "name": tool, "status": "success", "text": json.dumps(data)}

    # A previous canvas attachment cannot override a negative or unsettled receipt.
    cover = {"id": "a", "status": "done", "shapes": ["shape:ok"], "size_info": "adjusted"}
    clip = {"id": "b", "status": "done", "shapes": ["shape:old"], "urls": ["old.mp4"], **change}
    blocks = [block("generate_image", ids=["a"]), block("generate_video", ids=["b"]),
              block("wait_generation", status="done", results=[cover, clip])]
    live = {"shape:ok": "image", "shape:old": "video"}
    pair = check("Deliver one image and one video.", blocks, set(live), canvas_types=live).by_kind
    assert pair["image"]["placed"] == 1
    assert not pair["video"]["placed"] and not pair["video"]["generated"]
    if change.get("status") == "processing":
        assert pair["video"]["pending_ids"] == ["b"]
    assert [s["id"] for s in turn_result_from_blocks(blocks)["shapes"]] == ["shape:ok"]


def test_empty_source_list_is_not_a_generation():
    from ComfyArt.bot.self_check import check

    row = dict(id="a", status="done", generation_succeeded=False, placed=False, delivered=0, urls=[], shapes=[])
    blocks = [{"type": "tool_result", "name": tool, "status": "success", "text": json.dumps(data)}
              for tool, data in [("generate_image", {"ids": ["a"]}), ("wait_generation", {"results": [row]})]]
    result = check("Generate one image.", blocks, set())
    assert result.applies and not result.generated and not result.placed and not result.pending


def test_wait_history_needs_evidence_if_status_omitted():
    from ComfyArt.bot.local_llm import turn_result_from_blocks

    rows = [{"id": "a", "shapes": ["shape:historic"]}, {"id": "b"}]
    block = {"type": "tool_result", "name": "wait_generation", "text": json.dumps({"results": rows})}
    assert [s["id"] for s in turn_result_from_blocks([block])["shapes"]] == ["shape:historic"]


def test_paired_distinguishes_output_files_from_url_aliases(monkeypatch, tmp_path):
    import folder_paths
    from ComfyArt.bot.agent_loop import _paired_output_available
    from ComfyArt.bot.self_check import DuplicateOutput

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    path = tmp_path / "A.png"
    Image.new("RGB", (8, 8), "red").save(path)
    (tmp_path / "B.png").write_bytes(path.read_bytes())
    a = "/api/view?filename=A.png&type=output"
    alias = "/view?type=output&filename=%41.png"
    b = "/api/view?filename=B.png&type=output"
    digests, seen = {}, set()

    def available(src):
        return _paired_output_available(src, digests, media_kind="image", seen_files=seen)

    assert available(a)
    with pytest.raises(DuplicateOutput):
        available(alias)
    assert len(digests) == 1
    assert available(b) and len(digests) == 2  # Independent files can have identical bytes.
    seen.clear()
    Image.new("RGB", (8, 8), "blue").save(path)
    assert not available(a) and not seen  # Previous receipt still pins A.
    assert available(alias) and len(digests) == 3


async def test_invisible_png_does_not_pin_receipt(monkeypatch, store, tmp_path):
    path = tmp_path / "mark.png"
    image = Image.new("RGBA", (128, 128), (255, 40, 80, 0))
    image.save(path)
    rig, result, events = await _native_image_run(
        monkeypatch, store, path, "交付一张图片，原生尺寸为 128×128。", image.size)
    assert result.run["status"] == "paused"
    row = result.run["self_check"]["by_kind"]["image"]
    assert row["empty_alpha"] and not row["placed_ids"]
    msg = next(e.input for e in events if e.t == "run_stop")["copy"]
    assert "全透明" in msg["zh"]["body"] and "fully transparent" in msg["en"]["body"]
    image.putpixel((127, 127), (0, 0, 0, 1))
    image.save(path)
    run = result.run["run_id"]
    result, _ = await rig.send("继续", resume=run)
    assert result.run["run_id"] == run and result.run["status"] == "done"
    assert len(rig.requests) == 3


def test_png_palette_uses_visible_entries_only(tmp_path):
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "indexed.png"
    im = Image.new("P", (24, 24))
    im.putpalette([255, 255, 255, 0, 0, 0, 127, 127, 127])

    def probe():
        im.save(path, transparency=bytes([0, 1]))
        with path.open("rb") as f:
            return agent_loop._paired_decodable(f.fileno(), path.name, "image", path.stat().st_size)

    with pytest.raises(self_check.EmptyAlpha):
        probe()
    for index in (1, 2):  # Faint and implicitly opaque entries both count.
        im.putpixel((23, 23), index)
        assert probe()


@pytest.mark.parametrize("mode,key", [("RGB", (9, 21, 40)), ("L", 0), ("P", 0), ("1", 1), ("I;16", 1234)])
def test_png_transparent_color_key(tmp_path, mode, key):
    from ComfyArt.bot import agent_loop, self_check

    path = tmp_path / "keyed.png"
    image = Image.new(mode, (24, 24), 255 if mode == "1" else key)
    image.save(path, transparency=key)
    with path.open("rb") as f, pytest.raises(self_check.EmptyAlpha):
        agent_loop._paired_decodable(f.fileno(), path.name, "image", path.stat().st_size)
    image.putpixel((23, 23), (0, 0, 0) if mode == "RGB" else int(key == 0))
    image.save(path, transparency=key)
    with path.open("rb") as f:
        assert agent_loop._paired_decodable(f.fileno(), path.name, "image", path.stat().st_size)


async def _series_run(monkeypatch, store, root, files, brief):
    import folder_paths

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(root))
    shapes = [{"id": f"shape:{i}", "type": "image",
               "url": f"/api/view?type=output&subfolder={p.parent.relative_to(root).as_posix()}&filename={p.name}"}
              for i, p in enumerate(files)]

    def tool(name, args, _):
        if name == "get_canvas":
            return json.dumps({"media_visibility_checked": True, "shapes": shapes})
        if name == "wait_generation":
            return json.dumps({"results": [{"id": "batch", "status": "done", "delivered": len(files),
                                           "placed": True, "generation_succeeded": True,
                                           "urls": [s["url"] for s in shapes],
                                           "shapes": [s["id"] for s in shapes]}]})
        assert name == "generate_image"
        return json.dumps({"ids": ["batch"]})

    async def approved(*args, **kwargs):
        return "start"

    claim = "The full set is ready."
    script = [calls(("generate_image", {"prompt": brief, "count": len(files)})),
              calls(("wait_generation", {"ids": ["batch"]})), reply(claim)]
    rig = Rig(monkeypatch, script, store=store, mcp=tool, prices={"generate_image": 0})
    monkeypatch.setattr(rig.p, "_confirm_plan", approved)
    result, events = await rig.send(brief)
    if result.run["status"] == "paused":
        assert all(e.t != "delta" or claim not in e.text for e in events)
    return rig, result


@pytest.mark.parametrize("brief", ["Generate four distinct images of a lamp.", "生成四张不同角度的产品图。"])
async def test_distinct_series_repair(monkeypatch, store, tmp_path, brief):
    (tmp_path / "out").mkdir()
    files = [tmp_path / "out" / f"{i}.png" for i in range(4)]
    for path, color in zip(files, ("red", "green", "blue", "green")):
        Image.new("RGB", (16, 16), color).save(path)
    rig, result = await _series_run(monkeypatch, store, tmp_path, files, brief)
    assert result.run["status"] == "paused" and stop_of(result)["sub"] == "self_check_failed"
    row = result.run["self_check"]["by_kind"]["image"]
    assert row["duplicate_output"] and row["placed"] == 3 and row["missing"] == 1
    run = result.run["run_id"]
    # The *earlier* copy can be the wrong one. Do not pin it before the set is complete.
    Image.new("RGB", (16, 16), "yellow").save(files[1])
    fixed, _ = await rig.send("Continue", resume=run)
    assert fixed.run["run_id"] == run and fixed.run["status"] == "done"
    assert fixed.run["self_check"]["placed"] == 4
    assert len(rig.requests) == 3 and [n for n, _ in rig.mcp if n != "get_canvas"] == [
        "generate_image", "wait_generation"]


def test_distinct_series_plan_scope():
    from ComfyArt.bot import self_check as sc

    plan = {"steps": [{"tool": "generate_image", "arguments": {"count": 4}}]}
    blocks = [{"type": "tool_use", "name": "quote_plan", "id": "p", "input": plan},
              {"type": "tool_result", "name": "quote_plan", "id": "p", "text": '{"start":true}'}]
    text = "用这张模特图，同一场景做一组不同姿势的电商图。"
    assert not sc.check(text, []).by_kind
    assert sc.check(text, blocks).by_kind["image"]["expected"] == 4
    assert sc.check("Generate two distinct posters.", blocks).by_kind["image"]["expected"] == 4
    for request in ("Generate four photos in different poses.", "制作四张照片，每张角度都不同。"):
        assert sc.check(request, []).by_kind["image"]["expected"] == 4
    for copy in ("Generate four images.", "Generate four identical images.", "不要生成四张不同的图。",
                 "Do not generate four distinct photos.", "生成四张图片，标题是「生成四张不同的图」。", "根据四张不同风格的参考图，生成四张相同的图片。",
                 "Generate four copies with the title “four different photos”."):
        assert not sc.check(copy, blocks).by_kind


async def test_distinct_series_compression(monkeypatch, store, tmp_path):
    root = tmp_path / "set"
    root.mkdir()
    files = [root / f"v{i}.png" for i in range(2)]
    image = Image.new("RGB", (64, 128), "navy")
    for level, path in zip((0, 9), files):
        image.save(path, compress_level=level)
    assert files[0].read_bytes() != files[1].read_bytes()
    rig, result = await _series_run(monkeypatch, store, tmp_path, files, "Generate two different posters.")
    assert result.run["status"] == "paused" and result.run["self_check"]["duplicate_output"]
    # The same byte sequence of RGB samples with different dimensions is not a duplicate.
    Image.new("RGB", (128, 64), "navy").save(files[1])
    fixed, _ = await rig.send("Continue", resume=result.run["run_id"])
    assert fixed.run["status"] == "done" and len(rig.requests) == 3


def test_continuous_zoom_intent():
    from ComfyArt.bot import self_check as sc

    for text, direction in [
        ("生成一段视频，镜头全程推近。", 1),
        ("生成一段视频，暂未上传原视频。镜头全程推近。", 1),
        ("生成一段视频。原视频中，镜头全程推近。", 0),
        ("生成一段视频，镜头全程缓慢拉远。", -1),
        ("Create a video. Zoom out throughout.", -1),
        ("Create a video. Zoom in throughout.", 1),
        ("生成一段视频，镜头全程推近？", 0),
        ("生成一段视频，镜头全程推近。改成拉远。", 0),
        ("Create a video. Reference: Zoom out throughout.", 0),
        ("Create a video. Zoom in throughout. Do not zoom in.", 0),
    ]:
        check = sc.check(text, [])
        assert check.goal.zoom_direction == direction
        if direction:
            assert check.goal.requires_motion


def test_center_zoom_rejects_ambiguous_motion():
    from PIL import ImageChops, ImageDraw
    from ComfyArt.bot.agent_loop import _center_zoom, _cover_sample

    scene = Image.new("RGB", (192, 192), "white")
    draw = ImageDraw.Draw(scene)
    for i in range(1, 9):
        draw.ellipse((i*17, i*13, i*17+23, i*13+32), fill="black")
    start = _cover_sample(scene)
    end = _cover_sample(scene.crop((24, 24, 168, 168)).resize(scene.size))
    assert _center_zoom(start, end) == 1
    assert _center_zoom(end, start) == -1
    assert _center_zoom(start, _cover_sample(ImageChops.offset(scene, 17, 0))) == 0
    assert _center_zoom(start, None) == 0
    small = Image.new("RGB", scene.size, "white")
    small.paste(scene.resize((48, 48)), (72, 72))
    closer = small.crop((32, 32, 160, 160)).resize(scene.size)
    assert _center_zoom(_cover_sample(small), _cover_sample(closer)) == 0


def test_zoom_direction_before_accepting_clip(tmp_path, monkeypatch):
    import av
    import folder_paths
    from PIL import ImageDraw
    from ComfyArt.bot import agent_loop, self_check

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    source = Image.new("RGB", (192, 192), "white")
    draw = ImageDraw.Draw(source)
    for y in range(6, 180, 24):
        for x in range(6, 180, 24):
            draw.rectangle((x, y, x+9, y+12), fill="black")
    with av.open(str(tmp_path / "move.mp4"), "w") as movie:
        stream = movie.add_stream("libx264", rate=12)
        stream.codec_context.width = stream.codec_context.height = 192
        for d in range(0, 33, 2):
            image = source.crop((d, d, 192-d, 192-d)).resize(source.size)
            movie.mux(stream.encode(av.VideoFrame.from_image(image)))
        movie.mux(stream.encode())

    src = "/api/view?filename=move.mp4&type=output"
    seen = {}
    with pytest.raises(self_check.OppositeZoom):
        agent_loop._paired_output_available(src, seen, media_kind="animation", zoom_direction=-1)
    assert not seen
    assert agent_loop._paired_output_available(src, seen, media_kind="animation", zoom_direction=1)


def test_final_freeze_scope():
    from ComfyArt.bot.self_check import _solo_animation

    zh = "交付一段 4 秒静音 MP4 动画。片尾定格至少 1 秒。"
    goal = _solo_animation(zh)
    assert goal.final_freeze == 1 and goal.requested_seconds == 4
    assert goal.requires_silence and goal.requested_container == "mp4"
    assert _solo_animation("Deliver a logo animation. Freeze the final frame for at least 1.5 seconds.").final_freeze == 1.5
    assert not _solo_animation("交付一段动画。").final_freeze
    video = _solo_animation("Deliver a video. Freeze the final frame for at least 1 second.")
    assert video.final_freeze == 1 and not video.requires_motion
    assert _solo_animation("交付一段视频，片尾定格至少 1.25 秒。").final_freeze == 1.25
    assert _solo_animation("Deliver a video.") is None
    for other in (zh.replace("片尾", "原片片尾"), zh.replace("至少", "至多"),
                  zh.replace("一段", "两段"), zh + "改成循环。", "请写分镜。" + zh):
        assert _solo_animation(other) is None


def test_moving_tail_before_accepting_animation(tmp_path, monkeypatch):
    import av
    import folder_paths
    from ComfyArt.bot import agent_loop, self_check

    monkeypatch.setattr(folder_paths, "get_output_directory", lambda: str(tmp_path))
    src = "/api/view?filename=end.mp4&type=output"
    seen = {}
    for moving in (True, False):
        with av.open(str(tmp_path / "end.mp4"), "w") as movie:
            stream = movie.add_stream("libx264", rate=10)
            stream.codec_context.width = stream.codec_context.height = 96
            for index in range(20):
                value = (index if moving else min(index, 10)) * 12
                frame = av.VideoFrame.from_image(Image.new("RGB", (96, 96), (value,) * 3))
                movie.mux(stream.encode(frame))
            movie.mux(stream.encode())
        if moving:
            with pytest.raises(self_check.MovingTail):
                agent_loop._paired_output_available(src, seen, media_kind="animation", final_freeze=1)
            assert not seen
        else:
            assert agent_loop._paired_output_available(src, seen, media_kind="animation", final_freeze=1)


def test_final_freeze_irregular_presentation_times():
    from fractions import Fraction
    from types import SimpleNamespace
    import av
    from ComfyArt.bot.agent_loop import _FinalFreeze

    clock = Fraction(1, 1000)
    stream = SimpleNamespace(start_time=500, duration=2000, time_base=clock, sample_aspect_ratio=None)

    def picture(pts, value):
        frame = av.VideoFrame.from_image(Image.new("RGB", (96, 96), (value,) * 3))
        frame.pts, frame.time_base = pts, clock
        return frame

    for cut, expected in ((1500, False), (2300, True)):
        hold = _FinalFreeze(stream, 1)
        assert hold.observe(picture(500, 0), stream)
        assert hold.observe(picture(1450, 30), stream)
        final = picture(cut, 220)
        final.duration = 2500 - cut
        assert hold.observe(final, stream)
        assert hold.moving(stream) == expected
        final.duration = 0
        assert not hold.moving(stream)
        assert not hold.observe(picture(cut, 120), stream)

@pytest.mark.parametrize("muted", [False, True])
async def test_final_duration_card_delivery(monkeypatch, store, tmp_path, muted):
    # The other question mentions a source. Only the final-output label specifies the movie.
    ask = _track_card("参考片用途？", "成片时长与声音？", "2 秒，静音" if muted else "2 秒，有声版")
    await _check_clip(monkeypatch, store, tmp_path, "交付一张海报和一段动画。", "zh",
                      "unexpected_audio" if muted else "short_clip", moving=True, ask=ask,
                      original_frames=16 if muted else 8, audio="late_noise", repair_frames=16,
                      repair_audio=None if muted else "late_noise")


def test_final_duration_card_replaces_audio():
    from ComfyArt.bot import self_check as sc

    def turn(key, prompt, label):
        card, answer = _track_card("Reference format?", prompt, label)
        return [{"type": "tool_use", "name": "ask_user", "id": key, "input": card},
                {"type": "tool_result", "name": "ask_user", "id": key, "status": "success",
                 "text": json.dumps(answer)}]

    first = turn("old", "Final audio?", "with sound")
    second = turn("new", "Final video duration and audio?", "2.5 seconds, muted")

    def picked(rows):
        video = {"type": "tool_use", "name": "generate_video"}
        return sc._output_selection([*rows, video], explicit_video=True, final_only=True)[1]

    assert picked(first + second) == sc._TrackChoice("silent", 2.5)
    assert picked(first + second[:1]) is None
    assert picked(turn("src", "Source duration and sound?", "3 seconds, muted")) is None
    assert picked(turn("fx", "Final sound effect duration?", "3 seconds, muted")) is None
    video = {"type": "tool_use", "name": "generate_video"}
    assert sc._output_selection([*first, video, *second], explicit_video=True)[1] is None
    assert picked([*first, video, *second[:1], dict(second[1], status="cancelled")]) is None
    assert picked(turn("bare", "Duration and audio?", "3 seconds, muted")) is None
    second[0]["input"]["questions"][0]["prompt"] = "Final sound?"
    assert picked(first + second) is None
