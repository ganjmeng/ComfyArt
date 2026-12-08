"""#1150 next tip: tech ruling for the size-locked canvas call. Offline, $0, no key, no network.

Ruling under test
  R1  a size-locked generate_image in canvas._relay_run loads the catalog with `await wavespeed.catalog()`,
      inside the same try/except as the EXACT_SKILLS branch (not cached_models())
  R2  cache empty + catalog reachable (mocked) -> a row whose schema cannot reach the locked ratio within +-1% is skipped
  R3  catalog fetch fails -> main's pick is kept, nothing raises, model_choice.reason says
      'catalog unavailable, ratio not verified' (or equivalent)
  R4  real logo briefs (design a logo / 字标设计) still go to the logo row
Everything runs through the real canvas._relay_run and the real wavespeed.catalog(); only the HTTP fetch
(`wavespeed._fetch_models`) and the final submit_command are replaced. Recraft's schema is the repo's own
catalog fixture (aspect_ratio enum 1:1, 16:9, 9:16, 4:3, 3:4).
"""
from __future__ import annotations

import json
import pathlib
import re

import aiohttp
import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
RECRAFT = "recraft-ai/recraft-v3"
ANCHOR = (
    "Premium editorial product still-life for a high-end specialty coffee equipment brand. Two hero products together "
    "on a dark textured concrete plinth: a matte black gooseneck pour-over kettle with a slim temperature-control handle "
    "and a small digital dial, and a matte black cylindrical hand grinder with a brushed stainless steel crank and "
    "knurled body. Minimal dark industrial art direction, low-key single soft light from the upper left, deep charcoal "
    "background with a subtle gradient, fine dust-free surfaces, crisp specular highlights along the metal edges, "
    "shallow depth of field, restrained negative space, no props clutter, no people. A small clean engraved wordmark "
    "\"KuroBrew\" on the kettle body. Photographic still life, medium format quality, 3:2 horizontal composition with the "
    "kettle slightly forward and the grinder behind it."
)
LOCK_3_2 = {"size_lock": True, "width": 2048, "height": 1366, "ratio": "3:2"}
LOCK_1_1 = {"size_lock": True, "width": 1024, "height": 1024, "ratio": "1:1"}
# phrasing the text rule misses (see the #1150 26bfaa00 report): only the +-1% ratio rule can save it
GAP = 'Matte black kettle on a stone plinth, soft light, no props. A wordmark "KuroBrew" printed on the kettle body. Photographic still life.'


@pytest.fixture(scope="module")
def subset():
    return json.loads((ROOT / "tests/fixtures/wavespeed_catalog_subset.json").read_text())


class Rig:
    def __init__(self, monkeypatch, subset):
        from ComfyArt.api import wavespeed
        from ComfyArt.api.mcp_tools import canvas
        self.ws, self.canvas = wavespeed, canvas
        self.fetches = 0
        self.submitted: list[dict] = []
        self.mode = "ok"
        self.exc: BaseException = aiohttp.ClientError("boom")
        monkeypatch.setitem(wavespeed._catalog, "models", {})        # cache empty
        monkeypatch.setitem(wavespeed._catalog, "at", 0.0)
        wavespeed._catalog.pop("stale", None)
        monkeypatch.setattr(wavespeed, "_headers", lambda: {})
        rig = self

        async def fetch(session):
            rig.fetches += 1
            if rig.mode == "fail":
                raise rig.exc
            return dict(subset)
        monkeypatch.setattr(wavespeed, "_fetch_models", fetch)

        async def submit(action, args, project, timeout, chat=""):
            rig.submitted.append(dict(args))
            return {"ids": ["shape:x"], "model": args.get("model") or "default-model"}
        monkeypatch.setattr(canvas, "submit_command", submit)

    async def run(self, args):
        res = await self.canvas._relay_run("generate_image", dict(args), None, 5.0)
        assert self.submitted, f"nothing was submitted: {res!r}"
        sent = self.submitted[-1]
        choice = sent.get("model_choice") or {}
        return sent, choice


@pytest.fixture
def rig(monkeypatch, subset):
    return Rig(monkeypatch, subset)


def _picked(sent, choice):
    return sent.get("model") or choice.get("model") or ""


# ---- R1 ---------------------------------------------------------------------------------------
async def test_r1_size_locked_call_fetches_the_catalog(rig):
    sent, choice = await rig.run({"prompt": "design a logo", **LOCK_3_2})
    assert rig.fetches == 1, "a size-locked canvas call did not await wavespeed.catalog() (cold cache)"


async def test_r1_unlocked_call_does_not_fetch(rig):
    await rig.run({"prompt": "a cup of coffee on a table"})
    assert rig.fetches == 0, "an unlocked Auto call must not pay for a catalog fetch"


async def test_r1_the_second_locked_call_uses_the_warm_cache(rig):
    await rig.run({"prompt": "design a logo", **LOCK_3_2})
    await rig.run({"prompt": "design a logo", **LOCK_3_2})
    assert rig.fetches == 1


# ---- R2 ---------------------------------------------------------------------------------------
async def test_r2_unreachable_ratio_skips_recraft_with_an_empty_cache(rig):
    sent, choice = await rig.run({"prompt": "design a logo", **LOCK_3_2})
    assert _picked(sent, choice) != RECRAFT, (sent.get("model"), choice)
    assert RECRAFT in choice["reason"]["en"] and "1%" in choice["reason"]["en"], choice["reason"]


async def test_r2_the_1124_anchor_does_not_go_to_recraft_with_an_empty_cache(rig):
    sent, choice = await rig.run({"prompt": ANCHOR, "ratio": "3:2", "skill": "premium-website", "count": 1})
    assert _picked(sent, choice) != RECRAFT, (sent.get("model"), choice)
    assert choice.get("category") != "logo"


async def test_r2_a_phrasing_the_text_rule_misses_is_still_caught_by_the_ratio_rule(rig):
    sent, choice = await rig.run({"prompt": GAP, **LOCK_3_2})
    assert _picked(sent, choice) != RECRAFT, (sent.get("model"), choice)


async def test_r2_a_ratio_recraft_can_hit_keeps_the_logo_row(rig):
    sent, choice = await rig.run({"prompt": "design a logo", **LOCK_1_1})
    assert choice.get("category") == "logo" and _picked(sent, choice) == RECRAFT, choice


# ---- R3 ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("exc", [aiohttp.ClientError("down"), TimeoutError("slow"), RuntimeError("weird")])
async def test_r3_catalog_failure_keeps_mains_pick_and_says_so(rig, exc):
    rig.mode, rig.exc = "fail", exc
    sent, choice = await rig.run({"prompt": "design a logo", **LOCK_3_2})   # must not raise
    assert rig.fetches >= 1
    assert _picked(sent, choice) == RECRAFT and choice.get("category") == "logo", choice  # main's pick
    en, zh = choice["reason"]["en"], choice["reason"]["zh"]
    assert re.search(r"catalog unavailable.{0,20}ratio not verified", en, re.I), en
    assert zh and zh != en and zh != "这是 Logo / 图标 / 矢量风格任务", zh   # the zh copy carries the note too


async def test_r3_failure_on_an_unrelated_prompt_does_not_error_either(rig):
    rig.mode = "fail"
    sent, choice = await rig.run({"prompt": "a cup of coffee on a table", **LOCK_3_2})
    assert sent  # nothing raised


async def test_r3_the_stale_cache_is_used_when_the_refresh_fails(rig, subset, monkeypatch):
    """catalog() falls back to a stale cache on failure: ratio data is still there, so the skip still applies."""
    monkeypatch.setitem(rig.ws._catalog, "models", dict(subset))
    monkeypatch.setitem(rig.ws._catalog, "at", 1.0)  # long expired
    rig.mode = "fail"
    sent, choice = await rig.run({"prompt": "design a logo", **LOCK_3_2})
    assert _picked(sent, choice) != RECRAFT


# ---- R4 ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("prompt", ["design a logo", "字标设计", "Design a logo for a coffee roaster", "字标设计，咖啡品牌"])
async def test_r4_logo_briefs_still_go_to_the_logo_row_unlocked(rig, prompt):
    sent, choice = await rig.run({"prompt": prompt})
    assert choice.get("category") == "logo" and _picked(sent, choice) == RECRAFT, choice
    assert rig.fetches == 0


@pytest.mark.parametrize("prompt", ["design a logo", "字标设计"])
async def test_r4_logo_briefs_locked_to_a_reachable_ratio(rig, prompt):
    sent, choice = await rig.run({"prompt": prompt, **LOCK_1_1})
    assert choice.get("category") == "logo" and _picked(sent, choice) == RECRAFT, choice
