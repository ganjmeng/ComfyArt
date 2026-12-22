"""Regression for #1635: Continue verifies persisted delivery on the live canvas."""
import json

import pytest

from test_agent_budget_391 import Rig, calls, card, reply, stop_of, store  # noqa: F401


@pytest.mark.parametrize("obstacle", [None, "disconnected", "replaced"])
async def test_continue_rechecks_hidden_poster_without_model(monkeypatch, store, obstacle):
    ids = ["shape:a", "shape:b"]
    urls = ["/api/view?filename=poster-a.png", "/api/view?filename=poster-b.png"]
    claim = "两张海报已完成"
    canvas = "visible"

    def read_canvas(name, args, index):
        assert name == "get_canvas"
        if canvas == "disconnected":
            return ConnectionError("canvas disconnected")
        shapes = [{"id": sid, "type": "image", "url": url} for sid, url in zip(ids, urls)]
        if canvas == "hidden":
            shapes[1]["visible"] = False
        elif canvas == "replaced":
            shapes[1]["url"] = "/api/view?filename=replacement.png"
        return json.dumps({"shapes": shapes})

    def initial_mcp(name, args, index):
        nonlocal canvas
        if name == "generate_image":
            return json.dumps({"ids": ["job"]})
        if name == "wait_generation":
            return json.dumps({"results": [{
                "id": "job", "status": "done", "delivered": 2, "shapes": ids, "urls": urls,
            }]})
        if index == 4:
            canvas = "hidden"
        return read_canvas(name, args, index)

    initial = Rig(monkeypatch, [
        calls(("generate_image", {"prompt": "spring", "model": "m", "count": 2})),
        calls(("wait_generation", {"ids": ["job"]})),
        reply(claim),
    ], store=store, mcp=initial_mcp, prices={"generate_image": 0.01})
    result, events = await initial.send("生成两张海报")
    run_id = result.run["run_id"]
    assert len(initial.requests) == 3
    assert card(events)["copy"]["zh"]["primary"] == "重新核对"
    assert card(events)["copy"]["en"]["primary"] == "Recheck canvas"
    assert [name for name, _ in initial.mcp] == [
        "generate_image", "wait_generation", "get_canvas", "get_canvas",
    ]

    def check_turn(result, events, placed):
        status, code = ("done", "done") if placed == ids else ("paused", "stuck:self_check_failed")
        assert result.run["run_id"] == run_id
        assert stop_of(result)["code"] == code
        assert result.run["status"] == status
        check = result.run["self_check"]
        assert (check["generated"], check["placed_ids"], check["missing"]) == (2, placed, 2 - len(placed))
        saved = store.get_run(run_id)
        assert (saved["status"], saved["stop"]["code"]) == (status, code)
        deltas = [e.text for e in events if e.t == "delta"]
        assert not result.error
        if placed == ids:
            assert len(deltas) == 1 and "2 张图" in deltas[0] and claim not in deltas[0]
        else:
            assert not deltas
        assert claim not in json.dumps(saved["state"]["blocks"], ensure_ascii=False)

    check_turn(result, events, ids[:1])

    async def continue_run(state, placed):
        nonlocal canvas
        canvas = state
        restarted = Rig(monkeypatch, [], store=store, mcp=read_canvas)
        result, events = await restarted.send("", resume=run_id)
        assert restarted.requests == []
        assert [name for name, _ in restarted.mcp] == ["get_canvas"]
        check_turn(result, events, placed)

    await continue_run("hidden", ids[:1])
    if obstacle:
        await continue_run(obstacle, [] if obstacle == "disconnected" else ids[:1])
    await continue_run("visible", ids)


@pytest.mark.parametrize("issue", ["short", "no-urls", "wrong-source"])
async def test_recheck_not_offered_for_unverified_files(monkeypatch, store, issue):
    def mcp(name, args, index):
        if name == "generate_image":
            return '{"ids":["job"]}'
        if name == "wait_generation":
            job = dict(id="job", status="done", delivered=1 if issue == "short" else 2,
                       shapes=["shape:a", "shape:b"])
            if issue != "no-urls":
                job["urls"] = ["a.png", "b.png"]
            return json.dumps({"results": [job]})
        assert name == "get_canvas"
        return json.dumps({"shapes": [
            {"id": "shape:a", "url": "a.png"},
            {"id": "shape:b", "url": "c.png" if issue == "wrong-source" else "b.png", "visible": False},
        ]})

    rig = Rig(monkeypatch, [calls(("generate_image", {"prompt": "pair", "count": 2})),
                            calls(("wait_generation", {"ids": ["job"]})), reply("done")], store=store, mcp=mcp)
    result, events = await rig.send("生成两张海报")
    assert stop_of(result)["code"] == "stuck:self_check_failed"
    assert not store.get_run(result.run["run_id"])["state"].get("recheck_images")
    assert card(events)["copy"]["zh"]["primary"] == "继续"


@pytest.mark.parametrize("failure", ["corrupt", "missing"])
async def test_continue_rechecks_visible_images_from_disk(monkeypatch, store, tmp_path, failure):
    from PIL import Image

    folder = tmp_path / "output" / "wavespeed"
    folder.mkdir(parents=True, exist_ok=True)
    ids = ["shape:a", "shape:b"]
    paths = [folder / f"ws_abc123456789_{i}.png" for i in range(2)]
    for path, color in zip(paths, ("red", "blue")):
        Image.new("RGB", (32, 32), color).save(path)
    urls = [f"/api/view?filename={path.name}&subfolder=wavespeed&type=output" for path in paths]
    shapes = [{"id": sid, "type": "image", "url": url} for sid, url in zip(ids, urls)]
    original = paths[1].read_bytes()

    def mcp(name, args, index):
        if name == "generate_image":
            return '{"ids":["job"]}'
        if name == "wait_generation":
            return json.dumps({"results": [dict(id="job", status="done", delivered=2, shapes=ids, urls=urls)]})
        assert name == "get_canvas"
        if index == 4:
            if failure == "corrupt":
                paths[1].write_bytes(original[:48])
            else:
                paths[1].unlink()
        return json.dumps({"shapes": shapes})

    initial = Rig(monkeypatch, [calls(("generate_image", {"prompt": "pair", "count": 2})),
                               calls(("wait_generation", {"ids": ["job"]})), reply("两张图已完成")],
                  store=store, mcp=mcp)
    result, events = await initial.send("生成两张图")
    assert (result.run["status"], stop_of(result)["code"]) == ("paused", "stuck:self_check_failed")
    assert result.run["self_check"]["placed_ids"] == ids[:1]
    assert card(events)["copy"]["zh"]["primary"] == "重新核对"
    assert "恢复原文件" in card(events)["copy"]["zh"]["body"]
    assert not [e for e in events if e.t == "delta"]

    paths[1].write_bytes(original)
    resumed = Rig(monkeypatch, [], store=store, mcp=mcp)
    result, _ = await resumed.send("", resume=result.run["run_id"])
    assert resumed.requests == []
    assert [name for name, _ in resumed.mcp] == ["get_canvas"]
    assert (result.run["status"], stop_of(result)["code"]) == ("done", "done")
    assert result.run["self_check"]["placed_ids"] == ids


async def test_continue_rechecks_duplicate_pixels_across_jobs(monkeypatch, store, tmp_path):
    from PIL import Image, PngImagePlugin

    folder = tmp_path / "output" / "wavespeed"
    folder.mkdir(parents=True)
    ids = ["shape:a", "shape:b"]
    jobs = ["job-a", "job-b"]
    paths = [folder / f"ws_abc123456789_{i}.png" for i in range(2)]
    urls = [f"/api/view?filename={path.name}&subfolder=wavespeed&type=output" for path in paths]
    shapes = [{"id": sid, "type": "image", "url": url} for sid, url in zip(ids, urls)]
    claim = "两张海报已完成"

    Image.new("RGB", (32, 32), "blue").save(paths[1])
    original = paths[1].read_bytes()
    for path, job in zip(paths, jobs):
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("job", job)
        Image.new("RGB", (32, 32), "red").save(path, pnginfo=metadata)
    assert paths[0].read_bytes() != paths[1].read_bytes()

    def read_canvas(name, args, index):
        assert name == "get_canvas"
        return json.dumps({"shapes": shapes})

    def initial_mcp(name, args, index):
        if name == "generate_image":
            return json.dumps({"ids": jobs})
        if name == "wait_generation":
            return json.dumps({"results": [
                dict(id=job, status="done", delivered=1, shapes=[sid], urls=[url])
                for job, sid, url in zip(jobs, ids, urls)
            ]})
        return read_canvas(name, args, index)

    rig = Rig(monkeypatch, [
        calls(("generate_image", {"prompt": "spring", "count": 2})),
        calls(("wait_generation", {"ids": jobs})),
        reply(claim),
    ], store=store, mcp=initial_mcp)
    result, events = await rig.send("生成两张海报")
    run_id = result.run["run_id"]
    assert len(rig.requests) == 3

    def check_paused(result, events):
        assert (result.run["status"], stop_of(result)["code"]) == ("paused", "stuck:self_check_failed")
        check = result.run["self_check"]
        assert (check["generated"], check["placed"], check["missing"]) == (2, 1, 1)
        assert check["placed_ids"] == ids[:1]
        assert "画面完全相同" in card(events)["copy"]["zh"]["body"]
        assert card(events)["copy"]["zh"]["primary"] == "重新核对"
        assert not [event for event in events if event.t == "delta"]

    async def recheck():
        restarted = Rig(monkeypatch, [], store=store, mcp=read_canvas)
        result, events = await restarted.send("", resume=run_id)
        assert restarted.requests == []
        assert [name for name, _ in restarted.mcp] == ["get_canvas"]
        assert result.run["run_id"] == run_id
        return result, events

    check_paused(result, events)
    check_paused(*(await recheck()))

    paths[1].write_bytes(original)
    result, events = await recheck()
    assert (result.run["status"], stop_of(result)["code"]) == ("done", "done")
    assert result.run["self_check"]["placed_ids"] == ids
    deltas = [event.text for event in events if event.t == "delta"]
    assert len(deltas) == 1 and "2 张图" in deltas[0] and claim not in deltas[0]
