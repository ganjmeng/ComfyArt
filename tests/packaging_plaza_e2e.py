"""#1047 e2e helpers. Real clicks only. No React fiber / setRunning dispatch.

Plaza Try / cover (no template) goes to composer chip + brief, not SkillRunDialog.

The only production click that can pass a collection template into SkillRunDialog is
Home `home-featured-card` → `trySkill(s, p?.id ?? null)` when `data-preset` is set.
Packaging `featured` is `feedCovers`, so `skillFeaturedCases` pushes `preset: null`.
Those cards have no `data-preset` and click the same as plaza Try: composer, not the dialog.
Skills wall Try/cover, home skill row, and starter suggest never pass a preset.
Dialog `skill-run-preset` tiles exist only after the dialog is already open.
Collection card `2quhxk9auark` is a different entry and is not the plaza default.
`?skill=&preset=` attaches the composer and does not open SkillRunDialog.

So there is currently no user click that opens packaging SkillRunDialog. These helpers
assert that fact on the real tiles. They do not open the dialog to make later asserts pass.
`hasSkillDialog(skill, 'eco')` stays true and is covered by unit tests
(`tests/test_packaging_plaza_1047.py`). $0. No paid keys."""
from __future__ import annotations

PACKAGING = "packaging-design-director"


async def assert_plaza_composer(pg, sid=PACKAGING, lang="zh"):
    """No-template start: empty project, composer chip + brief, no SkillRunDialog."""
    chip = pg.get_by_test_id("composer-skill-chip")
    await chip.wait_for(timeout=20000)
    text = await chip.inner_text()
    want = "包装设计" if lang == "zh" else "Packaging Design"
    assert want in text, (lang, text)
    await pg.locator(".ca-composer__input").wait_for(timeout=10000)
    assert await pg.locator(f'[data-testid="skill-run-dialog"][data-skill="{sid}"]').count() == 0
    assert await pg.get_by_test_id("skill-run-dialog").count() == 0
    assert await pg.get_by_test_id("skill-run-detail").count() == 0
    assert await pg.get_by_test_id("skill-form").count() == 0


async def back_to_home(pg):
    """Project page has no rail. Header logo → 首页/Home (`openView('home')`)."""
    featured = pg.get_by_test_id("home-featured-grid")
    if await pg.get_by_test_id("rail-home").count() == 0:
        await pg.locator(".ca-head__logo").wait_for(timeout=20000)
        await pg.locator(".ca-head__logo").click()
        item = pg.locator(".ca-menu.ca-head__list .ca-menu__item").first
        await item.wait_for(timeout=10000)
        await item.click()
        await pg.get_by_test_id("rail-home").wait_for(timeout=20000)
    if await featured.count() == 0:
        await pg.get_by_test_id("rail-home").click()
    await featured.wait_for(timeout=20000)


async def back_to_skills_wall(pg):
    """Return to the Skills wall. From a project, go home first, then rail Skills."""
    rail = pg.get_by_test_id("rail-skills")
    if await rail.count() == 0:
        await back_to_home(pg)
        rail = pg.get_by_test_id("rail-skills")
        await rail.wait_for(timeout=20000)
    await rail.click()
    await pg.get_by_test_id("skills-wall").wait_for(timeout=20000)


def _featured_cards(pg, sid=PACKAGING):
    return pg.locator(f'[data-testid="home-featured-card"][data-skill="{sid}"]')


async def assert_packaging_featured_has_no_preset(pg, sid=PACKAGING):
    """Home 精选 packaging cards are feed covers. None carries a collection template id."""
    await back_to_home(pg)
    cards = _featured_cards(pg, sid)
    await cards.first.wait_for(timeout=20000)
    n = await cards.count()
    assert n >= 1, n
    presets = []
    for i in range(n):
        presets.append(await cards.nth(i).get_attribute("data-preset"))
    assert all(not (p or "").strip() for p in presets), presets
    return n


async def click_packaging_featured_goes_to_composer(pg, sid=PACKAGING, lang="zh"):
    """Click the real home 精选 tile. Same as plaza Try: composer, not SkillRunDialog."""
    await assert_packaging_featured_has_no_preset(pg, sid)
    last = None
    for _ in range(5):
        card = _featured_cards(pg, sid).first
        await card.wait_for(state="visible", timeout=20000)
        try:
            await card.click(timeout=10000)
            last = None
            break
        except Exception as e:  # waterfall may remount the card between wait and click
            last = e
            await pg.wait_for_timeout(300)
    if last is not None:
        raise last
    await assert_plaza_composer(pg, sid, lang)
