"""An explicit storyboard end belongs to the last nonblank shot only."""
from unittest.mock import AsyncMock
import pytest
from ComfyArt.api import wavespeed as ws


@pytest.mark.parametrize("start,count", [(None, 1), (None, 3), ("first.png", 3)])
async def test_final_slot(monkeypatch, start, count):
    model = "wavespeed-ai/minimax-h3/image-to-video"
    fields = {"image": {}, "last_image": {}}
    schema = {"properties": fields, "required": ["image"] if count > 1 else []}
    catalog = {model: {"api_schema": {"api_schemas": [{"request_schema": schema}]}}}
    monkeypatch.setattr(ws, "catalog", AsyncMock(return_value=catalog))
    monkeypatch.setattr(ws, "resolve_model", lambda feature, _: model if feature == "image_to_video" else "text")
    quote = AsyncMock(return_value=(0.01, "quote"))
    send = AsyncMock(return_value="local")
    monkeypatch.setattr(ws, "quote", quote)
    monkeypatch.setattr(ws, "submit", send)
    monkeypatch.setattr(ws, "_jobs", {})
    shots = [{"prompt": str(i)} for i in range(count)] + [{"prompt": " "}]
    inputs = {"feature": "image_to_video", "scenes": shots, "confirmed": True,
              "image": start, "last_image": "https://cdn.test/end.png"}
    group = await ws._submit_scenes(inputs)
    jobs = [send.await_args.args[0], *ws._jobs[group]["pending"]]
    expected = [None] * (count - 1) + ["https://cdn.test/end.png"]
    assert [j.get("last_image") for j in jobs] == expected
    assert jobs[0].get("image") == start
    assert jobs[0]["model"] == (model if start or count == 1 else "text")
    assert [c.args[0] for c in quote.await_args_list] == [j["model"] for j in jobs]
    assert [c.args[1].get("last_image") for c in quote.await_args_list] == expected
    quote.reset_mock()
    assert (await ws.estimate(inputs))["price"] == count * 0.01
    assert quote.await_count == count
    fields.pop("last_image")
    send.reset_mock()
    quote.reset_mock()
    with pytest.raises(ws.WaveSpeedError, match="last_image"):
        await ws._submit_scenes(inputs)
    send.assert_not_awaited()
    quote.assert_not_awaited()


async def test_board_without_end_keeps_confirmation(monkeypatch):
    monkeypatch.setattr(ws, "resolve_model", lambda feature, _: feature)
    quote = AsyncMock(side_effect=[(0.04, "quote"), (None, "unpriced")])
    monkeypatch.setattr(ws, "quote", quote)
    send = AsyncMock()
    monkeypatch.setattr(ws, "submit", send)
    with pytest.raises(ws.WaveSpeedError) as exc:
        await ws._submit_scenes({"scenes": [{"prompt": "a"}, {"prompt": "b"}]})
    assert exc.value.status == 409 and exc.value.unpriced
    assert [c.args[0] for c in quote.await_args_list] == ["text_to_video", "image_to_video"]
    with pytest.raises(ws.WaveSpeedError, match="no scenes"):
        await ws.estimate({"scenes": [{"prompt": " "}]})
    send.assert_not_awaited()
