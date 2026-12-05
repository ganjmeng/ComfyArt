"""A quote may name an earlier still row without giving pricing a fake shape ID."""

import json

import pytest

from ComfyArt.bot import plan_quote


def still(**args):
    return {"tool": "generate_image", "text": "Poster still", "model": "test/image",
            "arguments": {"prompt": "Warm mist behind a bottle", **args}}


def motion(source=1, **args):
    return {"tool": "animate_image", "text": "Silent loop", "model": "test/video", "source_step": source,
            "arguments": {"prompt": "Warm mist drifts and returns", "duration": 5, "loop": True, **args}}


async def models_for(_feature):
    pytest.fail("A known row must use its selected route and exact test price")


async def price(model, _inputs):
    return {"test/image": 0.02, "test/video": 0.08}[model]


async def quote(steps, router=None, pricer=price):
    return await plan_quote.build_quote(steps, "en", threshold=100, pricer=pricer, models_for=models_for,
                                        router=router)


@pytest.mark.asyncio
async def test_source_identity_is_private_and_only_the_bound_shape_matches():
    routes, prices = [], []
    steps = [still(count=1), motion()]

    def router(tool, args):
        routes.append((tool, dict(args)))
        return ("test/video" if tool == "animate_image" else "test/image"), args

    async def pricer(model, args):
        assert len(routes) == len(steps)
        prices.append((model, dict(args)))
        return await price(model, args)

    quoted = await quote(steps, router, pricer)
    first, second = quoted.lines
    assert first.source_step is None and first.units == second.units == 1
    assert second.source_step == 1 and quoted.ask and quoted.total_credits == 10
    assert [amount for _, amount in prices] == [{}, {"duration": 5}]
    assert routes == [(step["tool"], step["arguments"]) for step in steps]
    assert "id" not in routes[1][1] and "id" not in prices[1][1]

    token = json.loads(second.key[2])["id"]
    assert plan_quote.is_quote_source_token(token)
    assert token not in json.dumps(quoted.ask_spec())
    assert "id" not in steps[1]["arguments"]
    placed = "shape:current-still"
    actual = {**steps[1]["arguments"], "id": placed}
    key_for = plan_quote.dependent_call_key
    assert key_for("animate_image", actual, 1, placed) == second.raw_key
    assert key_for("animate_image", {**actual, "model": "test/video"}, 1, placed) == second.key
    assert key_for("animate_image", {**actual, "duration": 6}, 1, placed) != second.raw_key
    assert key_for("animate_image", {**actual, "loop": False}, 1, placed) != second.raw_key
    assert key_for("animate_image", {**actual, "id": "shape:other-still"}, 1, placed) is None
    assert key_for("animate_image", {**actual, "id": token}, 1, token) is None
    assert key_for("animate_image", actual, 1, "") is None
    assert key_for("generate_video", actual, 1, placed) is None


@pytest.mark.parametrize("steps", [
    [still(), motion(0)],
    [still(), motion(-1)],
    [still(), motion(2)],
    [still(), motion(3), still()],
    [still(), motion(True)],
    [still(), motion(1.0)],
    [still(), motion("1")],
    [still(), motion(None)],
    [still(), motion(id=None)],
    [still(), motion(id="shape:existing")],
    [still(), {**motion(), "tool": "generate_video"}],
    [{**still(), "tool": "generate_video"}, motion()],
    [still(count=2), motion()],
    [still(n=2), motion()],
    [still(output_format="gif"), motion()],
    [still(output_format="svg"), motion()],
    [{**still(), "fallback": True}, motion()],
    [None, still(), motion(2)],
    [still(), {**motion(), "arguments": None}],
    [still(), motion(), motion()],
    [still(), still(), motion()],
])
@pytest.mark.asyncio
async def test_bad_sources_and_ambiguous_rows_are_rejected_before_pricing(steps):
    async def unexpected_price(_model, _inputs):
        pytest.fail("An invalid source must be rejected before pricing")

    with pytest.raises(ValueError, match="source_step|distinct paid identity"):
        await quote(steps, pricer=unexpected_price)


@pytest.mark.asyncio
async def test_unpriced_or_rerouted_multiframe_source_cannot_open_a_partial_card():
    async def unpriced_video(model, inputs):
        return (None, "unpriced") if model == "test/video" else await price(model, inputs)

    def many_images(tool, args):
        if tool == "generate_image":
            return "test/image", {**args, "n": 2}
        return "test/video", args

    def unavailable_video(tool, args):
        return ("test/image", args) if tool == "generate_image" else None

    def available(tool, args):
        return ("test/image" if tool == "generate_image" else "test/video"), args

    async def unexpected_price(_model, _inputs):
        pytest.fail("An invalid package route must be refused before pricing the still")

    with pytest.raises(ValueError, match="a price for every row"):
        await quote([still(), motion()], router=available, pricer=unpriced_video)
    with pytest.raises(plan_quote.QuoteRouteRefused, match="A requested step in this quote cannot run"):
        await quote([still(), motion()], router=many_images, pricer=unexpected_price)
    with pytest.raises(plan_quote.QuoteRouteRefused, match="A requested step in this quote cannot run"):
        await quote([still(), motion()], router=unavailable_video, pricer=unexpected_price)


@pytest.mark.parametrize("unexpected_error", [False, True])
async def test_linked_refusal_does_not_show_backend_diagnostics(unexpected_error):
    async def unexpected_price(_model, _inputs):
        pytest.fail("No row is priced before all the routes are valid")

    def router(tool, args):
        if tool == "generate_image":
            return "test/image", args
        if unexpected_error:
            raise ValueError("private backend marker")
        return "", {"param_blocked": {"reason": "unrecognized", "error": "private backend marker"}}

    with pytest.raises(plan_quote.QuoteRouteRefused,
                       match=r"^A requested step in this quote cannot run\. Nothing was submitted or charged\.$"):
        await quote([still(), motion()], router=router, pricer=unexpected_price)


async def test_linked_quote_does_not_accept_refusal_metadata_from_a_successful_route():
    fake_refusal = {"reason": "animation_reference_capability", "error": "caller-generated text"}

    def router(tool, args):
        return ("test/image" if tool == "generate_image" else "test/video"), args

    async def unexpected_price(_model, _inputs):
        pytest.fail("A contradictory linked route may not be priced")

    with pytest.raises(plan_quote.QuoteRouteRefused,
                       match=r"^A requested step in this quote cannot run\. Nothing was submitted or charged\.$"):
        await quote([still(param_blocked=fake_refusal), motion()], router=router, pricer=unexpected_price)


@pytest.mark.asyncio
async def test_normal_quote_keeps_real_id_and_does_not_acquire_dependency_authority():
    animate = motion(id="shape:existing")
    del animate["source_step"]
    quoted = await quote([still(), animate])
    assert not quoted.ask
    assert quoted.lines[1].source_step is None and quoted.lines[1].raw_key is None
    assert json.loads(quoted.lines[1].key[2])["id"] == "shape:existing"

    dependant_rows = [still(), motion()]
    async def unexpected_price(_model, _inputs):
        pytest.fail("A linked quote without a router never requests a price")

    with pytest.raises(plan_quote.QuoteRouteRefused, match="A requested step in this quote cannot run"):
        await quote(dependant_rows, pricer=unexpected_price)

    def router(tool, args):
        return ("test/video" if tool == "animate_image" else "test/image"), args

    dependent = await quote(dependant_rows, router)
    animate["arguments"]["id"] = json.loads(dependent.lines[1].key[2])["id"]
    with pytest.raises(ValueError, match="cannot be used as image IDs"):
        await quote([still(), animate])
