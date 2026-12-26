"""#33 PR2: mock happy (+ one error each where feasible) for local canvas tools
that lack dedicated mocks.

Drives the real MCP relay (`/comfyart/mcp` → page command → `/comfyart/mcp_command_result`)
with a stub page, same pattern as `tests/test_mcp.py`. Result shapes mirror
`src/botLayout.ts` / `src/botCommands.ts` and the agent-regression FakePage.

$0 only: no Playwright, no WaveSpeed, no paid submit.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from ComfyArt.api.mcp_tools import canvas
from conftest import SENT
from server import PromptServer


async def _open(client, project="p", tab="tab-1"):
    PromptServer.instance.sockets[tab] = object()
    await client.post("/comfyart/mcp_page", json={"client_id": tab, "project": project})


def _rpc(method, params=None, rid=1):
    return {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}}


async def _answer_commands(client, reply):
    for _ in range(200):
        commands = [d for e, d in SENT if e == "comfyart-mcp-command"]
        if commands:
            SENT.clear()
            for c in commands:
                await client.post("/comfyart/mcp_command_result", json={"command_id": c["id"], **reply(c)})
            return commands
        await asyncio.sleep(0.01)
    raise AssertionError("no command was sent")


async def _call(client, name: str, args: dict):
    return asyncio.create_task(
        client.post("/comfyart/mcp", json=_rpc("tools/call", {"name": name, "arguments": args}))
    )


def _text(data: dict) -> str:
    return data["result"]["content"][0]["text"]


def _payload(data: dict) -> dict:
    return json.loads(_text(data))


async def test_contain_requires_unambiguous_placement(monkeypatch):
    args = dict(id="shape:ref", frame="shape:board", x=5, y=0, width=120, height=60, fit="contain")
    bounds = dict(x=35, y=0, width=60, height=60)
    calls = []

    async def submit(action, fields, *_, **kwargs):
        calls.append((action, fields))
        return {"id": "shape:logo", "placed_bounds": bounds}

    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_image"]["handler"]
    for conflict in ({"fit": "stretch"}, {"crop": {}}, {"keep_visible": {}}):
        with pytest.raises(ValueError, match="fit=contain"):
            await place({**args, **conflict})
    assert (await place(args))["placed_bounds"] == bounds
    assert calls == [("place_image", args)]


async def test_keep_visible_rejects_clipped_detail_before_placement(monkeypatch):
    calls = []

    async def place(action, fields, *_, **kwargs):
        calls.append((action, fields))
        return {"id": "shape:copy"}

    monkeypatch.setattr(canvas, "submit_command", place)
    place_image = canvas.TOOLS["place_image"]["handler"]
    detail = dict(left=0.05, top=0.2, right=0.45, bottom=0.8)
    args = dict(id="shape:src", frame="shape:dst", x=0, y=0, width=1000, height=1000,
                crop=dict(left=0.1875, top=0, right=0.8125, bottom=1))
    with pytest.raises(ValueError, match="keep_visible at left"):
        await place_image({**args, "keep_visible": detail})
    with pytest.raises(ValueError, match="ordered"):
        await place_image({**args, "keep_visible": {**detail, "bottom": 0.2}})
    assert not calls
    args["crop"] = dict(left=0.05, top=0, right=0.675, bottom=1)
    assert await place_image({**args, "keep_visible": detail}) == {
        "id": "shape:copy",
        "detail_crop": dict(x=0, y=200, width=640, height=600),
    }
    assert calls == [("place_image", args)]

    auto = {key: value for key, value in args.items() if key != "crop"}
    for invalid in (None, {}, {**detail, "left": True}, {**detail, "right": 1.01},
                    {**detail, "bottom": detail["top"]}):
        with pytest.raises(ValueError, match="keep_visible"):
            await place_image({**auto, "keep_visible": invalid})
    assert calls == [("place_image", args)]
    auto["keep_visible"] = detail
    assert await place_image(auto) == {"id": "shape:copy"}
    assert calls[-1] == ("place_image", auto)


async def test_place_image_projects_visible_detail_using_applied_crop(monkeypatch):
    detail = dict(left=0.32, top=0.38, right=0.67, bottom=0.62)
    crop = dict(left=0.2, top=0.25, right=0.8, bottom=0.75)
    args = dict(id="shape:src", frame="shape:dst", x=17.5, y=43.25, width=123, height=79,
                keep_visible=detail)
    receipt = {"id": "shape:copy", "applied_crop": crop}

    async def place(action, fields, *_, **kwargs):
        assert (action, fields) == ("place_image", args)
        return dict(receipt)

    monkeypatch.setattr(canvas, "submit_command", place)
    place_image = canvas.TOOLS["place_image"]["handler"]
    assert await place_image(args) == {
        **receipt,
        "detail_crop": dict(x=42, y=63, width=72, height=39),
    }

    # The same detail on a 410 × 316 original, placed at half scale.
    receipt.update(crop_width_px=246, crop_height_px=158, scale_x=0.5, scale_y=0.5)
    result = await place_image(args)
    assert result["source_detail_crop"] == dict(x=131, y=120, width=144, height=76)
    assert result["detail_crop"] == dict(x=42, y=63, width=72, height=39)
    receipt.update(crop_width_px=246.5, source_detail_crop=result["source_detail_crop"])
    incomplete = await place_image(args)
    assert "source_detail_crop" not in incomplete
    assert incomplete["detail_crop"] == result["detail_crop"]

    for receipt in (
        {"id": "shape:copy"},
        {"id": "shape:copy", "applied_crop": {**crop, "right": 0.1}},
        {"id": "shape:copy", "applied_crop": {**crop, "left": 0.35}},
    ):
        assert await place_image(args) == receipt


async def test_find_text_never_treats_legacy_frame_previews_as_no_matches(monkeypatch):
    args = {"ids": ["shape:wide", "shape:tall"], "find_text": "20:00"}

    async def submit(action, fields, *_, **kwargs):
        assert fields == args
        return {"page": "page:test", "shapes": [{"id": sid, "type": "frame"} for sid in fields["ids"]]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    with pytest.raises(ValueError, match="search unavailable"):
        await canvas.TOOLS["get_canvas"]["handler"](args)


@pytest.mark.parametrize("kind", ["incomplete", "animated", "transparent", "missing_row", "black_row"])
async def test_static_artboard_must_decode(tmp_path, monkeypatch, kind):
    from hashlib import sha256
    from PIL import Image, PngImagePlugin

    path = tmp_path / "board.png"
    image = Image.new("RGBA", (48, 36), "#44556688")
    image.save(path, save_all=True, append_images=[Image.new("RGBA", image.size)] if kind == "animated" else [])
    if kind in ("incomplete", "missing_row", "black_row"):
        import zlib

        # Same dimensions and valid chunk checksums. A clean stream end
        # one row early must not be confused with an intentional black row.
        png = path.read_bytes()
        start = png.index(b"IDAT")
        payload = png[start + 4:start + 16]
        if kind != "incomplete":
            rows = (b"\0" + b"\xff" * (48 * 4)) * 35
            if kind == "black_row":
                rows += b"\0" + b"\0\0\0\xff" * 48
            payload = zlib.compress(rows)
        with path.open("wb") as out:
            out.write(png[:start - 4])
            PngImagePlugin.putchunk(out, b"IDAT", payload)
            PngImagePlugin.putchunk(out, b"IEND", b"")
        with Image.open(path) as partial:
            partial.verify()

    args = {"id": "shape:board", "width": 48, "height": 36}
    receipt = {**args, "status": "done", "format": "png", "content_revision": "a" * 64,
               "url": "/api/view?filename=board.png&subfolder=comfyart&type=input",
               "sha256": sha256(path.read_bytes()).hexdigest()}

    async def submit(*args, **kwargs):
        return receipt

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "view_path", lambda url: path)
    export = canvas.TOOLS["export_artboard"]["handler"]
    if kind in ("transparent", "black_row"):
        assert await export(args) == receipt
    else:
        with pytest.raises(ValueError, match="static artboard" if kind == "animated" else "pixels"):
            await export(args)


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P", "RGB", "L"])
def test_artboard_export_requires_visible_pixels(tmp_path, monkeypatch, mode):
    from hashlib import sha256
    from PIL import Image

    # Hidden color is not visible ink. Even one faint mark on clear film is.
    hidden, ink = {
        "RGBA": ((9, 31, 55, 0), (0, 0, 0, 1)),
        "LA": ((31, 0), (0, 1)),
        "P": (1, 2),
        "RGB": ((9, 31, 55), (0, 0, 0)),
        "L": (31, 0),
    }[mode]
    path = tmp_path / "film.png"
    image = Image.new(mode, (61, 83), hidden)
    if mode == "P":
        image.putpalette([25, 36, 77, 80, 90, 40, 0, 0, 0])
        image.putpixel((0, 0), 0)
        image.info["transparency"] = bytes([0, 0])
    elif "A" not in mode:
        image.info["transparency"] = hidden
    image.save(path)
    monkeypatch.setattr(canvas, "view_path", lambda url: path)
    digest = sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="fully transparent"):
        canvas.verified_artboard_png("film", image.size, digest)
    assert digest not in canvas._DECODED_ARTBOARDS
    image.putpixel((60, 82), ink)
    image.save(path)
    data = path.read_bytes()
    assert canvas.verified_artboard_png("film", image.size) == (data, sha256(data).hexdigest())


async def test_export_requires_confirmation_only_for_requested_layers(monkeypatch):
    frame = {"id": "shape:page", "width": 30, "height": 40}
    receipt = {**frame, "status": "done", "format": "png", "sha256": "a" * 64, "content_revision": "b" * 64,
               "url": "/api/view?filename=page.png&subfolder=comfyart&type=input"}

    async def submit(action, fields, *_, **kwargs):
        assert action == "export_artboard" and fields == request
        return reply

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "verified_artboard_png", lambda *args: None)
    export = canvas.TOOLS["export_artboard"]["handler"]
    request, reply = frame, receipt
    assert await export(request) == receipt
    for requirement in ({"required_text": ["B"]}, {"required_skill_image": {"id": "kit", "path": "b.png"}}):
        request = {**frame, **requirement}
        for reply in (receipt, {**receipt, "layers_checked": 1}):
            with pytest.raises(ValueError, match="layer checks unavailable"):
                await export(request)
        reply = {**receipt, "layers_checked": True}
        assert await export(request) == reply


async def test_export_rechecks_protected_source_detail(monkeypatch):
    frame = {"id": "shape:card", "width": 320, "height": 240}
    detail = {"left": .25, "top": .1, "right": .75, "bottom": .9}
    request = {**frame, "required_skill_image": {"id": "kit", "path": "item.png"}, "keep_visible": detail}
    receipt = {**frame, "status": "done", "format": "png", "layers_checked": True, "sha256": "a" * 64,
               "content_revision": "b" * 64, "url": "/api/view?filename=card.png&subfolder=comfyart&type=input"}

    async def submit(action, fields, *_, **kwargs):
        assert action == "export_artboard" and fields == request
        return receipt

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "verified_artboard_png", lambda *args: None)
    export = canvas.TOOLS["export_artboard"]["handler"]
    with pytest.raises(ValueError, match="required_skill_image"):
        await export({**frame, "keep_visible": detail})
    with pytest.raises(ValueError, match="normalized"):
        await export({**request, "keep_visible": {**detail, "right": .1}})
    with pytest.raises(ValueError, match="detail check unavailable"):
        await export(request)
    receipt["detail_checked"] = True
    assert await export(request) == receipt


async def test_export_rechecks_installed_csv_after_png_verification(monkeypatch):
    import hashlib

    frame = {"id": "shape:pass", "width": 160, "height": 80}
    revision = {**frame, "content_revision": "a" * 64}
    ref = {"id": "pass", "path": "fares.csv", "has_header": True}
    cells = [{"id": f"shape:c{i}", "frame": frame["id"], "type": "ca-text", "name": text,
              "x": 75 * i, "y": 0, "width": 70, "height": 24} for i, text in enumerate(("Adult", "€16"))]
    request = {**frame, "required_rows": {"ids": [cell["id"] for cell in cells], "expected_csv": ref}}
    original = "Pass,Price\nAdult,€16\n"

    async def read(args):
        text = after if verified else original
        if text is None:
            raise ValueError("Source removed")
        return {**ref, "offset": 0, "total_chars": len(text), "content": text, "has_more": False, "next_offset": None}

    async def submit(action, fields, *_, **kwargs):
        if action == "get_canvas":
            if "export_revisions_for" in fields:
                return {"export_revisions": {frame["id"]: revision}}
            return {"page": "page:main", "shapes": cells}
        assert action == "export_artboard"
        return {**revision, "status": "done", "format": "png", "sha256": "b" * 64,
                "url": "/api/view?filename=pass.png&subfolder=comfyart&type=input"}

    monkeypatch.setitem(canvas.TOOLS["skill"], "handler", read)
    monkeypatch.setattr(canvas, "submit_command", submit)
    verified = []
    monkeypatch.setattr(canvas, "verified_artboard_png", lambda *args: verified.append(True))
    export = canvas.TOOLS["export_artboard"]["handler"]
    after = original
    receipt = await export(request)
    assert receipt["rows_checked"] == 1 and receipt["csv_sha256"] == hashlib.sha256(original.encode()).hexdigest()
    for after in (original.replace("€16", "€18"), None):
        verified.clear()
        with pytest.raises(ValueError, match="CSV.*PNG may have been saved"):
            await export(request)
        assert verified


async def test_export_requires_matching_rows_on_the_verified_artboard(monkeypatch):
    frame = {"id": "shape:menu", "width": 30, "height": 40}
    expected_rows = [["Balcony", "£18"], ["Floor", "£24"]]
    cells = [
        {"id": f"shape:cell-{row}-{col}", "frame": frame["id"], "type": "ca-text", "name": text,
         "x": col * 15, "y": row * 15, "width": 14, "height": 8}
        for row, values in enumerate(expected_rows) for col, text in enumerate(values)
    ]
    ids = [cell["id"] for cell in cells]
    request = {**frame, "required_rows": {"ids": ids, "expected_rows": expected_rows}}
    revision = {"width": 30, "height": 40, "content_revision": "b" * 64}
    receipt = {**frame, **revision, "status": "done", "format": "png", "sha256": "a" * 64,
               "url": "/api/view?filename=menu.png&subfolder=comfyart&type=input"}
    swapped = [{**cell, "y": 15 - cell["y"]} if cell["x"] else cell for cell in cells]
    other_frame = [{**cell, "frame": "shape:other-menu"} for cell in cells]
    exports = []

    async def submit(action, fields, *_, **kwargs):
        if action == "get_canvas" and "export_revisions_for" in fields:
            assert fields["export_revisions_for"] == [frame["id"]]
            return {"export_revisions": revisions}
        if action == "get_canvas":
            assert fields["ids"] == ids
            return {"page": "page:test", "shapes": shapes}
        assert action == "export_artboard"
        assert "required_rows" not in fields
        assert fields["_row_text_ids"] == ids
        exports.append(fields)
        return reply

    monkeypatch.setattr(canvas, "submit_command", submit)
    monkeypatch.setattr(canvas, "verified_artboard_png", lambda *args: None)
    export = canvas.TOOLS["export_artboard"]["handler"]
    reply = receipt
    current = {frame["id"]: revision}
    for shapes, revisions in ((swapped, current), (other_frame, current), (cells, {})):
        with pytest.raises(ValueError):
            await export(request)
        assert not exports

    shapes, revisions = cells, current
    reply = {**receipt, "content_revision": "c" * 64}
    with pytest.raises(ValueError):
        await export(request)
    assert exports
    reply = receipt
    read = canvas.TOOLS["get_canvas"]["handler"]
    row_args = request["required_rows"]
    clean_export = await export(request)
    assert clean_export["rows_checked"] == len(expected_rows)
    assert "text_box_overlaps" not in clean_export
    assert "text_box_overlap_count" not in clean_export
    clean_read = await read(row_args)
    assert "text_box_overlaps" not in clean_read
    assert "text_box_overlap_count" not in clean_read

    ordered_request = {**request, "required_rows": {**row_args, "match_row_order": True}}
    shapes = [{**cell, "y": 15 - cell["y"]} for cell in cells]
    assert (await export(request))["rows_checked"] == len(expected_rows)
    exports.clear()
    with pytest.raises(ValueError):
        await export(ordered_request)
    with pytest.raises(ValueError, match="match_row_order"):
        await export({**request, "required_rows": {**row_args, "match_row_order": "true"}})
    assert not exports
    shapes = cells
    ordered_export = await export(ordered_request)
    assert ordered_export["rows_checked"] == len(expected_rows)
    assert ordered_export["match_row_order"] is True

    assert "text_box_overflows" not in clean_export
    shapes = [{**cells[0], "width": 16}, *cells[1:-1],
              {**cells[-1], "x": 19, "text_box_overflow": {"right": 3}}]
    checked, exported = await read(row_args), await export(request)
    assert checked["rows_match"] is True
    assert exported["rows_checked"] == len(expected_rows)
    for result in (checked, exported):
        assert result["text_box_overlaps"] == [ids[:2]]
        assert result["text_box_overlap_count"] == 1
        assert result["text_box_overflow_count"] == 1
        assert result["text_box_overflows"] == [{"id": ids[-1], "right": 3}]


async def test_required_text_requires_complete_ordered_coverage(monkeypatch):
    args = {"ids": ["shape:a", "shape:b"], "required_text": ["5 m", "支持连拍"]}
    page = {"page": "page:1"}
    rows = [
        {"frame": "shape:a", "exact": [1, 1], "partial": [0, 0]},
        {"frame": "shape:b", "exact": [0, 0], "partial": [1, 1]},
    ]
    receipt = {**page, "required_text": args["required_text"], "text_coverage": rows}
    reply = receipt

    async def submit(action, fields, *_, **kwargs):
        assert action == "get_canvas" and fields in (args, {**args, **page})
        return reply

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    assert await read(args) == receipt
    assert await read({**args, **page}) == receipt
    for terms in ([], ["5 m", "5 m"], [""], [True], ["😀" * 65], [str(i) for i in range(13)]):
        with pytest.raises(ValueError):
            await read({**args, "required_text": terms})
    with pytest.raises(ValueError):
        await read({**args, "find_text": "5 m"})
    for reply in ({**page, "shapes": [{"id": "shape:a", "type": "frame"}]},
                  {**receipt, "truncated": True},
                  {**receipt, "required_text": args["required_text"][::-1]},
                  *({**receipt, "text_coverage": bad} for bad in (rows[:1], rows[::-1])),
                  *({**receipt, "text_coverage": [{**rows[0], "exact": counts}, rows[1]]}
                    for counts in ([1], [-1, 1], [True, 1]))):
        with pytest.raises(ValueError):
            await read(args)


async def test_required_text_preview_needs_exact_sizes(monkeypatch):
    args = {"ids": ["shape:a"], "required_text": ["Pass", "6+"], "preview_width": 180}
    row = {"frame": "shape:a", "exact": [2, 0], "partial": [0, 1], "font_px": [5.5, None]}
    receipt = {"page": "page:1", "preview_width": 180, "required_text": args["required_text"], "text_coverage": [row]}
    reply = receipt

    async def submit(action, fields, *_, **kwargs):
        assert action == "get_canvas" and fields == args
        return reply

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    assert await read(args) == receipt
    for reply in ({**receipt, "preview_width": 181},
                  *({**receipt, "text_coverage": [{**row, "font_px": sizes}]}
                    for sizes in (None, [5.5], [True, None], [0, None], [None, None], [5.5, 10]))):
        with pytest.raises(ValueError):
            await read(args)


async def test_text_filter_needs_matching_editor_confirmation(monkeypatch):
    async def submit(action, fields, *_, **kwargs):
        assert fields.get("exclude_hidden") is True
        return reply

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    ids = ["shape:a"]
    for query, rows in [({"find_text": "A"}, {"text_hits": [{"frame": ids[0], "ids": []}]}),
                        ({"required_text": ["A"]}, {"required_text": ["A"], "text_coverage": [
                            {"frame": ids[0], "exact": [0], "partial": [0]}]})]:
        args = {"ids": ids, **query, "exclude_hidden": True}
        reply = {"page": "page:1", **rows}
        with pytest.raises(ValueError, match="filter unconfirmed"):
            await read(args)
        reply["exclude_hidden"] = True
        assert await read(args) == reply
        with pytest.raises(ValueError, match="boolean exclude_hidden"):
            await read({**args, "exclude_hidden": 1})


async def test_series_copy_cues_rank_whole_labels_and_count_mentions_per_frame(monkeypatch):
    args = {"ids": ["shape:a", "shape:b", "shape:c"], "preview_width": 240,
            "required_text": ["系列", "春日", "春", "特刊", "盛夏"]}
    rows = [
        {"exact": [1, 2, 1, 1, 0], "partial": [0, 0, 2, 0, 0], "font_px": [36, 20, 48, 36, None]},
        {"exact": [1, 0, 0, 1, 1], "partial": [0, 0, 1, 0, 0], "font_px": [10, None, None, 20, 16]},
        {"exact": [1, 0, 0, 1, 1], "partial": [0, 0, 1, 0, 0], "font_px": [40, None, None, 20, 16]},
    ]

    async def submit(action, fields, *_, **kwargs):
        return {"page": "page:1", "required_text": fields["required_text"], "preview_width": 240,
                "text_coverage": [dict(row, frame=f) for row, f in zip(rows, fields["ids"])]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    coverage = (await read(args))["text_coverage"]
    assert [r["only_here"] for r in coverage] == [[1], [], []]
    assert [r["also_elsewhere"] for r in coverage] == [[2, 0, 3], [3, 4, 0], [0, 3, 4]]
    rows[2]["font_px"][4] = False
    with pytest.raises(ValueError, match="Text coverage unavailable"):
        await read(args)


async def test_find_text_preview_width_requires_complete_font_receipt(monkeypatch):
    search = {"ids": ["shape:f", "shape:g"], "find_text": "20:00"}
    hits = [{"frame": "shape:f", "ids": ["shape:a"], "font_px": {"shape:a": 6.5}},
            {"frame": "shape:g", "ids": [], "font_px": {}}]
    calls = []
    reply = {"page": "page:1", "preview_width": 320, "text_hits": hits}

    async def submit(action, fields, *_, **kwargs):
        calls.append((action, fields))
        return reply

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    for width in (True, 63, 513, 320.5, "320"):
        with pytest.raises(ValueError):
            await read({**search, "preview_width": width})
    with pytest.raises(ValueError):
        await read({"ids": search["ids"], "preview_width": 320})
    assert calls == []
    for width in (64, 512, 320):
        args = {**search, "preview_width": width}
        reply = {**reply, "preview_width": width}
        assert await read(args) == reply
        assert calls[-1] == ("get_canvas", args)
    reply = {"page": "page:1", "text_hits": hits}
    with pytest.raises(ValueError):
        await read(args)
    for font_px in ({}, {"shape:a": 0}, {"shape:a": -1}):
        reply = {**reply, "preview_width": 320, "text_hits": [{**hits[0], "font_px": font_px}, hits[1]]}
        with pytest.raises(ValueError):
            await read(args)


def test_preview_edge_belongs_to_a_hit_and_has_a_finite_signed_gap():
    edge = {"id": "shape:label", "side": "top", "gap_px": -1.25}
    hit = {"frame": "shape:f", "ids": ["shape:label"], "font_px": {"shape:label": 12}, "nearest_edge": edge}
    data = {"preview_width": 240, "text_hits": [hit]}
    assert canvas._confirmed_font_sizes(240, data)
    for gaps in ({"shape:label": 0}, {"shape:label": 2.75}):
        hit["single_line_shortfall_px"] = gaps
        assert canvas._confirmed_font_sizes(240, data)
    for bad in ({}, {"shape:other": 1}, {"shape:label": False}, {"shape:label": -1}, {"shape:label": float("inf")}):
        hit["single_line_shortfall_px"] = bad
        assert not canvas._confirmed_font_sizes(240, data)
    del hit["single_line_shortfall_px"]
    for patch in ({"id": "shape:other"}, {"side": "x"}, {"gap_px": True}, {"gap_px": float("nan")}, {"text": "x"}):
        hit["nearest_edge"] = {**edge, **patch}
        assert not canvas._confirmed_font_sizes(240, data)


async def test_find_skill_image_requires_complete_matching_source_receipt(monkeypatch):
    ref = {"id": "duo", "path": "a/cover.png"}
    args = {"ids": ["shape:a", "shape:b"], "find_skill_image": ref}
    hits = [{"frame": frame, "ids": []} for frame in args["ids"]]
    reply = {"page": "page:1", "image_hits": hits, "skill_image": ref}

    async def submit(action, fields, *_, **kwargs):
        assert fields == args
        return reply

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    assert await read(args) == reply
    for invalid in ({"image_hits": hits[:1]}, {"image_hits": hits[::-1]}, {"truncated": True},
                    {"skill_image": {**ref, "path": "b/cover.png"}}, {"image_hits": None}):
        reply = {"page": "page:1", "image_hits": hits, "skill_image": ref, **invalid}
        with pytest.raises(ValueError, match="search unavailable"):
            await read(args)
    with pytest.raises(ValueError, match="find_skill_image"):
        await read({**args, "offset": 0})


async def test_vertical_records_bind_labels_to_the_values_below_them(monkeypatch):
    cells = [{"id": f"shape:{i}", "type": "ca-text", "name": name, "frame": "shape:poster",
              "x": x, "y": y, "width": width, "height": 20}
             for i, (name, x, y, width) in enumerate([
                 ("Doors", 15, 10, 50), ("19:15", 0, 40, 80),
                 ("Show", 138, 10, 44), ("20:00", 120, 40, 80)])]
    ids = [c["id"] for c in reversed(cells)]

    async def submit(action, args, *_, **kwargs):
        assert action == "get_canvas" and args == {"ids": ids}
        return {"page": "page:1", "shapes": cells}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    request = {"ids": ids, "expected_rows": [["Doors", "19:15"], ["Show", "20:00"]]}
    assert not (await read(request))["rows_match"]
    request["row_direction"] = "vertical"
    assert (await read(request))["matching_rows"] == 2
    cells[1]["x"], cells[3]["x"] = cells[3]["x"], cells[1]["x"]
    swapped = await read(request)
    assert swapped["rows_match"] is False and swapped["matching_rows"] == 0
    assert [c["text"] for c in swapped["row_differences"][0]["target"]] == ["Doors", "20:00"]
    with pytest.raises(ValueError, match="row_direction"):
        await read({**request, "row_direction": "auto"})


async def test_edge_aligned_columns_bind_conditions_across_widths(monkeypatch):
    rows = [["A", "80°C", "90 seconds"], ["B", "95°C", "3 minutes"]]
    cells = {}
    for frame in ("left", "right"):
        for i, row in enumerate(rows):
            for j, (name, width) in enumerate(zip(row, (15, 68, 140))):
                sid = f"shape:{frame}{i}{j}"
                x = 200 * i + (150 - width if frame == "right" else 0) + j % 2
                cells[sid] = {"id": sid, "type": "ca-text", "name": name, "frame": f"shape:{frame}",
                              "x": x, "y": j * 30, "width": width, "height": 20}

    async def submit(action, args, *_, **kwargs):
        assert action == "get_canvas" and set(args) == {"ids"}
        return {"page": "page:1", "shapes": [cells[sid] for sid in reversed(args["ids"])]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    target = {"ids": list(cells)[6:], "row_direction": "vertical_right"}
    request = {**target, "compare_rows_to": list(cells)[:6], "source_row_direction": "vertical_left"}
    assert (await read(request))["matching_rows"] == 2
    assert (await read({**target, "expected_rows": rows}))["rows_match"]
    cells["shape:right01"]["name"], cells["shape:right11"]["name"] = "95°C", "80°C"
    diff = await read(request)
    assert not diff["rows_match"] and diff["matching_rows"] == 0
    assert [c["text"] for c in diff["row_differences"][0]["target"]] == ["A", "95°C", "90 seconds"]


async def test_compare_rows_across_reflow(monkeypatch):
    cells = [{"id": f"shape:{frame}{i}", "type": "ca-text", "name": name, "frame": f"shape:{frame}",
              "x": x * 120, "y": y * 50, "width": 80, "height": 20}
             for frame in ("list", "stacks")
             for i, name in enumerate(("East", "08:30", "West", "09:00"))
             for x, y in [(i % 2, i // 2) if frame == "list" else divmod(i, 2)]]
    ids = [c["id"] for c in cells]

    async def submit(action, args, *_, **kwargs):
        assert action == "get_canvas" and args in ({"ids": ids}, {"ids": ids[4:] + ids[:4]})
        return {"page": "page:1", "shapes": cells[::-1]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    request = {"ids": ids[:4], "compare_rows_to": ids[4:], "source_row_direction": "vertical"}
    assert (await read(request))["matching_rows"] == 2
    reverse = {"ids": ids[4:], "compare_rows_to": ids[:4], "row_direction": "vertical",
               "source_row_direction": "horizontal"}
    assert (await read(reverse))["rows_match"]
    cells[1]["name"], cells[3]["name"] = cells[3]["name"], cells[1]["name"]
    diff = await read(request)
    assert diff["matching_rows"] == 0 and diff["source_row_direction"] == "vertical"
    assert diff["row_differences"][0]["target"][1] == {"id": ids[1], "text": "09:00"}
    with pytest.raises(ValueError, match="source_row_direction"):
        await read({"text_rows": True, "ids": ids[:4], "source_row_direction": "vertical"})


async def test_text_rows_keep_label_unit_and_price_together(monkeypatch):
    from ComfyArt.bot.local_llm import cap_tool_result

    cell = {"type": "ca-text", "frame": "shape:f", "width": 70, "height": 24}
    shapes = [{**cell, "id": f"shape:{i}", "name": name, "x": x, "y": y}
              for i, (name, x, y) in enumerate([
                  ("£18", 230, 80), ("£12", 230, 19), ("90 g", 140, 20),
                  ("90 ml", 140, 81), ("Oil", 30, 78), ("Salt", 30, 21)])]
    ids = [s["id"] for s in shapes]
    args = {"ids": ids[::-1], "text_rows": True}

    async def submit(action, fields, *_, **kwargs):
        assert action == "get_canvas" and fields == {"ids": ids[::-1]}
        return {"page": "page:test", "shapes": shapes}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    result = await read(args)
    rows = result["text_rows"]
    assert [[c["text"] for c in row] for row in rows] == [["Salt", "90 g", "£12"], ["Oil", "90 ml", "£18"]]
    assert rows[1][-1] == {"id": ids[0], "text": "£18", "x": 230, "y": 80}
    assert json.loads(cap_tool_result(json.dumps(result), "get_canvas", args, "en")) == result
    with monkeypatch.context() as budget:
        budget.setattr("ComfyArt.bot._cli_common.TOOL_RESULT_CAP", 100)
        with pytest.raises(ValueError, match="fewer complete rows"):
            await read(args)
    for change in ({"frame": "shape:g"}, {"id": ids[0]}, {"text_truncated": True}, {"name": "A\nB"}):
        shapes[-1] = {**cell, "id": ids[-1], "name": "Salt", "x": 30, "y": 21, **change}
        with pytest.raises(ValueError):
            await read(args)
    with pytest.raises(ValueError, match="distinct"):
        await read({**args, "offset": 0})


async def test_compare_rows_checks_cells_by_label_across_frames(monkeypatch):
    shapes = []
    for frame, rows in (("wide", [("A", "90 g", "£12"), ("B", "90 ml", "£18")]),
                        ("narrow", [("B", "90 ml", "£18"), ("A", "90 g", "£12")])):
        for i, row in enumerate(rows):
            for j, text in enumerate(row):
                shapes.append({"id": f"shape:{len(shapes)}", "type": "ca-text", "frame": f"shape:{frame}",
                               "name": text, "x": j * 80, "y": i * 40, "width": 70, "height": 24})
    ids = [s["id"] for s in shapes]
    args = {"compare_rows_to": ids[:6], "ids": ids[6:]}

    async def submit(action, fields, *_, **kwargs):
        assert fields == {"ids": ids}
        return {"page": "page:test", "shapes": shapes[::-1]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    assert (await read(args))["rows_match"]
    ordered = await read({**args, "match_row_order": True})
    assert ordered["rows_match"] is False and ordered["matching_rows"] == 0
    assert [
        ([cell["id"] for cell in diff["source"]], [cell["id"] for cell in diff["target"]])
        for diff in ordered["row_differences"]
    ] == [(ids[:3], ids[6:9]), (ids[3:6], ids[9:])]
    shapes[8]["name"], shapes[11]["name"] = "£12", "£18"
    shapes[7]["name"] = "90 cl"
    result = await read(args)
    assert not result["rows_match"] and result["matching_rows"] == 0
    a, b = result["row_differences"]
    assert a["target"][-1] == {"id": ids[11], "text": "£18"}
    assert b["target"][1] == {"id": ids[7], "text": "90 cl"}
    shapes[9]["name"] = "B"
    with pytest.raises(ValueError, match="unique"):
        await read(args)


async def test_variant_prices_follow_both_label_and_size(monkeypatch):
    brief = [["A", "S", "10"], ["A", "L", "18"]]
    rows = brief + [["A", "L", "10"], ["A", "S", "18"]]
    cells = [{"id": f"shape:{i}-{j}", "type": "ca-text", "frame": f"shape:{i // 2}",
              "name": text, "x": j * 80, "y": i * 40, "width": 70, "height": 24}
             for i, row in enumerate(rows) for j, text in enumerate(row)]
    ids = [cell["id"] for cell in cells]

    async def submit(action, fields, *_, **kwargs):
        assert fields in ({"ids": ids}, {"ids": ids[6:]})
        return {"page": "page:test", "shapes": [c for c in reversed(cells) if c["id"] in fields["ids"]]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    for ref in ({"expected_rows": brief}, {"compare_rows_to": ids[:6]}):
        args = {"ids": ids[6:], **ref}
        for ordered in (False, True):
            with pytest.raises(ValueError, match="unique"):
                await read({**args, "match_row_order": ordered})
        args["row_key_columns"] = 2
        result = await read(args)
        assert result["row_key_columns"] == 2 and not result["rows_match"]
        assert [(d["source"][1]["text"], d["target"][2]["id"]) for d in result["row_differences"]] == [
            ("S", ids[11]), ("L", ids[8])]
        cells[8]["name"], cells[11]["name"] = "18", "10"
        assert (await read(args))["matching_rows"] == 2
        cells[8]["name"], cells[11]["name"] = "10", "18"


async def test_missing_values_keep_the_target_labels_for_repair(monkeypatch):
    brief = [["East", "00:45"], ["West", "23:40"]]
    target = [{"id": f"shape:{i}", "type": "ca-text", "frame": "shape:card", "name": text,
               "x": i % 2 * 100, "y": i // 2 * 48, "width": 80, "height": 24}
              for i, text in enumerate(["East", "00:45", "West"])]

    async def submit(action, fields, *_, **kwargs):
        return {"page": "page:test", "shapes": [c for c in target if c["id"] in fields["ids"]]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    for start in (0, 2):
        result = await read({"ids": [c["id"] for c in target[start:]], "expected_rows": brief[start // 2:]})
        assert not result["rows_match"] and result["matching_rows"] == (1 if start == 0 else 0)
        diff, = result["row_differences"]
        assert diff == {"source": [{"text": "West"}, {"text": "23:40"}],
                        "target": [{"id": "shape:2", "text": "West"}]}


async def test_check_rows_against_brief_without_copying_errors_from_another_frame(monkeypatch):
    cells = [{"id": f"shape:{i}", "frame": "shape:f", "type": "ca-text", "name": text,
              "x": (i % 2) * 100, "y": (i // 2) * 50, "width": 90, "height": 32}
             for i, text in enumerate(["Balcony", "£18", "Floor", "£24"])]
    ids = [c["id"] for c in cells]

    async def submit(action, fields, *_, **kwargs):
        assert fields in ({"ids": ids}, {"ids": ids[2:]})
        return {"page": "page:test", "shapes": [cell for cell in reversed(cells) if cell["id"] in fields["ids"]]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    args = {"ids": ids, "expected_rows": [["Floor", "£24"], ["Balcony", "from £18"]]}
    result = await read(args)
    assert not result["rows_match"] and result["matching_rows"] == 1
    diff, = result["row_differences"]
    assert diff["source"][1] == {"text": "from £18"}
    assert diff["target"][1] == {"id": ids[1], "text": "£18"}
    cells[1]["name"] = "from £18"
    assert (await read(args))["rows_match"]
    ordered = await read({**args, "match_row_order": True})
    assert ordered["rows_match"] is False and ordered["matching_rows"] == 0
    assert ordered["row_differences"][0] == {
        "source": [{"text": "Floor"}, {"text": "£24"}],
        "target": [{"id": ids[0], "text": "Balcony"}, {"id": ids[1], "text": "from £18"}],
    }
    ordered = await read({**args, "ids": ids[2:], "match_row_order": True})
    assert ordered["rows_match"] is False and ordered["matching_rows"] == 1
    assert ordered["row_differences"] == [
        {"source": [{"text": "Balcony"}, {"text": "from £18"}], "target": []},
    ]
    for invalid in ([], [["Floor"]], [["Floor", 24]], [["Floor", "£24"]] * 2):
        with pytest.raises(ValueError):
            await read({**args, "expected_rows": invalid})


async def test_skill_csv_reassembles_quoted_fields_and_checks_the_second_read(monkeypatch):
    import hashlib

    ref = {"id": "press", "path": "ink.csv", "has_header": True}
    a, b = 'Stock,Tone\r\n"纸🍋,', ' smooth",Ochre\r\n'
    split, size = len(a) + 1, len(a + b) + 1
    calls = []
    change = False

    async def read(args):
        offset = args["offset"]
        calls.append(offset)
        tail = b.replace("Ochre", "Azure") if change and len(calls) > 2 else b
        return {**ref, "offset": offset, "total_chars": size, "content": tail if offset else a,
                "has_more": not offset, "next_offset": None if offset else split}

    monkeypatch.setitem(canvas.TOOLS["skill"], "handler", read)
    rows, digest = await canvas._skill_csv_rows(ref, 1)
    assert calls == [0, split, 0, split]
    assert rows[("纸🍋, smooth",)][1]["text"] == "Ochre"
    assert digest == hashlib.sha256((a + b).encode()).hexdigest()

    calls.clear()
    change = True
    with pytest.raises(ValueError, match="changed"):
        await canvas._skill_csv_rows(ref, 1)


async def test_check_rows_against_installed_csv(monkeypatch):
    content = 'Item,Size,Price\r\n"Tea, 🍋",90 ml,from £18\r\n"Tea, 🍋",180 ml,£24\r\n'
    ref = {"id": "kit", "path": "references/menu.csv", "has_header": True}
    page = {"id": ref["id"], "path": ref["path"], "content": content, "offset": 0,
            "total_chars": len(content.encode("utf-16-le")) // 2, "next_offset": None, "has_more": False}
    cells = [{"id": f"shape:{i}", "frame": "shape:f", "type": "ca-text", "name": value,
              "x": i % 3 * 100, "y": i // 3 * 50, "width": 90, "height": 24}
             for i, value in enumerate(["Tea, 🍋", "180 ml", "£24", "Tea, 🍋", "90 ml", "£18"])]
    args = {"ids": [cell["id"] for cell in cells], "expected_csv": ref, "row_key_columns": 2}
    calls = []
    response = page

    async def submit(action, fields, *_, **kwargs):
        calls.append(action)
        if action == "skill":
            assert fields == {"action": "read", "id": ref["id"], "path": ref["path"], "offset": 0, "limit": 3000}
            return response
        assert action == "get_canvas" and fields == {"ids": args["ids"]}
        return {"page": "page:test", "shapes": cells[::-1]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    result = await read(args)
    assert calls == ["skill", "get_canvas"]
    assert not result["rows_match"] and result["matching_rows"] == 1 and result["row_key_columns"] == 2
    diff, = result["row_differences"]
    assert diff == {"source": [{"text": cell} for cell in ("Tea, 🍋", "90 ml", "from £18")],
                    "target": [{"id": cell["id"], "text": cell["name"]} for cell in cells[3:]]}
    cells[-1]["name"] = "from £18"
    result = await read(args)
    assert result["rows_match"] and result["matching_rows"] == 2 and not result.get("row_differences")
    ordered = await read({**args, "match_row_order": True})
    assert ordered["rows_match"] is False and ordered["matching_rows"] == 0
    assert [(diff["source"][1]["text"], diff["target"][1]["text"]) for diff in ordered["row_differences"]] == [
        ("90 ml", "180 ml"), ("180 ml", "90 ml"),
    ]
    for invalid in ({"id": "other"}, {"path": "menu.csv"}, {"total_chars": len(content)},
                    {"offset": 1}, {"next_offset": 10}, {"has_more": True}):
        response = {**page, **invalid}
        calls.clear()
        with pytest.raises(ValueError):
            await read(args)
        assert calls == ["skill"]
    for malformed in ('A,B\nX,Y,Z', 'A,B\nX,"Y', 'A,B\n', 'A,B\nX,Y\nX,Z'):
        response = {**page, "content": malformed, "total_chars": len(malformed)}
        calls.clear()
        with pytest.raises(ValueError):
            await read({**args, "row_key_columns": 1})
        assert calls == ["skill"]
    for invalid in ({"expected_csv": {**ref, "has_header": "true"}}, {"text_rows": True},
                    {"expected_csv": {**ref, "path": "../menu.csv"}},
                    {"expected_rows": [["Tea, 🍋", "90 ml", "from £18"]]}, {"compare_rows_to": args["ids"]}):
        calls.clear()
        with pytest.raises(ValueError):
            await read({**args, **invalid})
        assert not calls


async def test_long_row_review_preserves_pairs_and_rejects_edits_between_pages(monkeypatch):
    from ComfyArt.api.mcp import _payload_to_content
    from ComfyArt.bot._cli_common import TOOL_RESULT_CAP

    brief = [[f"Stop {i}", "Weekends only " * 9] for i in range(18)]
    cells = [{"id": f"shape:{i}-{j}", "type": "ca-text", "frame": "shape:f",
              "name": text, "x": j * 100, "y": i * 40, "width": 110, "height": 24}
             for i, (label, _) in enumerate(brief) for j, text in enumerate([label, "Weekdays only " * 9])]
    args = {"ids": [c["id"] for c in cells], "expected_rows": brief}

    async def submit(action, fields, *_, **kwargs):
        assert fields == {"ids": args["ids"]}
        return {"page": "page:test", "shapes": cells[::-1]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    page = await read(args)
    cursor = page["next_row_cursor"]
    seen = []
    first_overlaps = set()
    while True:
        assert len(_payload_to_content(page, compact=True)[0]["text"]) <= TOOL_RESULT_CAP
        assert not page["rows_match"] and page["row_differences"]
        assert page["text_box_overlap_count"] == 18
        overlaps = page.get("text_box_overlaps", [])
        assert len(overlaps) <= 8
        if overlaps:
            target_ids = {cell["id"] for row in page["row_differences"] for cell in row["target"]}
            assert target_ids.intersection(overlaps[0])
            first_overlaps.add(tuple(overlaps[0]))
        seen.extend(row["target"][1]["id"] for row in page["row_differences"])
        assert len(seen) <= len(brief)
        if "next_row_cursor" not in page:
            break
        page = await read({**args, "row_cursor": page["next_row_cursor"]})
    assert seen == args["ids"][1::2]
    assert len(first_overlaps) >= 2
    # A frame resize can change clipping without moving the selected cells.
    cells[-1]["text_box_overflow"] = {"right": 4}
    clipped = await read(args)
    cells[-1]["text_box_overflow"] = {"right": 9}
    with pytest.raises(ValueError, match="restart"):
        await read({**args, "row_cursor": clipped["next_row_cursor"]})
    del cells[-1]["text_box_overflow"]
    cells[0]["width"] = 90
    with pytest.raises(ValueError, match="restart"):
        await read({**args, "row_cursor": cursor})
    cells[0]["width"] = 110
    cells[1]["name"] = brief[0][1]
    with pytest.raises(ValueError, match="restart"):
        await read({**args, "row_cursor": cursor})


async def test_get_canvas_reports_only_same_frame_text_box_overlaps(monkeypatch):
    first = {"id": "shape:a", "type": "ca-text", "name": "Title", "frame": "shape:f",
             "x": 10, "y": 20, "width": 100, "height": 40}
    shapes = [first, {**first, "id": "shape:b", "name": "Product", "y": 55}]
    scene = {"page": "page:1", "shapes": shapes}

    async def submit(*args, **kwargs):
        return dict(scene)

    monkeypatch.setattr(canvas, "submit_command", submit)
    get_canvas = canvas.TOOLS["get_canvas"]["handler"]
    assert await get_canvas({}) == {**scene, "text_box_overlaps": [["shape:a", "shape:b"]]}
    for change in ({"frame": "shape:g"}, {"x": 110}, {"y": 60}, {"height": 1},
                   {"name": " "}, {"type": "geo"}, {"frame": None}):
        shapes[1] = {**first, "id": "shape:b", **change}
        assert await get_canvas({}) == scene
    shapes[:] = [{**first, "id": f"shape:{i}"} for i in range(6)]
    assert len((await get_canvas({}))["text_box_overlaps"]) == 8
    scene.clear()
    scene.update(export_revisions={}, shapes=shapes)
    assert await get_canvas({"export_revisions_for": ["shape:f"]}) == scene


def test_canvas_pagination_keeps_only_visible_overlap_hints_without_displacing_shapes():
    from ComfyArt.bot.local_llm import TOOL_RESULT_CAP, cap_tool_result

    shapes = [{"id": sid, "name": "x" * (TOOL_RESULT_CAP // 3)} for sid in ("shape:a", "shape:b", "shape:c")]
    scene = {"page": "page:1", "shapes": shapes,
             "text_box_overlaps": [["shape:a", "shape:c"], ["shape:a", "shape:b"]]}

    def read():
        result = cap_tool_result(json.dumps(scene), "get_canvas", {"offset": 6}, "en")
        assert len(result) <= TOOL_RESULT_CAP
        return json.loads(result)

    page = read()
    assert page["shapes"] == shapes[:2] and page["next_offset"] == 8
    assert page["text_box_overlaps"] == [["shape:a", "shape:b"]]

    # Fill the page exactly with the same two records. Hints must yield to layers.
    del page["text_box_overlaps"]
    shapes[1]["name"] += "x" * (TOOL_RESULT_CAP - len(json.dumps(page, separators=(",", ":"))))
    page = read()
    assert page["shapes"] == shapes[:2] and page["next_offset"] == 8
    assert "text_box_overlaps" not in page


# --- vectorize_image ---------------------------------------------------------------------------------

async def test_vectorize_image_happy(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "vectorize_image", {"id": "shape:img1"})
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:svg1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "vectorize_image"
    assert commands[0]["args"] == {"id": "shape:img1"}
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:svg1"}


async def test_vectorize_image_error_not_an_image(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "vectorize_image", {"id": "shape:txt1"})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "shape:txt1 is not an image"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "not an image" in _text(data)


# --- place_design ------------------------------------------------------------------------------------

async def test_place_design_happy(bot_client):
    await _open(bot_client)
    args = {"id": "shape:mock1", "design": "shape:logo", "x": 0.5, "y": 0.4, "scale": 0.6}
    call = await _call(bot_client, "place_design", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"updated": "shape:mock1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "place_design"
    assert commands[0]["args"]["id"] == "shape:mock1"
    assert commands[0]["args"]["design"] == "shape:logo"
    assert data["result"]["isError"] is False
    assert _payload(data) == {"updated": "shape:mock1"}


async def test_place_design_error_not_a_mockup(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "place_design", {"id": "shape:img1"})
    await _answer_commands(
        bot_client,
        lambda c: {"ok": False, "error": "shape:img1 is not a mockup — make one with create_mockup"},
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "not a mockup" in _text(data)


# --- place_html --------------------------------------------------------------------------------------

async def test_place_html_confirms_embedded_skill_images(monkeypatch):
    ref = {"id": "prints", "path": "cover.png"}
    args = {"html": '<head></head><img data-skill-image="1" alt="Cover">', "skill_images": [ref]}
    replies = iter([True, 0, 1])

    async def submit(action, fields, *_, **kwargs):
        assert action == "place_html" and fields == args
        return {"id": "shape:page", "embedded_images": next(replies)}

    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    for bad in ([], [ref] * 13, [{"path": "cover.png"}], [dict(ref, url="external")]):
        with pytest.raises(ValueError, match="skill_images"):
            await place(dict(args, skill_images=bad))
    for _ in range(2):
        result = await place(args)
        assert result["id"] == "shape:page" and "images_unverified" in result and "embedded_images" not in result
    assert await place(args) == {"id": "shape:page", "embedded_images": 1}


async def test_place_html_checks_image_roles_before_claiming_a_match(monkeypatch):
    wide = {"id": "atlas", "path": "wide.png", "element_id": "wide"}
    narrow = {"id": "atlas", "path": "mobile.png", "element_id": "mobile"}
    html = '<head></head><img id="mobile" data-skill-image="2" alt=""><img id="wide" data-skill-image="1" alt="">'
    args = {"html": html, "skill_images": [wide, narrow]}
    replies = iter([{}, {"image_ids_checked": 1}, {"image_ids_checked": True}])

    async def submit(action, fields, *_, **kwargs):
        assert action == "place_html" and fields == args
        return {"id": "shape:station", "embedded_images": 2, **next(replies)}

    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    for bad in ({"id": "atlas", "path": "mobile.png"}, wide, dict(narrow, element_id="two words")):
        with pytest.raises(ValueError, match="element_id"):
            await place(dict(args, skill_images=[wide, bad]))
    for _ in range(2):
        result = await place(args)
        assert result["id"] == "shape:station" and "images_unverified" in result and "image_ids_checked" not in result
    assert await place(args) == {"id": "shape:station", "embedded_images": 2, "image_ids_checked": True}


async def test_place_html_happy(bot_client):
    await _open(bot_client)
    html = """<!doctype html><a data-nav href="#intro">Read</a><h1 id="intro">Hi</h1>
    <script>const link = document.querySelector('a[data-nav]'); link.onclick = () => document.title = link.hash</script>"""
    call = await _call(bot_client, "place_html", {"html": html, "name": "Landing", "width": 800, "height": 600})
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:html1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "place_html"
    assert commands[0]["args"]["html"] == html
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:html1"}


async def test_place_html_keeps_legacy_id_when_navigation_unverified(monkeypatch):
    calls = []

    async def submit(action, fields, *_, **kwargs):
        calls.append(fields)
        return {"id": "shape:page"}

    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    args = {"html": "<html></html>", "check_navigation": True}
    result = await place(args)
    assert result["id"] == "shape:page" and result["navigation_unverified"]
    with pytest.raises(ValueError, match="check_navigation"):
        await place({**args, "check_navigation": "yes"})
    assert calls == [args]


async def test_place_html_validates_required_navigation_and_browser_confirmation(monkeypatch):
    required = {"nav_ids": ["wide", "small"], "target_ids": ["details"]}
    args = {"html": "<html></html>", "check_navigation": True, "required_navigation": required}
    replies = iter([{"id": "shape:page", "checked_links": 2},
                    {"id": "shape:page", "checked_links": 2, "navigation_checked": True},
                    {"id": "shape:page", "navigation_style_review": True, "action_style_review": True}])
    calls = []

    async def submit(action, fields, *_, **kwargs):
        calls.append(fields)
        return next(replies)

    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    with pytest.raises(ValueError):
        await place({**args, "check_navigation": False})
    for key in required:
        for invalid in ([], ["wide", "wide"], [""], ["has space"], [1], "wide", list(map(str, range(13)))):
            with pytest.raises(ValueError):
                await place({**args, "required_navigation": {**required, key: invalid}})
    assert calls == []
    legacy = await place(args)
    assert legacy["id"] == "shape:page" and legacy["navigation_unverified"]
    verified = await place(args)
    assert verified["checked_links"] == 2 and verified["navigation_checked"] is True
    assert calls == [args, args]
    review = await place({**args, "required_actions": [{"id": "join", "href": "https://example.org/join"}]})
    assert review["id"] == "shape:page" and "Inline styles" in review["navigation_unverified"]
    assert review["actions_unverified"] == {"check": "link and label styles: display, visibility, pointer-events, opacity, content-visibility"}
    assert "checked_links" not in review and "checked_actions" not in review


async def test_place_html_requires_link_confirmation_when_mapping_menus(monkeypatch):
    menu = {"nav_ids": ["wide", "small"], "target_ids": ["dates", "tickets"],
            "link_ids": [["day", "buy"], ["dayM", "buyM"]]}
    args = {"html": "<html></html>", "check_navigation": True, "required_navigation": menu}
    confirmations = iter([{}, {"link_ids_checked": True}])

    async def submit(action, fields, *_, **kwargs):
        assert fields["required_navigation"] == menu
        return {"id": "shape:p", "checked_links": 4, "navigation_checked": True, **next(confirmations)}

    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    for invalid in ([["a", "b"]], [["a"], ["b"]], [["a", "b"], ["c", "b"]]):
        with pytest.raises(ValueError, match="link_ids"):
            await place({**args, "required_navigation": {**menu, "link_ids": invalid}})
    old = await place(args)
    assert old["id"] == "shape:p" and old["navigation_unverified"] and "navigation_checked" not in old
    assert (await place(args))["link_ids_checked"] is True


async def test_place_html_checks_each_csv_table(monkeypatch):
    import hashlib

    content = 'Name,Rate\nInk & paper,from £9'
    ref = {"id": "kit", "path": "rates.csv", "has_header": True}
    ids = ["wide", "small"]
    args = {"html": "<html></html>", "table_ids": ids, "expected_csv": ref}

    async def read(options):
        return {**ref, "content": content, "offset": 0, "total_chars": len(content),
                "has_more": False, "next_offset": None}

    replies = iter([{"csv_sha256": "untrusted"}, {"checked_tables": ids[:1], "rows_per_table": 1}, {"checked_tables": ids, "rows_per_table": 1}])

    async def submit(action, fields, *_, **kwargs):
        assert "expected_csv" not in fields
        assert fields["_table_rows"] == [hashlib.sha256('["Ink & paper","from £9"]'.encode()).hexdigest()]
        return {"id": "shape:page", **next(replies)}

    monkeypatch.setitem(canvas.TOOLS["skill"], "handler", read)
    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    for _ in range(2):
        result = await place(args)
        assert result["tables_unverified"] and "checked_tables" not in result and "csv_sha256" not in result
    assert (await place(args))["csv_sha256"] == hashlib.sha256(content.encode()).hexdigest()


async def test_place_html_requires_all_table_headers_when_requested(monkeypatch):
    import hashlib

    content = "Pass,Member,Guest\nDay,€8,€12"
    ref = {"id": "kit", "path": "rates.csv", "has_header": True}
    args = dict(html="<html></html>", table_ids=["full", "phone"], expected_csv=ref,
                check_table_header=True, _table_header="untrusted")

    async def read(options):
        return {**ref, "content": content, "offset": 0, "total_chars": len(content),
                "has_more": False, "next_offset": None}

    confirmations = iter([None, 1, True])

    async def submit(action, fields, *_, **kwargs):
        assert fields["_table_header"] == hashlib.sha256(b'["Pass","Member","Guest"]').hexdigest()
        assert len(fields["_table_rows"]) == 1 and "expected_csv" not in fields
        return dict(id="shape:page", checked_tables=fields["table_ids"], rows_per_table=1,
                    table_header_checked=next(confirmations), csv_sha256="untrusted", table_review="stale")

    monkeypatch.setitem(canvas.TOOLS["skill"], "handler", read)
    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    with pytest.raises(ValueError, match="has_header"):
        await place(dict(args, expected_csv=dict(ref, has_header=False)))
    for _ in range(2):
        result = await place(args)
        assert result["id"] == "shape:page" and result["tables_unverified"]
        assert not {"checked_tables", "csv_sha256", "table_header_checked", "table_review"}.intersection(result)
    result = await place(args)
    assert result["table_header_checked"] is True and result["rows_per_table"] == 1
    assert result["table_review"] == {"adjacent": {"row": "header", "columns": [2, 3]},
                                      "token": {"row": "header", "column": 2}}
    assert result["csv_sha256"] == hashlib.sha256(content.encode()).hexdigest()


def test_table_review_locates_short_numeric_joins_beyond_the_widest_pair():
    rows = [["Entry 1", "2nd departure", "Track", "Stop"],
            ["Express", "09:45 ", "\u200e３", "West"],
            ["Line 2", "11:05", "4", "East"]]
    review = canvas._table_review(rows, True)
    assert review["adjacent"]["row"] == "header"
    assert review["digit_pairs"] == [{"row": 1, "columns": [2, 3]}, {"row": 2, "columns": [1, 2]}]
    assert "09:45" not in str(review)


def test_table_review_picks_neighbors_and_tokens_without_echoing_copy():
    rows = [["A", "400\u00a0USD", "OK"], ["B", "双人票", "入场前 需预约"]]
    assert canvas._table_review(rows, False) == {
        "adjacent": {"row": 2, "columns": [2, 3]}, "token": {"row": 1, "column": 2},
    }


async def test_place_html_checks_copy_against_language_header(monkeypatch):
    import hashlib

    ref = {"id": "kit", "path": "labels.csv", "has_header": True}
    args = {"html": "<html></html>", "copy_languages": ["en", "zh"], "expected_csv": ref}
    content = "id,en,zh\nhours,Sat & Sun,周六及周日"

    async def read(options):
        return {**ref, "content": content, "offset": 0, "total_chars": len(content),
                "has_more": False, "next_offset": None}

    replies = iter([True, 1])

    async def submit(action, fields, *_, **kwargs):
        assert "expected_csv" not in fields
        assert fields["_copy_rows"] == [("hours", hashlib.sha256('["hours","Sat & Sun","周六及周日"]'.encode()).hexdigest())]
        return {"id": "shape:p", "checked_languages": ["en", "zh"], "checked_copy_rows": next(replies)}

    monkeypatch.setitem(canvas.TOOLS["skill"], "handler", read)
    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    for bad in ({"copy_languages": ["zh", "en"]}, {"table_ids": ["menu"]}):
        with pytest.raises(ValueError):
            await place({**args, **bad})
    placed = await place(args)
    assert placed["id"] == "shape:p" and placed["copy_unverified"] and "csv_sha256" not in placed
    assert (await place(args))["csv_sha256"] == hashlib.sha256(content.encode()).hexdigest()


async def test_place_html_reviews_price_markers_only_after_copy_check(monkeypatch):
    content = "id,en,fr\nstart,Doors 18:00,Portes 18 h\npair,$37 total,37 CAD au total\npass,USD 20,20 EUR"
    ref = {"id": "kit", "path": "prices.csv", "has_header": True}

    async def read(options):
        return {**ref, "content": content, "offset": 0, "total_chars": len(content),
                "has_more": False, "next_offset": None}

    counts = iter([2, 3])

    async def submit(action, fields, *_, **kwargs):
        assert "expected_csv" not in fields and "37 CAD" not in str(fields)
        return {"id": "shape:p", "checked_languages": ["en", "fr"], "checked_copy_rows": next(counts),
                "currency_review": {"untrusted": True}}

    monkeypatch.setitem(canvas.TOOLS["skill"], "handler", read)
    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    args = {"html": "<html></html>", "copy_languages": ["en", "fr"], "expected_csv": ref}
    assert "currency_review" not in await place(args)
    assert (await place(args))["currency_review"] == {"row_count": 2, "rows": [
        {"row": 2, "reason": "shared_symbol"}, {"row": 3, "reason": "different_markers"}]}


def test_localized_amount_review_keeps_prices_private():
    assert canvas._currency_review([
        ["tea", "EUR 7.40", "8,40 EUR"],
        ["cake", "£5.20", "5,30 £"],
        ["pair", "€07.00 / €9", "９ € / 7,0 €"],
        ["date", "EUR menu starts 2026-09-21", "EUR dès le 22 septembre"],
        ["set", "€8 and €8", "8 €"],
        ["credit", "€−0,00", "€0.00"],
    ]) == {"row_count": 3, "rows": [
        {"row": 1, "reason": "different_amounts"},
        {"row": 2, "reason": "different_amounts"},
        {"row": 5, "reason": "different_amounts"},
    ]}


def test_price_review_follows_portions_and_models_across_reordered_copy():
    assert canvas._currency_review([
        ["ok", "Water 250 mL €2 | 500 mL €3", "Eau 500 ml 3 € | 250 ml 2 €"],
        ["swap", "Water 250 mL €2 | 500 mL €3", "Eau 250 ml 3 € | 500 ml 2 €"],
        ["tea", "Tea 100 g £4 / 200 g £7", "Té 200 g £4 / 100 g £7"],
        ["ok", "Model A12 USD 10 | B24 USD 20", "Modèle B24 USD 20 | A12 USD 10"],
        ["model", "Model A12 USD 10 | B24 USD 20", "Modèle A12 USD 20 | B24 USD 10"],
        ["quotes", "A12 USD 10 / EUR 12 | B24 USD 20 / EUR 24", "A12 USD 11 / EUR 13 | B24 USD 20 / EUR 24"],
        ["fx", "USD 10 / EUR 12", "EUR 10 / USD 12"],
        ["ok", "€2 / €3 / €2", "3 € / 2 € / 2 €"],
        ["repeat", "250 mL €2 | 250 mL €3", "250 ml 3 € | 250 ml 2 €"],
        ["code", "SKU-12 GBP 12 | SKU-13 GBP 17", "SKU-12 GBP 17 | SKU-13 GBP 12"],
    ]) == {"row_count": 6, "rows": [
        {"row": 2, "reason": "different_price_pairs"},
        {"row": 3, "reason": "different_price_pairs"},
        {"row": 5, "reason": "different_price_pairs"},
        {"row": 6, "reason": "different_amounts"},
        {"row": 7, "reason": "different_amounts"},
        {"row": 10, "reason": "different_price_pairs"},
    ]}


def test_localized_rates_follow_amounts_across_reordered_copy():
    assert canvas._currency_review([
        ["same", "€12/mo | €80/yr", "80 € par an | 12 € par mois", "每月 €12 | €80/年"],
        ["lost", "€20 per week", "20 €", "€20 每周"],
        ["swap", "€12/mo | €80/yr", "12 €/an | 80 €/mois", "每月€12 | 每年€80"],
        ["date", "€20. Monthly report", "20 €. Rapport mensuel", "€20。每月发送报告"],
        ["amount", "€10/day", "20 €/semaine", "€10/天"],
    ]) == {"row_count": 3, "rows": [
        {"row": 2, "reason": "different_billing_periods"},
        {"row": 3, "reason": "different_billing_periods"},
        {"row": 5, "reason": "different_amounts"},
    ]}


def test_price_review_keeps_per_person_and_total_with_their_amount():
    assert canvas._currency_review([
        ["match", "€25 per person · €50 total", "50 € au total · 25 € par personne", "每人 €25 · 总价 €50"],
        ["swap", "€25/person · €50 total", "25 € au total · 50 € par personne"],
        ["lost", "每人 €２５", "€25"],
        ["change", "Total: £50", "每人 £50"],
        ["note", "€25/month. Each person gets a pass. Total capacity: 50.", "每月 €25。每人可领一张通行证。"],
        ["price", "€25 per person", "总价 €50"],
    ]) == {"row_count": 4, "rows": [
        {"row": 2, "reason": "different_price_basis"},
        {"row": 3, "reason": "different_price_basis"},
        {"row": 4, "reason": "different_price_basis"},
        {"row": 6, "reason": "different_amounts"},
    ]}


def test_offer_labels_stay_with_prices_when_translations_reorder():
    assert canvas._currency_review([
        ["move", "Was €54.90 · Now €39.90", "Maintenant 39,90 € · Auparavant 54,90 €", "现价 €39.9 / 原价 €54.9"],
        ["swap", "Was €84, now €63", "原价 €63，现价 €84"],
        ["lost", "Original price: £20 | Sale price: £12", "Ancien prix 20 £ | Livraison 12 £"],
        ["same", "Regular price £18 / Now £18", "活动价 £18 / 原价 £18"],
        ["note", "Order now €9 | Shipping was €4", "Commande 9 € | Livraison 4 €"],
        ["both", "Was €26/person · Now €14/person", "原价 €14/人 · 促销价 €26/人"],
    ]) == {"row_count": 3, "rows": [
        {"row": 2, "reason": "different_price_basis"},
        {"row": 3, "reason": "different_price_basis"},
        {"row": 6, "reason": "different_price_basis"},
    ]}


def test_localized_price_groups_preserve_leading_digits():
    assert canvas._currency_review([
        ["pass", "€1,480.50", "1.840,50 €"],
        ["pair", "1\u202f480,50 €", "2 480,50 €"],
        ["same", "EUR 1,480.50", "1\u00a0480,5 EUR", "1.480,50 EUR"],
        ["set", "£2,930.00 / £18", "18 £ / 2 930 £"],
        ["total", "€1,220,000", "1.220.000 €"],
        ["ambiguous", "€1,000", "1 €"],
        ["date", "2027-12-18 €19.50", "18/12/2027 €19,50"],
        ["year", "2 May 2027 €65", "2 mai 2027 €95"],
    ]) == {"row_count": 4, "rows": [
        {"row": 1, "reason": "different_amounts"},
        {"row": 2, "reason": "different_amounts"},
        {"row": 6, "reason": "different_amounts"},
        {"row": 8, "reason": "different_amounts"},
    ]}


async def test_place_html_localized_measurements_need_checked_copy(monkeypatch):
    ref = {"id": "kit", "path": "specs.csv", "has_header": True}
    text = 'id,en,fr\nload,12 V / 2.5 W,"2,5 W / 12 V"\nlow,−4°C,4 °C\nnet,180 g,180 kg\nmax,30 W,Max'
    counts = iter([3, 4])

    async def read(options):
        return {**ref, "content": text, "offset": 0, "total_chars": len(text),
                "has_more": False, "next_offset": None}

    async def submit(*args, **kwargs):
        return {"id": "shape:p", "checked_languages": ["en", "fr"], "checked_copy_rows": next(counts),
                "quantity_review": {"untrusted": True}}

    monkeypatch.setitem(canvas.TOOLS["skill"], "handler", read)
    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    args = {"html": "<html></html>", "copy_languages": ["en", "fr"], "expected_csv": ref}
    assert "quantity_review" not in await place(args)
    assert (await place(args))["quantity_review"] == {"row_count": 3, "rows": [2, 3, 4]}


def test_time_review_compares_explicit_dates_without_guessing_numeric_order():
    assert canvas._time_review([
        ["same", "2028-02-29", "February 29, 2028", "29 févr. 2028", "２月２９日"],
        ["day", "7月4日 19:30", "4 July 7:30 PM", "5 juillet 19 h 30"],
        ["month", "2026-07-04", "August 4"],
        ["year", "4 juillet", "July 4, 2026", "2027年7月4日"],
        ["ambiguous", "2026-07-04", "04/07/2026", "07/04/2026"],
        ["link", "https://example.org/2026-07-04", "2026-07-05"],
        ["invalid", "31 février 2026", "2026-03-03"],
        ["order", "19 NOV / 20 NOV", "11月20日 / 11月19日"],
        ["clock", "May 19:30", "20 mai 19:30"],
        ["range", "19–20 NOV", "Nov. 19 – 20", "11月19日到11月20日"],
    ]) == {"row_count": 4, "rows": [2, 3, 4, 8]}


def test_time_review_checks_the_event_even_when_clocks_match():
    assert canvas._time_review([
        ["mix", "入场截止 19:20，开场 19:30", "Start 7:20 PM, last entry 7:30 PM"],
        ["ok", "开门 18:15", "Doors open at 6:15 PM", "18 h 15 — Ouverture des portes"],
        ["swap", "19:00", "19:00 End", "19 h 00 Début"],
        ["unknown", "09:00 开始", "09:00 not the end", "09:00. Fin"],
        ["range", "10:00–11:00", "Start 10:00 / End 11:00"],
        ["wrap", "开场 19:\n30", "Starts 7:30 PM"],
    ]) == {"row_count": 2, "rows": [1, 3]}


def test_time_review_pairs_day_markers_with_their_clocks():
    assert canvas._time_review([
        ["ok", "次日 00:30", "12:30 AM (next day)", "le lendemain à 0 h 30"],
        ["conflict", "次日 00:30", "00:30 same day", "00h30 le lendemain"],
        ["missing", "23:45–次日00:30", "23:45–00:30"],
        ["range", "23:45 至 翌日 00:30", "11:45 PM to 12:30 AM (+1)", "23h45 à 0h30 le lendemain"],
        ["swap", "当日 00:30 / 次日 00:30", "00:30 (+1) / 00:30 (same day)"],
        ["role", "最后入场 次日00:30", "Doors open at 00:30 next day"],
        ["normal", "当天 23:45", "23:45 le jour même"],
        ["unspecified", "23:45–00:30", "11:45 PM to 12:30 AM"],
        ["absolute", "次日 00:30", "2028-01-01 00:30"],
        ["french", "23h45 à 0h30 le lendemain", "23:45–00:30 same day"],
        ["unrelated", "00:30 / guest (+1)", "00:30 UTC+1", "00:30 not next day"],
    ]) == {"row_count": 5, "rows": [2, 3, 5, 6, 10]}


def test_time_review_handles_morning_prefix_without_english_suffix():
    assert canvas._time_review([
        ["ok", "开门 上午８：４０", "Doors open 8:40 AM", "Ouverture des portes 8h40"],
        ["midnight", "上午12:05", "12:05 a.m.", "0 h 05"],
        ["noon", "下午12:05", "12:05 P.M.", "12 h 05"],
        ["period", "上午9:10", "9:10 PM", "9 h 10"],
        ["event", "开门 上午9:10", "Start 9:10 AM", "9 h 10"],
    ]) == {"row_count": 2, "rows": [4, 5]}


def test_time_review_keeps_order_and_clock_period():
    assert canvas._time_review([
        ["mid", "00:00", "12:00 AM", "0 h 00"],
        ["entry", "上午9:05", "9:05\u00a0AM", "9\u202fh 05"],
        ["show", "下午７：３０", "7:30 p.m.", "19h30"],
        ["swap", "18:00–21:00", "9:00 PM to 6:00 PM", "18h00–21h00"],
        ["lost", "10:15 / 11:45", "10:15 AM", "10h15 / 11h45"],
        ["fee", "¥19.30", "£19.30", "19 €"],
        ["link", "https://example.org/19:30", "https://example.org/20:45", "https://example.org/21:15"],
        ["night", "00:00", "12:00 PM", "0 h 00"],
    ]) == {"row_count": 3, "rows": [4, 5, 8]}


def test_quantity_review_preserves_bounds_and_tolerances():
    assert canvas._quantity_review([
        ["dial", "40–96 °C", "45至96°C"],
        ["probe", "88 ± 0.5 °C", "85±0,50°C"],
        ["cold", "−12–−6 °C", "-12 °C to -6°C"],
        ["range", "12-24 V / 9 W", "9W / 12–24V"],
        ["type", "8±2 mm", "8–2 mm"],
        ["dash", "12‑25 °C", "12−25 °C"],
        ["time", "2–3 days, 6 Hz", "4–5 jours, 6 Hz"],
    ]) == {"row_count": 3, "rows": [1, 2, 5]}


def test_quantity_review_keeps_each_limit_with_its_value():
    assert canvas._quantity_review([
        ["heat", "≤ 85 °C", "不低于 85 ℃"],
        ["tolerance", "±0.5 °C", "0,50 °C"],
        ["load", "below 12 V", "au maximum 12 V"],
        ["pair", "≤9 W / ≥3 W", "≤3 W / ≥9 W"],
        ["size", "≤ 8×12 cm", "8 × 12 cm"],
        ["mix", "≥ −20 °C / ≤ 4 W", "不超过4W，至少-20℃", "au maximum 4 W / au moins −20 °C"],
        ["bound", "at most 85°C", "＜＝ 85 ℃", "最高 85 °C"],
        ["negation", "不小于 3 W / 不大于 12 V", "not below 3 W / max. 12 V"],
        ["probe", "−20 to +85 °C / ± 0.5 °C", "±0,5°C / -20 à +85°C"],
    ]) == {"row_count": 5, "rows": [1, 2, 3, 4, 5]}


def test_quantity_review_checks_localized_proportions():
    assert canvas._quantity_review([
        ["blend", "65% flax", "85 % lin"],
        ["unit", "0.5%", "0,5‰"],
        ["offer", "Up to 25%OFF", "25 % de remise"],
        ["band", "20%–35%", "20 à 30 %"],
        ["limit", "Up to 25%OFF", "Jusqu’à 25 %", "最高２５％", "Bis zu 25%"],
        ["mix", "12.5% ± 2% / 5‰", "5 ‰ / 12,50 ± 2 %"],
        ["link", "/item25%20blue", "/bleu"],
    ]) == {"row_count": 4, "rows": [1, 2, 3, 4]}


def test_quantity_review_keeps_labels_with_scalar_dimensions():
    assert canvas._quantity_review([
        ["reorder", "高度 18 mm，宽度 24 mm", "Width 24 mm, height 18 mm"],
        ["swap", "Height 18 mm, width 24 mm", "Hauteur 24 mm, largeur 18 mm"],
        ["lost", "Diamètre 3 cm / socle 7 cm", "3 cm / 底座 7 cm"],
        ["added", "4 cm，宽度 9 cm", "Diamètre 4 cm, largeur 9 cm"],
        ["bound", "Hauteur maximale 5 cm, diamètre minimal 5 cm", "Minimum diameter 5 cm, maximum height 5 cm"],
        ["limits", "Maximum height 5 cm, minimum diameter 5 cm", "最大直径 5 cm，最小高度 5 cm"],
        ["unknown", "Base 12 cm", "Socle 12 cm"],
    ]) == {"row_count": 4, "rows": [2, 3, 4, 6]}


def test_quantity_review_preserves_dimension_groups():
    assert canvas._quantity_review([
        ["case", "36 × 27 × 8 cm", "38 x 27 x 8 cm"],
        ["panels", "36×27×8 cm / 42×32×9 cm", "36×32×8 cm / 42×27×9 cm"],
        ["trim", "5 cm × 8 cm", "8 cm × 5 cm"],
        ["kit", "3 W / 1.5 × 9 cm / 20×30 mm", "20 mm X 30 mm / 1,50 cm × 9 cm / 3W"],
        ["box", "36 × 27 × 8 cm, 4 kg", "36×27×8 cm, 5 kg"],
    ]) == {"row_count": 4, "rows": [1, 2, 3, 5]}


async def test_crop_check_requires_geometry_for_each_layer(monkeypatch):
    ids = ["shape:title", "shape:time"]
    title = {"id": ids[0], "outside": False, "overflow_px": {}}
    time = {"id": ids[1], "outside": True, "overflow_px": {"right": 24}}
    layers = [title, time]

    from base64 import b64encode
    from io import BytesIO
    from PIL import Image

    buf = BytesIO()
    Image.new("RGB", (70, 100)).save(buf, "PNG")
    rect = {"x": 8, "y": 8, "width": 280, "height": 400}
    reply = {"id": "shape:sheet", "crop_layers": layers, "crop": rect,
             "source_width": 320, "source_height": 420, "width": 70, "height": 100,
             "png": b64encode(buf.getvalue()).decode()}

    async def submit(*args, **kwargs):
        return reply.copy()

    monkeypatch.setattr(canvas, "submit_command", submit)
    view = canvas.TOOLS["view_canvas"]["handler"]
    args = {"ids": ["shape:sheet"], "crop": {**rect, "check_ids": ids}, "max_px": 100}
    preview = await view(args)
    assert preview["crop_layers"] == layers
    assert preview["crop_margins_px"] == {"left": 8, "top": 8, "right": 32, "bottom": 12}
    for field, wrong in (("id", "shape:other"), ("crop", {**rect, "y": 7}), ("png", None)):
        with monkeypatch.context() as patch:
            patch.setitem(reply, field, wrong)
            with pytest.raises(ValueError, match="(?i)layer crop"):
                await view(args)
    for invalid in ({"id": ids[1]}, {**time, "outside": 1}, {**time, "overflow_px": None},
                    *({**time, "overflow_px": {key: px}} for key, px in
                      (("width", 1), ("left", True), ("top", 0), ("bottom", -1), ("right", 1.5)))):
        layers[1] = invalid
        with pytest.raises(ValueError, match="Layer crop checks unavailable"):
            await view(args)


async def test_place_html_error_bad_html(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "place_html", {"html": ""})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "html must be a complete document"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "html" in _text(data).lower()


# --- create_slides -----------------------------------------------------------------------------------

async def test_create_slides_happy_local_frames(bot_client):
    """Slides without image prompts stay local (frames + text only); page mock returns frames."""
    await _open(bot_client)
    slides = {
        "title": "Product",
        "slides": [
            {"title": "Intro", "bullets": ["a", "b"]},
            {"title": "Next", "bullets": ["c"]},
        ],
    }
    call = await _call(bot_client, "create_slides", slides)
    commands = await _answer_commands(
        bot_client,
        lambda c: {
            "ok": True,
            "result": {"frames": ["shape:f1", "shape:f2"], "ids": []},
        },
    )
    data = await (await call).json()
    assert commands[0]["action"] == "create_slides"
    assert commands[0]["args"]["title"] == "Product"
    assert len(commands[0]["args"]["slides"]) == 2
    assert data["result"]["isError"] is False
    assert _payload(data)["frames"] == ["shape:f1", "shape:f2"]
    assert _payload(data)["ids"] == []


async def test_create_slides_error_empty_slides(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "create_slides", {"title": "Empty", "slides": []})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "slides must be a non-empty array"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "non-empty" in _text(data)


# --- add_text / add_shape / create_frame -------------------------------------------------------------

async def test_add_text_happy(bot_client):
    await _open(bot_client)
    args = {"text": "BIG SALE", "font": "Inter", "color": "#FF5A1F", "font_size": 96, "font_weight": 700}
    call = await _call(bot_client, "add_text", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:t1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "add_text"
    assert commands[0]["args"]["text"] == "BIG SALE"
    assert commands[0]["args"]["font_weight"] == 700
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:t1"}


async def test_add_text_error_missing_frame(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "add_text", {"text": "x", "frame": "shape:missing"})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "no shape shape:missing"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "no shape" in _text(data)


async def test_add_text_invalid_weight_is_actionable_before_browser_dispatch(bot_client):
    await _open(bot_client)
    args = {"text": "Title", "font_weight": 1001}
    call = await _call(bot_client, "add_text", args)
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "font_weight must be an integer from 1 to 1000" in _text(data)
    assert not any(event == "comfyart-mcp-command" for event, _ in SENT)


async def test_add_shape_happy(bot_client):
    await _open(bot_client)
    args = {"kind": "rect", "width": 200, "height": 100, "fill": "#112233"}
    call = await _call(bot_client, "add_shape", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:v1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "add_shape"
    assert commands[0]["args"]["kind"] == "rect"
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:v1"}


@pytest.mark.parametrize("change", [
    {"frame": None},
    {"items": []},
    {"fill": "#112233"},
    {"end_x": 100001},
    {"end_x": 2},
    {"bend": -21},
    {"stroke": "#123"},
    {"stroke_width": 65},
])
async def test_add_shape_rejects_invalid_arrow_before_browser(bot_client, change):
    await _open(bot_client)
    args = {"kind": "arrow", "frame": "shape:board", "x": 0, "y": 0, "end_x": 40, "end_y": 0, **change}
    call = await _call(bot_client, "add_shape", args)
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert not any(event == "comfyart-mcp-command" for event, _ in SENT)


@pytest.mark.parametrize("gradient_type", ["linear", "radial"])
async def test_add_shape_forwards_editable_gradient(bot_client, gradient_type):
    await _open(bot_client)
    gradient = {"type": gradient_type, "stops": [
        {"offset": 0, "color": "#123F"},
        {"offset": 0.6, "color": "#11223380"},
        {"offset": 1, "color": "#11223300"},
    ]}
    if gradient_type == "linear":
        gradient["angle"] = -90
    args = {"kind": "rect", "width": 200, "height": 40, "gradient": gradient}
    call = await _call(bot_client, "add_shape", args)
    [command] = await _answer_commands(
        bot_client, lambda _: {"ok": True, "result": {"id": "shape:fade"}}
    )
    assert command["action"] == "add_shape" and command["args"] == args
    assert _payload(await (await call).json()) == {"id": "shape:fade"}


_VALID_FADE = [{"offset": 0, "color": "#112233"}, {"offset": 1, "color": "#11223300"}]
_GRADIENT_PLACEMENT = {"kind": "rect", "frame": "shape:board", "x": 12, "y": -4, "width": 200,
                       "height": 40, "gradient": {"type": "linear", "stops": _VALID_FADE}}


@pytest.mark.parametrize("change, error", [
    ({"items": []}, "single shape"),
    ({"fill": "#000"}, "instead of fill"),
    ({}, "requires"),
    ({"frame": "page:one"}, "artboard id"), ({"width": 0}, "positive width and height"),
    ({"x": float("nan")}, "geometry must be finite"), ({"height": True}, "geometry must be finite"),
    ({"gradient": {"type": "linear", "stops": []}}, "gradient.stops"),
])
async def test_dedicated_gradient_rejects_invalid_inputs_before_browser(bot_client, change, error):
    await _open(bot_client)
    args = {**_GRADIENT_PLACEMENT, **change}
    if change == {}:
        del args["gradient"]
    call = await _call(bot_client, "add_gradient_shape", args)
    data = await (await call).json()
    assert data["result"]["isError"] and error in _text(data)
    assert not any(event == "comfyart-mcp-command" for event, _ in SENT)


@pytest.mark.parametrize("gradient, error", [
    (None, "gradient must be an object"),
    ({"type": "image", "stops": _VALID_FADE}, "gradient.type"),
    ({"type": "linear", "angle": True, "stops": _VALID_FADE}, "gradient.angle"),
    ({"type": "linear", "angle": float("inf"), "stops": _VALID_FADE}, "gradient.angle"),
    ({"type": "linear", "angle": 361, "stops": _VALID_FADE}, "gradient.angle"),
    ({"type": "linear", "stops": _VALID_FADE[:1]}, "gradient.stops"),
    ({"type": "linear", "stops": _VALID_FADE * 9}, "gradient.stops"),
    ({"type": "linear", "stops": [_VALID_FADE[0], {"offset": 1.1, "color": "#1234"}]}, "offset"),
    ({"type": "linear", "stops": [_VALID_FADE[0], {"offset": float("nan"), "color": "#1234"}]}, "offset"),
    ({"type": "linear", "stops": [_VALID_FADE[0], {"offset": 1, "color": "url(example.png)"}]}, "hex color"),
])
async def test_add_shape_rejects_invalid_gradient_before_browser(bot_client, gradient, error):
    await _open(bot_client)
    call = await _call(bot_client, "add_shape", {"kind": "rect", "gradient": gradient})
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert error in _text(data)
    assert not any(event == "comfyart-mcp-command" for event, _ in SENT)


async def test_add_shape_error_bad_kind(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "add_shape", {"kind": "triangle"})
    await _answer_commands(
        bot_client,
        lambda c: {"ok": False, "error": "kind must be one of rect, ellipse, polygon, star"},
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "kind must be" in _text(data)


async def test_create_frame_happy(bot_client):
    await _open(bot_client)
    args = {"name": "Board", "width": 1280, "height": 720, "children": ["shape:t1"]}
    call = await _call(bot_client, "create_frame", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"id": "shape:fr1"}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "create_frame"
    assert commands[0]["args"]["width"] == 1280
    assert commands[0]["args"]["children"] == ["shape:t1"]
    assert data["result"]["isError"] is False
    assert _payload(data) == {"id": "shape:fr1"}


async def test_create_frame_error_missing_child(bot_client):
    await _open(bot_client)
    call = await _call(
        bot_client, "create_frame", {"width": 100, "height": 100, "children": ["shape:gone"]}
    )
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "no shape shape:gone"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "no shape" in _text(data)


async def test_aligned_outline_is_validated_as_one_update(monkeypatch):
    calls = []

    async def submit(action, args, *rest, **kw):
        calls.append((action, args))
        return {"updated": ["shape:label"]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    style = {"id": "shape:label", "align": "right", "text_stroke": "#223344"}
    for invalid in ({"font_size": -1}, {"align": "justify"}, {"text_stroke": "#bad"}):
        with pytest.raises(ValueError):
            await canvas.TOOLS["update_shapes"]["handler"]({"updates": [style, {"id": "shape:other", **invalid}]})
    assert not calls
    await canvas.TOOLS["style_text"]["handler"](style)
    assert calls == [("update_shapes", {"updates": [style]})]


# --- update_shapes / delete_shapes -------------------------------------------------------------------

async def test_update_position_rejects_invalid_batch_before_relay(monkeypatch):
    async def submit(*args, **kwargs):
        pytest.fail("invalid batch reached the canvas")

    monkeypatch.setattr(canvas, "submit_command", submit)
    for bad in ("4", True, None, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="finite"):
            await canvas.TOOLS["update_shapes"]["handler"]({
                "updates": [{"id": "shape:a", "x": 0}, {"id": "shape:b", "y": bad}],
            })


async def test_update_shapes_happy(bot_client):
    await _open(bot_client)
    args = {"updates": [{"id": "shape:t1", "text": "SALE", "color": "#FF0000",
                         "font_size": 22.5, "font_weight": 650}]}
    call = await _call(bot_client, "update_shapes", args)
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"updated": ["shape:t1"]}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "update_shapes"
    assert commands[0]["args"] == args
    assert data["result"]["isError"] is False
    assert _payload(data) == {"updated": ["shape:t1"]}


async def test_update_shapes_error_not_array(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "update_shapes", {"updates": "bad"})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "updates must be an array"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "updates must be an array" in _text(data)


async def test_delete_shapes_happy(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "delete_shapes", {"ids": ["shape:a", "shape:b"]})
    commands = await _answer_commands(
        bot_client, lambda c: {"ok": True, "result": {"deleted": ["shape:a", "shape:b"]}}
    )
    data = await (await call).json()
    assert commands[0]["action"] == "delete_shapes"
    assert commands[0]["args"]["ids"] == ["shape:a", "shape:b"]
    assert data["result"]["isError"] is False
    assert _payload(data) == {"deleted": ["shape:a", "shape:b"]}


async def test_delete_shapes_error_missing(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "delete_shapes", {"ids": ["shape:missing"]})
    await _answer_commands(
        bot_client, lambda c: {"ok": False, "error": "no shape shape:missing"}
    )
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "no shape" in _text(data)


# --- focus (happy; error already in test_mcp.py) -----------------------------------------------------

async def test_focus_happy(bot_client):
    await _open(bot_client)
    call = await _call(bot_client, "focus", {"ids": ["shape:t1", "shape:v1"]})
    commands = await _answer_commands(
        bot_client,
        lambda c: {"ok": True, "result": {"selected": ["shape:t1", "shape:v1"]}},
    )
    data = await (await call).json()
    assert commands[0]["action"] == "focus"
    assert commands[0]["args"]["ids"] == ["shape:t1", "shape:v1"]
    assert data["result"]["isError"] is False
    assert _payload(data) == {"selected": ["shape:t1", "shape:v1"]}


async def test_focus_error_missing_shape(bot_client):
    """Error path also covered in test_mcp.py; kept here so the tool has a dedicated pair."""
    await _open(bot_client)
    call = await _call(bot_client, "focus", {"ids": ["shape:x"]})
    await _answer_commands(bot_client, lambda c: {"ok": False, "error": "no shape shape:x"})
    data = await (await call).json()
    assert data["result"]["isError"] is True
    assert "no shape" in _text(data)


async def test_skill_search_distinguishes_no_hits_from_older_editors(monkeypatch):
    args = {"action": "read", "id": "spec", "path": "list.csv", "find_text": "Model A"}
    reply = {"id": "spec", "path": "list.csv"}

    async def respond(action, fields, *_, **kwargs):
        assert action == "skill" and fields == args
        return reply

    monkeypatch.setattr(canvas, "submit_command", respond)
    search = canvas.TOOLS["skill"]["handler"]
    with pytest.raises(ValueError, match="search unavailable"):
        await search(args)
    reply.update(match_offsets=[5], line_offsets=[0], next_search_offset=5)
    with pytest.raises(ValueError, match="search unavailable"):
        await search(args)
    del reply["next_search_offset"]
    reply.update(match_offsets=[], line_offsets=[])
    assert await search(args) == reply
    with pytest.raises(ValueError, match="find_text"):
        await search({**args, "action": "save"})


async def test_offline_page_flags_inactive_controls_without_replaying_source(monkeypatch):
    from ComfyArt.bot.agent_loop import _page_history
    from ComfyArt.bot.local_llm import _html_review_note

    async def submit(*args, **kwargs):
        return {"id": "shape:flyer", "embedded_images": 1, "checked_links": 1}

    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    page = ('<head></head><img data-skill-image="1" alt="">\n'
            '  <button onclick="private()">Reserve</button>\n'
            '<a href="java&#9;script&colon;private()">Pay</a>\n'
            '<a data-nav href="#map">Directions</a><section id="map">Pier</section>')
    args = {"html": page, "check_navigation": True}
    assert "actions_unverified" not in await place(args)
    result = await place({**args, "skill_images": [{"id": "club", "path": "mark.png"}]})
    assert result["id"] == "shape:flyer" and result["checked_links"] == 1
    review = result["actions_unverified"]
    assert review["count"] == 2 and [(p["line"], p["column"]) for p in review["examples"]] == [(2, 3), (3, 1)]
    assert "private" not in json.dumps(result)
    for note in (_page_history(json.dumps(result)), _html_review_note(result)):
        assert "actions_unverified" in note and "examples" not in note

    assert not canvas._offline_action_review(
        '<details><summary>Reserve</summary></details><button popovertarget="info">Map</button>'
        '<div id="info" popover>Here</div><template><button>Later</button></template>')


def test_offline_action_targets_resolve_after_the_full_page():
    source = (
        '<a href="#%E5%8F%B0">Desk</a><a href="#hours">Hours</a>\n'
        '<button commandfor="terms" command="show-modal">Terms</button>\n'
        '<a href="#private">Book</a>\n'
        '<button popovertarget="fee">Fee</button>\n'
        '<button commandfor="hours" command="show-modal">Open</button>\n'
        '<template><dialog id="private"></dialog><a href="#none">Later</a></template>'
        '<p id="台">Desk 2</p><a name="hours">10–16</a>'
        '<dialog id="terms">At the desk</dialog><aside id="fee">Free</aside>')
    review = canvas._offline_action_review(source)
    assert review["count"] == 3
    assert [(p["line"], p["reason"]) for p in review["examples"]] == [
        (3, "check_fragment_target"), (4, "check_popover_target"), (5, "check_dialog_target")]
    assert "private" not in json.dumps(review)


def test_offline_fragment_cannot_open_a_hidden_destination():
    source = (
        '<a href="#pass">Pass</a><a href="#fee">Fee</a><a href="#map">Map</a>\n'
        '<dialog id="pass"><section><a name="fee"></a></section></dialog>'
        '<section hidden><section></section><p id="map"></p></section>'
        '<a href="#room">Room</a><aside popover id="room"></aside>\n'
        '<button command="show-modal" commandfor="pass">Pass</button>'
        '<button popovertarget="room">Room</button><img hidden>'
        '<a href="#info">Info</a><dialog open><p id="info"></p></dialog>'
        '<a href="#hours">Hours</a><div hidden="until-found" id="hours"></div>')
    report = canvas._offline_action_review(source)
    assert report["count"] == 4
    assert [(item["line"], item["reason"]) for item in report["examples"]] == [
        (1, "check_fragment_target")] * 3 + [(2, "check_fragment_target")]


def test_copy_review_carries_only_bounded_disclosure_hints():
    from ComfyArt.bot.agent_loop import _page_history
    from ComfyArt.bot.local_llm import _html_review_note

    result = {"id": "shape:night", "disclosure_review": {"row_count": 2, "rows": [3, 5], "text": "private"}}
    assert _html_review_note(result) == "disclosure_review rows=3,5"
    summary = _page_history(json.dumps(result))
    assert "disclosure_review" in summary and "private" not in summary and "rows" not in summary


async def test_html_download_requires_matching_layer_and_bounded_receipt(monkeypatch):
    args = {"ids": ["shape:page"], "html_download": True}
    info = {"id": "shape:page", "bytes": 24, "sha256": "a" * 64}
    replies = iter([{}, {**info, "id": "shape:other"}, {**info, "bytes": True}, {**info, "sha256": "x"},
                    {**info, "html": "private"}])

    async def submit(*_, **kwargs):
        return {"page": "page:one", "html_download": next(replies), "shapes": [{"text": "private"}]}

    monkeypatch.setattr(canvas, "submit_command", submit)
    read = canvas.TOOLS["get_canvas"]["handler"]
    for bad in ({"ids": []}, {"offset": 0}, {"html_download": 1}):
        with pytest.raises(ValueError, match="html_download"):
            await read({**args, **bad})
    for _ in range(4):
        with pytest.raises(ValueError, match="unavailable"):
            await read(args)
    assert await read(args) == {"page": "page:one", "html_download": info}


async def test_page_action_needs_a_matching_count_even_when_offline_scan_runs(monkeypatch):
    args = {"html": "<head></head><button>More</button>", "skill_images": [{"id": "kit", "path": "a.png"}],
            "required_actions": [{"id": "entry", "href": "mailto:info@example.org"}]}
    counts = iter([True, 1])

    async def submit(*_, **kwargs):
        return {"id": "shape:one", "checked_actions": next(counts), "embedded_images": 1}

    monkeypatch.setattr(canvas, "submit_command", submit)
    place = canvas.TOOLS["place_html"]["handler"]
    with pytest.raises(ValueError, match="required_actions"):
        await place({**args, "required_actions": args["required_actions"] * 2})
    old = await place(args)
    assert old["id"] == "shape:one" and "checked_actions" not in old
    assert old["actions_unverified"]["check"] == "unavailable" and old["actions_unverified"]["count"] == 1
    new = await place(args)
    assert new["checked_actions"] == 1 and "check" not in new["actions_unverified"]
