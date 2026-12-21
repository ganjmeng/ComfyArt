"""Offline WaveSpeed contracts for manual Nano Banana 3 picks."""
import json
from pathlib import Path

import pytest

from ComfyArt.api import wavespeed


PREFIX = "google/nano-banana-3/"
CATALOG = json.loads((Path(__file__).parent / "fixtures/wavespeed_catalog_subset.json").read_text())
IMAGE = "https://example.com/source.png"


@pytest.fixture(autouse=True)
def local_catalog(monkeypatch):
    async def catalog(refresh=False):
        return CATALOG

    monkeypatch.setattr(wavespeed, "catalog", catalog)


def schema(endpoint):
    return CATALOG[PREFIX + endpoint]["api_schema"]["api_schemas"][0]["request_schema"]


@pytest.mark.parametrize(("feature", "endpoint", "tiers"), [
    ("text_to_image", "text-to-image", ["1k", "2k", "4k", "8k"]),
    ("image_edit", "edit", ["1k", "2k", "4k", "8k"]),
    ("upscale_image", "upscale", ["2k", "4k", "8k"]),
    ("split_layers", "layer-decomposition", ["1k", "2k", "4k"]),
])
async def test_manual_picker(feature, endpoint, tiers):
    model = PREFIX + endpoint
    group = (await wavespeed.grouped_models())[feature]
    row = next(row for row in group["models"] if row["id"] == model)
    assert group["default"] != model
    assert wavespeed.resolve_model(feature, model) == model
    assert [tier.lower() for tier in row["resolutions"]] == tiers
    if endpoint == "edit":
        assert row["max_images"] == 14


async def test_edit_payload_and_quote_use_same_8k_reference_count():
    model = PREFIX + "edit"
    refs = [f"https://example.com/ref-{i}.png" for i in range(14)]
    inputs = {"images": refs, "prompt": "Keep the subject", "resolution": "8k", "ratio": "3:4"}
    payload = await wavespeed.build_payload(None, schema("edit"), inputs, model)
    priced = await wavespeed.priced_inputs(model, inputs)
    assert payload["resolution"] == priced["resolution"] == "8k"
    assert payload["aspect_ratio"] == priced["aspect_ratio"] == "3:4"
    assert payload["images"] == refs
    assert len(priced["images"]) == len(payload["images"])


async def test_edit_rejects_more_than_14_references():
    model = PREFIX + "edit"
    refs = [f"https://example.com/ref-{i}.png" for i in range(15)]
    inputs = {"images": refs, "prompt": "Keep the subject", "resolution": "8k"}
    with pytest.raises(wavespeed.WaveSpeedError):
        await wavespeed.build_payload(None, schema("edit"), inputs, model)
    with pytest.raises(wavespeed.WaveSpeedError):
        await wavespeed.priced_inputs(model, inputs)


@pytest.mark.parametrize("count", [3, 6])
async def test_layer_count_reaches_provider(count):
    endpoint = "layer-decomposition"
    model = PREFIX + endpoint
    inputs = {"image": IMAGE, "layers": count, "resolution": "4k"}
    payload = await wavespeed.build_payload(None, schema(endpoint), inputs, model)
    assert payload["num_layers"] == count
    assert payload["resolution"] == "4k"


@pytest.mark.parametrize("count", [2, 7])
async def test_layer_count_outside_provider_range_is_rejected(count):
    endpoint = "layer-decomposition"
    with pytest.raises(wavespeed.WaveSpeedError):
        await wavespeed.build_payload(None, schema(endpoint), {"image": IMAGE, "layers": count}, PREFIX + endpoint)


@pytest.mark.parametrize(("tool", "endpoint", "args", "actual", "tier"), [
    ("generate_image", "text-to-image", {"resolution": "8k"}, "text-to-image", "8k"),
    ("generate_image", "text-to-image", {"refs": ["shape:photo"], "resolution": "4k"}, "edit", "4k"),
    ("generate_image", "text-to-vector", {"refs": ["shape:photo"], "output_format": "svg"}, "text-to-vector", None),
    ("edit_image", "edit", {"id": "shape:photo"}, "edit", "1k"),
    ("split_layers", "layer-decomposition", {"id": "shape:photo", "layers": 5}, "layer-decomposition", None),
    ("upscale_image", "upscale", {"id": "shape:photo", "factor": 4}, "upscale", "4k"),
])
def test_manual_plan_preserves_explicit_model(tool, endpoint, args, actual, tier):
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.bot.plan_quote import normalize_steps

    raw = {"tool": tool, "model": PREFIX + endpoint, "arguments": {"prompt": "poster", **args}}
    [step] = normalize_steps([raw])
    assert "model" not in raw["arguments"] and "svg_blocked" not in step
    model, inputs = canvas.quote_route(tool, step["arguments"], catalog=CATALOG)
    assert model == PREFIX + actual
    assert inputs.get("resolution") == tier
    if actual in ("edit", "text-to-vector"):
        assert inputs["images"] == ["ref-1"]
    if tool == "split_layers":
        assert inputs["layers"] == 5


async def test_mask_locks_ratio_and_uses_one_reference_slot():
    model = PREFIX + "edit"
    args = dict(prompt="redraw", images=[IMAGE] * 13, mask_image=IMAGE, width=1200, height=900,
                background="transparent", output_format="png")
    body = await wavespeed.build_payload(None, schema("edit"), args, model)
    price = await wavespeed.priced_inputs(model, args)
    assert body["mask_image"] == IMAGE and price["mask_image"] == "mask-1"
    for fields in (body, price):
        assert "aspect_ratio" not in fields
        assert fields["background"] == "transparent" and fields["output_format"] == "png"
    for change in ({"images": [IMAGE] * 14}, {"output_format": "jpeg"}, {"resolution": "16k"}):
        with pytest.raises(wavespeed.WaveSpeedError):
            await wavespeed.priced_inputs(model, {**args, **change})


def test_named_model_wins_over_dense_typography_only_when_requested():
    from ComfyArt.api.mcp_tools import canvas

    args = {"model": PREFIX + "text-to-image", "prompt": "brand guideline sheet", "refs": ["shape:mark"]}
    for words in ("请用香蕉三画规范页", "用 Nano Banana 3 出图", "用香蕉 3 做参考编辑", ""):
        selected = canvas.select_model("generate_image", args, user_text=words)
        quoted, _ = canvas.quote_route("generate_image", args, user_text=words, catalog=CATALOG)
        assert quoted == selected["edit_model"] == PREFIX + "edit"
        assert not selected["auto"]
    for words in ("做规范页", "用香蕉 3.1 画图", "不要用香蕉三", "别用香蕉三", "不用香蕉 3",
                  "不要用 Nano Banana 3", "禁用香蕉三", "Don't use Nano Banana 3"):
        selected = canvas.select_model("generate_image", args, user_text=words)
        assert selected["category"] == "dense_typography"


@pytest.mark.parametrize("endpoint,mode", [("text-to-image", "canny"), ("edit", "pose"), ("text-to-vector", "depth")])
def test_native_model_cannot_silently_become_structure_control(endpoint, mode):
    from ComfyArt.api.mcp_tools import canvas

    args = {"model": PREFIX + endpoint, "prompt": "poster", "refs": ["shape:mark"], "ref_modes": [mode]}
    choice = canvas.select_model("generate_image", args)
    model, inputs = canvas.quote_route("generate_image", args, catalog=CATALOG)
    assert model == "" and inputs["param_blocked"] == choice["block"]
    assert choice["block"]["submitted"] is False and mode in choice["block"]["error"]


@pytest.mark.parametrize("vector", [False, True])
def test_native_reference_limit_before_pricing_and_dispatch(vector):
    from ComfyArt.api.mcp_tools import canvas

    args = {"model": PREFIX + ("text-to-vector" if vector else "text-to-image"), "prompt": "poster",
            "refs": ["shape:sample"] * (15 if vector else 14)}
    if vector:
        args["output_format"] = "svg"
    else:
        args["base"] = "shape:base"
    choice = canvas.select_model("generate_image", args)
    model, inputs = canvas.quote_route("generate_image", args, catalog=CATALOG)
    assert model == "" and inputs["param_blocked"] == choice["block"]
    assert choice["block"]["submitted"] is False and "14" in choice["block"]["error"]
    args["refs"].pop()
    model, inputs = canvas.quote_route("generate_image", args, catalog=CATALOG)
    assert model == PREFIX + ("text-to-vector" if vector else "edit")
    assert len(inputs["images"]) == 14


async def test_overflow_skips_only_the_affected_plan_step():
    from ComfyArt.api.mcp_tools.canvas import quote_route
    from ComfyArt.bot.plan_quote import build_quote

    priced = []

    async def price(model, inputs):
        priced.append((model, len(inputs["images"])))
        return 0.05

    steps = [{"tool": "generate_image", "arguments": {
        "model": PREFIX + "text-to-image", "prompt": "collage", "refs": ["shape:item"] * n,
    }} for n in (15, 14)]
    quote = await build_quote(steps, "en", threshold=0, pricer=price, router=quote_route, models_for=lambda _: [])
    assert priced == [(PREFIX + "edit", 14)]
    assert quote.lines[0].reason == "param_blocked" and quote.lines[0].units == 0
    assert quote.lines[1].amount == 0.05 and quote.units == 1


@pytest.mark.parametrize("refs", [[], ["shape:photo"]])
def test_single_output_requires_independent_compositions(refs):
    from ComfyArt.api.mcp_tools import canvas

    args = {"prompt": "Three posters", "model": PREFIX + "text-to-image", "refs": refs, "count": 3}
    block = canvas.select_model("generate_image", args, catalog=CATALOG)["block"]
    assert block["kind"] == "singleOutput" and block["submitted"] is False
    assert "count=1" in block["error"] and args["count"] == 3
    assert canvas.quote_route("generate_image", args, catalog=CATALOG) == ("", {"param_blocked": block})


async def test_transparent_png_reaches_pricing_and_dispatch(monkeypatch):
    from ComfyArt.api.mcp_tools import canvas
    from ComfyArt.bot.plan_quote import build_quote

    args = dict(model=PREFIX + "text-to-image", prompt="An enamel pin", background="transparent")
    planned, sent = [], []

    async def price(model, fields):
        planned.append((model, fields["background"], fields["output_format"]))
        return 0.05

    async def capture(action, fields, *args, **kwargs):
        sent.append((fields.get("edit_model") or fields["model"], fields["background"], fields["output_format"]))
        return {"ids": ["shape:result"]}

    monkeypatch.setattr(canvas, "submit_command", capture)
    cases = [args, dict(args, refs=["shape:base"]), dict(args, output_format="jpeg"), dict(args, opaque_output=True)]
    quote = await build_quote([{"tool": "generate_image", "arguments": case} for case in cases],
                              "en", threshold=0, pricer=price, router=canvas.quote_route, models_for=lambda _: [])
    assert quote.units == 2
    for case in cases:
        result = await canvas._relay_run("generate_image", dict(case), "", 1)
        if case in cases[2:]:
            assert result["kind"] == "transparentBackgroundConflict" and not result["submitted"]
    assert sent == planned == [(PREFIX + endpoint, "transparent", "png") for endpoint in ("text-to-image", "edit")]


def _alpha_png(alpha):
    from io import BytesIO

    from PIL import Image

    image = Image.new("RGBA", alpha.size)
    image.putalpha(alpha)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def test_alpha_geometry_measures_bounds_and_largest_enclosed_hole():
    from PIL import Image, ImageDraw

    from ComfyArt.api.image_delivery import alpha_geometry

    alpha = Image.new("L", (10, 8))
    draw = ImageDraw.Draw(alpha)
    draw.rectangle((1, 1, 8, 6), fill=255)
    draw.rectangle((3, 2, 4, 4), fill=0)
    alpha.putpixel((4, 4), 127)
    alpha.putpixel((2, 1), 0)  # Open to the edge and diagonal to the larger hole.
    alpha.putpixel((7, 5), 0)  # A smaller enclosed hole.
    alpha.putpixel((0, 3), 127)
    alpha.putpixel((9, 4), 128)

    result = alpha_geometry(_alpha_png(alpha))
    assert result["status"] == "cutout"
    assert result["bounds_px"] == [1, 1, 9, 6]
    assert result["width_pct"] == pytest.approx(90)
    assert result["height_pct"] == pytest.approx(75)
    assert result["largest_hole_pct"] == pytest.approx(6.25)


@pytest.mark.parametrize("alpha,status", [(255, "opaque"), (0, "empty"), (127, "translucent")])
def test_alpha_geometry_omits_measurements_without_a_cutout(alpha, status):
    from PIL import Image

    from ComfyArt.api.image_delivery import alpha_geometry

    result = alpha_geometry(_alpha_png(Image.new("L", (3, 2), alpha)))
    assert result["status"] == status
    assert {"bounds_px", "width_pct", "height_pct", "largest_hole_pct"}.isdisjoint(result)


def test_alpha_geometry_never_hides_a_later_failure(monkeypatch):
    from ComfyArt.bot import local_llm

    items = [{"id": "a", "status": "done", "alpha_geometry": {"status": "opaque"}},
             {"id": "b", "status": "failed", "error": "timeout"}]
    text = json.dumps({"results": items})
    del items[0]["alpha_geometry"]
    monkeypatch.setattr(local_llm, "TOOL_RESULT_CAP", len(json.dumps({"results": items})))
    assert json.loads(local_llm.cap_tool_result(text, "wait_generation", {}, "en"))["results"] == items
