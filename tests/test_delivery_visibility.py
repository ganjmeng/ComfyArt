"""#1635: a generated layer can become invisible during the final delivery check."""
import json

import pytest

from test_agent_budget_391 import Rig, calls, reply, stop_of, store  # noqa: F401 (fixture)


@pytest.mark.parametrize(("case", "expected"), [
    ("unchanged", ["shape:a", "shape:b"]),
    ("hidden-last", ["shape:a"]),
    ("hidden-legacy", []),
    ("visible-copy", ["shape:a", "shape:copy"]),
])
async def test_final_delivery_rechecks_layer_visibility(monkeypatch, store, case, expected):
    ids = ["shape:a", "shape:b"]
    urls = ["/api/view?filename=poster-a.png", "/api/view?filename=poster-b.png"]
    if case == "visible-copy":
        ids.append("shape:copy")
    claim = "两张海报已完成"
    reads = 0

    def mcp(name, args, index):
        nonlocal reads
        if name == "generate_image":
            return json.dumps({"ids": ["job"]})
        if name == "wait_generation":
            job = {"id": "job", "status": "done", "shapes": ids, "urls": urls}
            if case != "hidden-legacy":
                job["delivered"] = 2
            return json.dumps({"results": [job]})
        assert name == "get_canvas"
        reads += 1
        shapes = [{"id": sid, "type": "image", "url": url} for sid, url in zip(ids, [*urls, urls[1]])]
        if case == "hidden-legacy":
            for shape in shapes:
                shape["visible"] = False
        elif reads == 2 and case in ("hidden-last", "visible-copy"):
            shapes[1]["visible"] = False
        return json.dumps({"shapes": shapes})

    rig = Rig(monkeypatch, [
        calls(("generate_image", {"prompt": "spring", "model": "m", "count": 2})),
        calls(("wait_generation", {"ids": ["job"]})),
        reply(claim),
    ], store=store, mcp=mcp, prices={"generate_image": 0.01})
    result, events = await rig.send("生成两张海报")

    assert len(rig.requests) == 3
    assert [name for name, _ in rig.mcp] == [
        "generate_image", "wait_generation", "get_canvas", "get_canvas",
    ]
    check = result.run["self_check"]
    assert check["generated"] == 2
    assert check["placed_ids"] == expected
    assert check["missing"] == 2 - len(expected)
    passed = len(expected) == 2
    assert stop_of(result)["code"] == ("done" if passed else "stuck:self_check_failed")
    assert [e.text for e in events if e.t == "delta" and claim in e.text] == ([claim] if passed else [])
