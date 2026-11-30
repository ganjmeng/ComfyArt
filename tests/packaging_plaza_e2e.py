"""#1047 e2e helpers. Plaza Try (no template) goes to composer chip + brief, not SkillRunDialog.
An explicit collection template still opens SkillRunDialog via the same call as Home.trySkill(s, preset)
and Skills tryCard-with-preset: setRunning({ id, preset }). Packaging home featured uses feed covers
(preset null), so the wall has no data-preset tile to click. Do not open the dialog with plaza Try
and do not pass preset null (that would select eco and look like the rejected plaza five-template dialog).

Plaza Try does newProject({ skill }), which leaves the home shell (no rail). Return to the Skills
page the same way a user does from a project: header logo → 首页/Home (openView('home')), then rail Skills.
$0. No paid keys."""
from __future__ import annotations

PACKAGING = "packaging-design-director"

# Skills() hooks: tab, chip, skills, favs, usageMap, menu, importing, menuRef, running (= index 8).
# Production dist minifies the function name, so identify Skills as the function component
# that owns [data-testid="skills-page"], not by t.name === 'Skills'.
_OPEN_COLLECTION = """([sid, preset]) => {
  const el = document.querySelector('[data-testid="skills-page"]');
  if (!el) return 'no-page';
  const fk = Object.keys(el).find((k) => k.startsWith('__reactFiber$'));
  if (!fk) return 'no-fiber';
  let f = el[fk];
  while (f && typeof f.type !== 'function') f = f.return;
  if (!f) return 'no-fn-fiber';
  let m = f.memoizedState;
  let i = 0;
  while (m) {
    if (i === 8 && m.queue && typeof m.queue.dispatch === 'function') {
      m.queue.dispatch({ id: sid, preset });
      return 'ok';
    }
    m = m.next;
    i++;
  }
  return 'no-hook:' + i;
}"""


async def assert_plaza_composer(pg, sid=PACKAGING, lang="zh"):
    """Try this skill with no template: empty project, composer chip + brief, no SkillRunDialog."""
    chip = pg.get_by_test_id("composer-skill-chip")
    await chip.wait_for(timeout=20000)
    text = await chip.inner_text()
    want = "包装设计" if lang == "zh" else "Packaging Design"
    assert want in text, (lang, text)
    await pg.locator(".ca-composer__input").wait_for(timeout=10000)
    assert await pg.locator(f'[data-testid="skill-run-dialog"][data-skill="{sid}"]').count() == 0
    assert await pg.get_by_test_id("skill-run-dialog").count() == 0


async def back_to_skills_wall(pg):
    """From a project composer there is no rail. Header logo → home, then rail Skills (openView)."""
    rail = pg.get_by_test_id("rail-skills")
    if await rail.count() == 0:
        await pg.locator(".ca-head__logo").wait_for(timeout=20000)
        await pg.locator(".ca-head__logo").click()
        item = pg.locator(".ca-menu.ca-head__list .ca-menu__item").first
        await item.wait_for(timeout=10000)
        await item.click()
        await rail.wait_for(timeout=20000)
    await rail.click()
    await pg.get_by_test_id("skills-wall").wait_for(timeout=20000)


async def open_collection_dialog(pg, sid=PACKAGING, preset="eco"):
    """Explicit collection template still opens SkillRunDialog. Must be on the Skills page."""
    await pg.get_by_test_id("skills-page").wait_for(timeout=10000)
    got = await pg.evaluate(_OPEN_COLLECTION, [sid, preset])
    assert got == "ok", got
    dlg = pg.locator(f'[data-testid="skill-run-dialog"][data-skill="{sid}"]')
    await dlg.wait_for(timeout=10000)
    return dlg
