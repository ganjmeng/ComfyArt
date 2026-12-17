"""#95 full Lovart list: list_models shows recommended models by default, pages through all of them with
all=true (every page under the 4000-char TOOL_RESULT_CAP) and model_id gives params and quality tiers.
Mock catalog fixture only: no WaveSpeed calls."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from ComfyArt.api import wavespeed
from ComfyArt.api.mcp_tools import canvas
from ComfyArt.bot._cli_common import TOOL_RESULT_CAP

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "wavespeed_catalog_subset.json").read_text())
KINDS = [*wavespeed.MODEL_KINDS, *wavespeed.load_config()["features"]]


@pytest.fixture(autouse=True)
def mock_catalog(monkeypatch):
    async def fake_catalog(refresh=False):
        return FIXTURE
    monkeypatch.setattr(wavespeed, "catalog", fake_catalog)
    monkeypatch.setattr(canvas, "grouped_models", wavespeed.grouped_models)


def _len(out) -> int:
    return len(json.dumps(out, ensure_ascii=False, default=str))


def _cfg():
    return wavespeed.load_config()["features"]


def _discoverable_ids(feature: dict) -> list[str]:
    route_only = set(feature.get("route_only") or [])
    return [model["id"] for model in feature["models"] if model["id"] not in route_only]


def _agent_order(f: dict, ids: list[str]) -> list[str]:
    """#134: list_models shows the feature default first, the rest in curated order."""
    return sorted(ids, key=lambda i: i != f["default"])


async def _pages(kind):
    first = await canvas._list_models({"type": kind, "all": True})
    pages = [first] + [await canvas._list_models({"type": kind, "all": True, "page": p}) for p in range(2, first["pages"] + 1)]
    return pages


@pytest.mark.parametrize("kind", KINDS)
async def test_every_page_of_every_query_fits(kind):
    assert _len(await canvas._list_models({"type": kind})) <= TOOL_RESULT_CAP
    for page in await _pages(kind):
        assert _len(page) <= TOOL_RESULT_CAP


@pytest.mark.parametrize("kind", KINDS)
async def test_all_pages_cover_every_model_once_in_order(kind):
    pages = await _pages(kind)
    cfg = _cfg()
    assert [p["page"] for p in pages] == list(range(1, len(pages) + 1))
    assert all(p["pages"] == len(pages) for p in pages)
    seen: dict[str, list[str]] = {}
    for p in pages:
        for n, f in p["features"].items():
            seen.setdefault(n, []).extend(m["id"] for m in f["models"])
            assert f["total"] == len(_discoverable_ids(cfg[n]))
    for n, ids in seen.items():
        assert ids == _agent_order(cfg[n], _discoverable_ids(cfg[n]))


async def test_default_view_is_recommended_first_with_hint():
    res = await canvas._list_models({"type": "image"})
    out = res["features"]
    cfg = _cfg()
    assert set(out) == {"text_to_image", "image_edit"}
    for name, feature in out.items():
        ids = [model["id"] for model in feature["models"]]
        assert ids == _agent_order(cfg[name], cfg[name]["recommended"])
        assert ids[0] == cfg[name]["default"]
    total = sum(len(_discoverable_ids(cfg[name])) for name in out)
    rec = sum(len(cfg[name]["recommended"]) for name in out)
    assert "hint" not in res and list(res)[-1] == "footer"
    assert res["footer"] == f"共 {total} 个，当前为推荐 {rec} 个，查看全部传 all=true、page=1"
    row = out["text_to_image"]["models"][0]
    assert set(row) == {"id", "usd", "desc"} and "\n" not in row["desc"] and len(row["desc"]) <= 90


async def test_model_id_details_and_tiers():
    out = (await canvas._list_models({"model_id": "openai/gpt-image-2.5-flare/text-to-image"}))["model"]
    assert out["features"] == ["text_to_image"] and out["tiers"][:3] == ["low", "medium", "high"]
    assert "aspect_ratios" in out and _len(out) <= TOOL_RESULT_CAP
    with pytest.raises(wavespeed.WaveSpeedError, match="unknown model"):
        await canvas._list_models({"model_id": "acme/nope"})


async def test_bad_page():
    with pytest.raises(wavespeed.WaveSpeedError, match="out of range"):
        await canvas._list_models({"type": "video", "all": True, "page": 99})


def test_schema_and_cap_unchanged():
    props = canvas.TOOLS["list_models"]["inputSchema"]["properties"]
    assert set(props) == {"type", "all", "page", "model_id"}
    assert TOOL_RESULT_CAP == 4000


def _tier(price: float | None) -> str:
    return "cheap" if (price or 0) < 0.05 else "mid" if price < 0.3 else "premium"


# Mock acceptance (#95): 10 sample requests, a scripted agent reads list_models (default view, as the
# real agent does) and picks; the pick must be a recommended model of the right feature and in the same
# price tier as the Lovart default for that request. Lovart defaults are EL's in-app capture (#95 comments
# 6355196537 / 6355356309): canvas image generator GPT Image 2 (15 credits), video generator Seedance 2.0
# 5s 720p (90 credits). Lovart's generators reuse the same model when reference images are attached, so
# image_edit / image_to_video map to the same models' edit / i2v endpoints. #825 phase 2: the image
# reference is the product default gpt-image-2.6 flare (text-to-image / edit).
REQUESTS = [
    ("产品海报，白底", "image", "text_to_image", "openai/gpt-image-2.6-flare/text-to-image"),
    ("给这张图换背景", "image", "image_edit", "openai/gpt-image-2.6-flare/edit"),
    ("赛博朋克城市夜景插画", "image", "text_to_image", "openai/gpt-image-2.6-flare/text-to-image"),
    ("logo 草图上色", "image", "image_edit", "openai/gpt-image-2.6-flare/edit"),
    ("电商主图 4 张", "image", "text_to_image", "openai/gpt-image-2.6-flare/text-to-image"),
    ("5 秒产品旋转视频", "video", "text_to_video", "bytedance/seedance-2.0/text-to-video"),
    ("让这张照片动起来", "video", "image_to_video", "bytedance/seedance-2.0/image-to-video"),
    ("海边日落延时", "video", "text_to_video", "bytedance/seedance-2.0/text-to-video"),
    ("人物挥手动画", "video", "image_to_video", "bytedance/seedance-2.0/image-to-video"),
    ("广告片开场镜头", "video", "text_to_video", "bytedance/seedance-2.0/text-to-video"),
]


@pytest.mark.parametrize("text,kind,feature,lovart", REQUESTS)
async def test_mock_acceptance_pick_is_reasonable(text, kind, feature, lovart):
    listing = (await canvas._list_models({"type": kind}))["features"]
    pick = listing[feature]["models"][0]  # scripted agent: no stated preference -> the listed default
    cfg = _cfg()[feature]
    assert pick["id"] in cfg["recommended"]
    assert wavespeed.resolve_model(feature, pick["id"]) == pick["id"]
    lovart_price = next(m["price"] for m in (await wavespeed.grouped_models())[feature]["models"] if m["id"] == lovart)
    assert _tier(pick["usd"]) == _tier(lovart_price), (text, pick)
