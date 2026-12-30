"""The chosen closing image must survive the schema before media transfer."""
from unittest.mock import AsyncMock

import pytest

from ComfyArt.api import wavespeed as ws


@pytest.mark.parametrize("field,kind", [("last_image", "array"), ("closing_url", "number")])
async def test_end_slot_requires_url_before_transfer(monkeypatch, field, kind):
    media = AsyncMock(return_value="uploaded-crop")
    monkeypatch.setattr(ws, "_media", media)
    args = {"last_image": "tile"}
    if field != "last_image":
        args.update(custom=True, fields={"@last": field})
    schema = {"properties": {field: {"type": kind}}}
    with pytest.raises(ws.WaveSpeedError, match="last_image"):
        await ws.build_payload(None, schema, args)
    media.assert_not_awaited()


async def test_opening_requirement_does_not_change_closing_slot(monkeypatch):
    media = AsyncMock(return_value="uploaded-crop")
    monkeypatch.setattr(ws, "_media", media)
    args = {"last_image": "tile"}
    schema = {"properties": {"image": {}, "last_image": {"type": ["string", "null"]}}, "required": ["image"]}
    with pytest.raises(ws.WaveSpeedError, match="first frame"):
        await ws.build_payload(None, schema, args)
    media.assert_not_awaited()
    schema["required"] = []
    assert await ws.build_payload(None, schema, args) == {"last_image": "uploaded-crop"}
    media.assert_awaited_once_with(None, "tile")
