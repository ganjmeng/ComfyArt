"""#687 e2e (mock only, $0): the live skill dialogs render the hard-coded Lovart field spec (tests/lovart_fields_687.py)
— keys, types, required stars, upload kind, maxlength, label and EN placeholder copy — in zh-light and en-dark.
QA687_SHOTS=/dir writes skill-fields-<id>-<lang>-<theme>.png for every changed dialog."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from test_e2e_comment_edit import app_url, mock_ws  # noqa: F401  (fixtures)
from tests.lovart_fields_687 import CHANGED, SPEC

pw = pytest.importorskip("playwright.async_api")
ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(not any((ROOT / "dist").glob("*")), reason="needs built dist/")
SHOTS = os.environ.get("QA687_SHOTS")
READ = """dlg => [...dlg.querySelectorAll('[data-testid="skill-run-field"]')].map(f => {
  const box = f.closest('.ca-skillrun__field'); const lab = box.querySelector('.ca-skillform__label')
  const inp = f.matches('input,textarea,select') ? f : null
  return { key: f.dataset.key, type: f.dataset.type, required: f.getAttribute('aria-required') === 'true',
    accept: f.dataset.type === 'image' ? f.dataset.accept : null, star: !!lab.querySelector('.ca-skillrun__req'),
    max: inp && inp.maxLength > 0 ? inp.maxLength : null, label: lab.childNodes[0].textContent,
    ph: inp ? inp.getAttribute('placeholder') || null : null,
    fileAccept: box.querySelector('input[type=file]')?.getAttribute('accept') ?? null }
})"""


async def _page(p, lang, theme):
    browser = await p.chromium.launch()
    pg = await (await browser.new_context(viewport={"width": 1440, "height": 900})).new_page()
    await pg.add_init_script(f"localStorage.setItem('comfyart.lang','{lang}');localStorage.setItem('comfyart.theme','{theme}')")
    return browser, pg


async def _check(pg, sid, lang):
    card = pg.locator(f'[data-testid="skills-wall"] [data-testid="skills-wall-card"][data-skill="{sid}"]')
    await card.scroll_into_view_if_needed()
    await card.hover()
    await card.get_by_test_id("skills-card-try").click()
    if sid == "packaging-design-director":
        # #1047 plaza default is composer chip + brief. Home 精选 packaging cards have no data-preset,
        # so a real click also goes to composer and does not open SkillRunDialog. Do not fiber-open
        # the #979 form. Collection form still exists and is covered by unit tests.
        from tests.packaging_plaza_e2e import (
            assert_plaza_composer, back_to_skills_wall, click_packaging_featured_goes_to_composer,
        )
        await assert_plaza_composer(pg, sid, lang)
        await click_packaging_featured_goes_to_composer(pg, sid, lang)
        await back_to_skills_wall(pg)
        return None
    if sid in ("logo-material-explorer", "character-sheet-design", "meta-ads-creative-director", "product-tvc-advertisement-generator", "mobile-app-visual-design", "rednote-cover-maker", "poster-differentiated-compiler", "marketing-campaign-generator", "style-transfer", "web-product-visual-design", "person-swap", "commerce-strategist", "lifestyle-scene", "taobao-product", "logo-animation", "cover-design-director", "interior-architectural-visualization", "motion-poster-generator"):
        # #1052 / #1054 / #1056 / #1060 / #1062 / #1064 / #1066 / #1069 / #1073 / #1075 / #1078 / #1080 / #1081 / #1084 / #1127 / #1137 / #1125 plaza default is composer chip + brief (no SkillRunDialog).
        from tests.packaging_plaza_e2e import back_to_skills_wall
        chip = pg.get_by_test_id("composer-skill-chip")
        await chip.wait_for(timeout=20000)
        text = await chip.inner_text()
        wants = {
            "logo-material-explorer": ("标志材质探索器", "Logo Material Explorer"),
            "character-sheet-design": ("角色设定表", "Character Sheet Design"),
            "meta-ads-creative-director": ("Meta广告创意", "Meta Ads Creative"),
            "product-tvc-advertisement-generator": ("产品广告片", "Product TVC Advertisement"),
            "mobile-app-visual-design": ("移动应用视觉设计", "Mobile APP Visual Design"),
            "rednote-cover-maker": ("小红书封面制作器", "RedNote Cover Maker"),
            "poster-differentiated-compiler": ("海报设计", "Poster Design"),
            "marketing-campaign-generator": ("营销活动生成器", "Marketing Campaign Generator"),
            "style-transfer": ('自适应风格迁移导演', 'Adaptive Style Transfer Director'),
            "web-product-visual-design": ('Web 产品视觉设计', 'Web Product Visual Design'),
            "cover-design-director": ("封面设计", "Cover Design Director"),
            "logo-animation": ("LOGO动画视频", "Logo Animation Video"),
            "interior-architectural-visualization": ("室内与建筑可视化", "Interior & Architectural Visualization"),
            "motion-poster-generator": ("动态海报", "Motion Poster"),
            "lifestyle-scene": ('电商生活场景设计师', 'E-commerce Lifestyle Scene Designer'),
            "taobao-product": ("淘宝商品视觉", "Taobao Product Visuals"),
            "person-swap": ('电商三图换人', 'E-commerce 3-Image Person Swap'),
            "commerce-strategist": ('电商视觉策略师', 'Commerce Visual Strategist'),
        }
        want = wants[sid][0 if lang == "zh" else 1]
        assert want in text, (lang, text)
        await pg.locator(".ca-composer__input").wait_for(timeout=10000)
        assert await pg.locator(f'[data-testid="skill-run-dialog"][data-skill="{sid}"]').count() == 0
        await back_to_skills_wall(pg)
        return None
    else:
        dlg = pg.locator(f'[data-testid="skill-run-dialog"][data-skill="{sid}"]')
        await dlg.wait_for(timeout=10000)
    if sid == "brand-identity-director":
        # #1019 opens with no industry template. The #748 template form returns after a tile click.
        opened = await dlg.evaluate(READ)
        assert [g["key"] for g in opened] == ["user_requirement", "user_image"], sid
        brief, image = opened
        assert (brief["type"], brief["required"], brief["star"], brief["max"]) == ("textarea", True, True, 500), brief
        assert (image["type"], image["required"], image["star"]) == ("image", False, False), image
        assert brief["label"] == ("品牌需求" if lang == "zh" else "Brand brief"), brief["label"]
        assert image["label"] == ("参考图" if lang == "zh" else "Reference image"), image["label"]
        if lang == "en":
            assert brief["ph"] == "Brand name, category, and the visual system you want", brief["ph"]
        await dlg.get_by_test_id("skill-run-preset").first.click()
    got = await dlg.evaluate(READ)
    want = SPEC[sid]
    assert [g["key"] for g in got] == [w[0] for w in want], sid
    for g, (key, typ, req, acc, mx, zh, en, ph_en) in zip(got, want):
        assert (g["type"], g["required"], g["star"], g["accept"], g["max"]) == (typ, req, req, acc, mx), (sid, key, g)
        assert g["label"] == (zh if lang == "zh" else en), (sid, key, g["label"])
        if lang == "en":
            assert g["ph"] == ph_en, (sid, key, g["ph"])
        if typ == "image":
            assert g["fileAccept"] == ("video/*" if acc == "video" else "image/*"), (sid, key)
    go = pg.get_by_test_id("skill-run-go")
    assert await go.evaluate("b => !b.disabled"), sid  # #748: template-class shows aria-disabled look but stays clickable; #687: Start always clickable; validation runs on click
    assert await dlg.get_by_test_id("skill-run-field-error").count() == 0, sid  # no errors on open
    if sid == "motion-poster-generator":
        assert await dlg.get_by_test_id("skill-run-preset").count() == 2  # #748 raw: 海报动效 + 首尾帧动画
        from tests.lovart_fields_687 import MOTION_TITLE
        assert MOTION_TITLE[lang] in await dlg.inner_text()
    return dlg


@pytest.mark.parametrize("lang,theme", [("zh", "light"), ("en", "dark")])
async def test_skill_dialog_fields_match_lovart_687(app_url, lang, theme):  # noqa: F811
    async with pw.async_playwright() as p:
        browser, pg = await _page(p, lang, theme)
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.goto(app_url)
        await pg.get_by_test_id("rail-skills").click()
        await pg.get_by_test_id("skills-wall").wait_for()
        for sid in [*CHANGED, "product-tvc-advertisement-generator", "cover-design-director", "universal-multi-angle-grid", "logo-animation", "taobao-product"]:
            dlg = await _check(pg, sid, lang)
            if dlg is None:
                continue  # packaging: real clicks already restored the skills wall; no dialog to close
            if SHOTS and sid in CHANGED:
                Path(SHOTS).mkdir(parents=True, exist_ok=True)
                await pg.wait_for_timeout(700)
                await pg.screenshot(path=str(Path(SHOTS) / f"skill-fields-{sid}-{lang}-{theme}.png"))
            await pg.keyboard.press("Escape")
            await dlg.wait_for(state="detached")
        assert not errors, errors
        await browser.close()


async def test_motion_featured_is_poster_stills_806(app_url):  # noqa: F811
    from tests.lovart_fields_687 import MOTION_FEATURED_806, MOTION_FEATURED_REMOVED
    async with pw.async_playwright() as p:
        browser, pg = await _page(p, "zh", "light")
        await pg.goto(app_url)
        await pg.get_by_test_id("home-featured-card").first.wait_for()
        html = await pg.content()
        assert MOTION_FEATURED_REMOVED not in html
        for url in MOTION_FEATURED_806:
            assert url in html, url
        await browser.close()


async def test_old_draft_and_link_keys_open_empty_687(app_url):  # noqa: F811
    """#687 decision: no old→new mapping. A stored old-key draft and an old-key link must not throw, must not lose existing content (stored draft kept intact); dialogs open empty."""
    import json
    from tests.lovart_fields_687 import OLD_KEYS_687
    async with pw.async_playwright() as p:
        browser, pg = await _page(p, "en", "dark")
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        await pg.add_init_script("localStorage.setItem('comfyart.skillDraft.brand', " + json.dumps(json.dumps(OLD_KEYS_687["brand-identity-director"])) + ")")
        qs = "&".join(f"{k}=x" for k in [*OLD_KEYS_687["brand-identity-director"], *OLD_KEYS_687["motion-poster-generator"]])
        await pg.goto(app_url + "?" + qs)
        await pg.get_by_test_id("rail-skills").click()
        await pg.get_by_test_id("skills-wall").wait_for()
        for sid in ("brand-identity-director", "motion-poster-generator"):
            dlg = await _check(pg, sid, "en")
            if dlg is None:
                # #1125: motion plaza Try is composer chip + brief. Old query keys must not throw.
                assert sid == "motion-poster-generator"
                assert await pg.get_by_test_id("skill-run-dialog").count() == 0
                continue
            vals = await dlg.evaluate("""d => [...d.querySelectorAll('[data-testid="skill-run-field"]')].map(f =>
                [f.dataset.key, f.matches('input,textarea') ? f.value : (f.querySelector('img,video') ? 'media' : '')])""")
            assert vals == [[k, ""] for k, *_ in SPEC[sid]], (sid, vals)
            await pg.keyboard.press("Escape")
            await dlg.wait_for(state="detached")
        # nothing is lost: the stored old draft is left intact (not wiped / rewritten) after opening the dialogs
        kept = await pg.evaluate("localStorage.getItem('comfyart.skillDraft.brand')")
        assert kept is not None and json.loads(kept) == OLD_KEYS_687["brand-identity-director"], kept
        # old-key ?skill= handoff link: lands in a project without throwing
        await pg.goto(app_url + "?skill=brand&mode=agent&ask=Old%20brand&brandInfo=Old&brandAssets=%2Fview%3Ff%3Dold.png")
        await pg.wait_for_timeout(1500)
        assert not errors, errors
        await browser.close()


async def test_motion_plaza_try_opens_composer_not_dialog_1125(app_url):  # noqa: F811
    """#1125: plaza Try enters a blank canvas with the skill chip. It does not open SkillRunDialog."""
    async with pw.async_playwright() as p:
        browser, pg = await _page(p, "zh", "light")
        await pg.goto(app_url)
        await pg.get_by_test_id("rail-skills").click()
        await pg.get_by_test_id("skills-wall").wait_for()
        dlg = await _check(pg, "motion-poster-generator", "zh")
        assert dlg is None
        assert await pg.get_by_test_id("skill-run-dialog").count() == 0
        if SHOTS:
            await pg.screenshot(path=str(Path(SHOTS) / "skill-fields-motion-plaza-composer-zh-light.png"))
        await browser.close()


@pytest.mark.parametrize("lang,theme", [("zh", "light"), ("en", "dark")])
async def test_brief_preserves_overflow_until_edited(app_url, mock_ws, lang, theme):  # noqa: F811
    async with pw.async_playwright() as p:
        browser, pg = await _page(p, lang, theme)
        try:
            await pg.goto(app_url + "?view=skills")
            card = pg.locator('[data-testid="skills-wall-card"][data-skill="brand-identity-director"]')
            await card.hover()
            await card.get_by_test_id("skills-card-try").click()
            dlg = pg.get_by_test_id("skill-run-dialog")
            field = dlg.locator('textarea[data-key="user_requirement"]')
            start = dlg.get_by_test_id("skill-run-go")
            assert await field.get_attribute("maxlength") == "500"
            tail = "只交付可编辑图层。" if lang == "zh" else "Keep editable layers."
            prefix = "设计" if lang == "zh" else "AB"
            draft = prefix * 249 + "🌿" + tail
            await field.focus()
            await pg.keyboard.insert_text(draft)
            assert await field.input_value() == draft
            assert await field.get_attribute("aria-invalid") == "true"
            assert await start.get_attribute("aria-disabled") == "true"
            assert f"{500 + len(tail)} / 500" in await dlg.get_by_role("alert").inner_text()
            await start.evaluate("button => button.click()")
            assert await field.input_value() == draft
            assert await field.evaluate("e => e === document.activeElement")
            # Keep the last instruction by removing the same number of UTF-16 units at the start.
            await field.evaluate("(e,n) => e.setSelectionRange(0,n)", len(tail))
            await field.press("Backspace")
            assert await field.get_attribute("aria-invalid") is None
            await start.click()
            composer = pg.locator(".ca-composer__input")
            label = "品牌需求" if lang == "zh" else "Brand brief"
            await pw.expect(composer).to_have_value(f"{label}: {draft[len(tail):]}")
            assert not mock_ws["quotes"] and not mock_ws["submits"]
        finally:
            await browser.close()
