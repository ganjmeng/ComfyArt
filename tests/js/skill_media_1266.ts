import assert from 'node:assert/strict'
import { writeFile } from 'node:fs/promises'
import { strToU8, zipSync } from 'fflate'
import { Mat, type Editor } from 'tldraw'

import { LAYOUT_HANDLERS, measureContrast } from '../../src/botLayout'
import { BUILTIN_SKILLS, importZip, listedSkills, skillTool } from '../../src/skills'
import { createHash } from 'node:crypto'
import { checkPageActions, checkPageCopy, checkPageNavigation, checkPageTables, pageImageSlots } from '../../src/ui/HtmlEmbedFrame'
import { observeRead, requests, skillFiles, storedImages, textReads } from './skill_media_1266_store'

const firstPng = 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGMMtl3MwMDAxMDAwMDAAAAOPgE3qD3vhwAAAABJRU5ErkJggg=='
const secondPng = 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGN8sjaZgYGBiYGBgYGBAQAYGwH47ToGdAAAAABJRU5ErkJggg=='
const path = 'references/product.png'
const textPath = 'references/instructions.md'
const folder = (id: string) => `comfyart/skills/${id}`
type DirectoryPage = { skills: Array<{ id: string; name: string; custom: boolean }>; next_offset?: number | null }

async function directoryPages(args: Record<string, unknown>, first?: DirectoryPage) {
  const pages = [first ?? await skillTool({ action: 'list', ...args }) as DirectoryPage]
  let next = pages[0].next_offset
  while (next != null) {
    const page = await skillTool({ action: 'list', ...args, offset: next }) as DirectoryPage
    assert.ok(page.next_offset == null || page.next_offset > next)
    pages.push(page)
    next = page.next_offset
  }
  return pages
}

async function kit(png: string, text: string) {
  const zip = zipSync({
    'identity-kit/SKILL.md': strToU8('---\nname: Identity kit\n---\n\nUse the packaged product image.'),
    [`identity-kit/${textPath}`]: strToU8(text),
    [`identity-kit/${path}`]: Buffer.from(png, 'base64'),
  })
  const { skill } = await importZip(new File([new Uint8Array(zip)], 'identity-kit.zip'))
  return skill.id
}

async function main() {
  {
    const pixels = new Uint8ClampedArray(5 * 7 * 4)
    pixels[0] = 63
    pixels[(2 * 5 + 1) * 4 + 1] = 64
    pixels[(4 * 5 + 3) * 4 + 2] = 65
    assert.deepEqual(measureContrast(5, 7, '#000000', () => pixels), {
      contrast_margins_px: { left: 1, right: 1, top: 2, bottom: 2 },
      contrast_grid_pct: [[0, 0, 0], [0, 25, 0], [0, 0, 16.7]],
    })
    const blank = (width: number) => measureContrast(width, 4, '#000000', () => new Uint8ClampedArray(width * 16))
    assert.deepEqual(blank(2), { contrast_margins_px: null })
    assert.deepEqual(blank(4).contrast_grid_pct, Array(3).fill([0, 0, 0]))
  }
  {
    const href = 'https://events.example.org/join?a=1&b=2'
    const link = '<a id="join" href="https://events.example.org/join?a=1&amp;b=2">Join</a>'
    const check = (html: string) => checkPageActions(html, [{ id: 'join', href }])
    assert.equal(check(link), 1)
    const label = '<span style="display:none">Join</span>'
    assert.equal(check(link.replace('Join', label)), undefined)
    assert.equal(check(link.replace('Join', label + '<span>Register</span>')), 1)
    assert.equal(check('<div style="opacity: 0% !important; opacity: 1">' + link + '</div>'), undefined)
    assert.equal(check('<div style="opacity: 0; opacity: .8">' + link + '</div>'), 1)
    assert.equal(check('<div style="opacity:0/* intro */">' + link + '</div>'), undefined)
    assert.equal(check(`<div style="--example: '; opacity:0;'; /* label */ opacity:1">` + link + '</div>'), 1)
    assert.equal(check('<div style="font-size:0">' + link + '</div>'), undefined)
    assert.equal(check(link.replace('Join', '<span style="font-size:0!important;font-size:14px">Join</span>')), undefined)
    assert.equal(check('<div style="pointer-events: none">' + link + '</div>'), undefined)
    assert.equal(check(link.replace('<a ', '<a style="pointer-events:none;pointer-events:auto" ')), 1)
    for (const html of [link + link, link.replace('/join?', '/map?'), '<template>' + link + '</template>',
      '<details><summary>Info</summary>' + link + '</details>', link.replace('Join', ' ')]) {
      assert.throws(() => check(html), /Required action 1/)
    }
  }
  {
    const id = 'shape:handout'
    let layer = { id, type: 'ca-html', props: { html: '<p>日程</p>' } }
    const editor = {
      getCurrentPage: () => ({ id: 'page:one' }), getShape: () => layer, getPageShapeIds: () => new Set([id]),
    } as unknown as Editor
    const read = () => LAYOUT_HANDLERS.get_canvas(editor, { ids: [id], html_download: true }, () => {}, '')
    const bytes = Buffer.from('\uFEFF' + layer.props.html)
    assert.deepEqual(await read(), { page: 'page:one', html_download: {
      id, bytes: bytes.length, sha256: createHash('sha256').update(bytes).digest('hex'),
    } })
    const pending = read() as Promise<unknown>
    layer = { ...layer, props: { html: 'changed' } }
    await assert.rejects(pending, /changed/)
  }
  // Issue the references in brief order. The mobile layout can come first in the DOM.
  {
    const lead = '<head></head><body>📷'
    const portrait = '<img id="phone" data-skill-image="2" alt="Portrait">'
    const wide = '<img id="desktop" data-skill-image="1" alt="Wide">'
    const source = lead + portrait + wide
    const ids = ['desktop', 'phone']
    assert.deepEqual(pageImageSlots(source, 2, ids), pageImageSlots(source, 2))
    assert.throws(() => pageImageSlots(source, 2, [...ids].reverse()), /element_id/)
    assert.throws(() => pageImageSlots(source, 2, ['phone', 'phone']), /element_id/)
    assert.throws(() => pageImageSlots(source, 2, ['desktop']), /element_id/)
    assert.throws(() => pageImageSlots(source + '<span id="phone"></span>', 2, ids), /element_id/)
    assert.throws(() => pageImageSlots(source.replace('id="phone"', ''), 2, ids), /element_id/)
  }
  // Resolve by ordinal, even when the HTML order differs from the package image list.
  const top = '<head><meta charset="utf-8"></head><body>'
  const imageSlot = (n: number) => `<img alt="Print ${n}" data-skill-image="${n}">`
  const pair = '\uFEFF' + top + '<!-- 🪴 -->' + imageSlot(2) + imageSlot(1)
  const { head, slots } = pageImageSlots(pair, 2)
  assert.equal(head, pair.indexOf('<meta'))
  assert.deepEqual(slots.map(({ start, end }) => pair.slice(start, end)),
    ['data-skill-image="1"', 'data-skill-image="2"'])
  for (const bad of [imageSlot(1) + imageSlot(1), `<template>${imageSlot(1)}</template>`, `<picture>${imageSlot(1)}</picture>`,
    imageSlot(1).replace('<img', '<img src="old.png"')]) {
    assert.throws(() => pageImageSlots(top + bad, 1), /skill.image/i)
  }

  const viewport = '<meta name="viewport" content="width=device-width, initial-scale=1">'
  const navLink = '<a data-nav href="#details">Details</a>'
  const navTarget = '<section id="details"></section>'
  const navPage = (body: string, head = viewport) => `<html><head>${head}</head><body>${body}</body></html>`
  assert.equal(checkPageNavigation(navPage(`${navLink}${navTarget}<svg>
    <a data-nav xlink:href="#missing" href="#%E8%AF%B4%E6%98%8E"></a><g id="说明"></g>
    <a data-nav xlink:href="#legacy"></a><g id="legacy"></g>
  </svg>`)), 3)
  for (const [reason, source] of [
    ['missing target', navPage(navLink)],
    ['duplicate target', navPage(navLink + navTarget + navTarget)],
    ['target in template', navPage(`${navLink}<template>${navTarget}</template>`)],
    ['target in script text', navPage(`${navLink}<script>const markup = '${navTarget}'</script>`)],
    ['missing marked link', navPage(`${navLink.replace(' data-nav', '')}${navTarget}`)],
    ['viewport outside head', navPage(`${viewport}${navLink}${navTarget}`, '')],
    ['invalid viewport width', navPage(navLink + navTarget, viewport.replace('device-width', 'device-width-extra'))],
    ['base href', navPage(navLink + navTarget, `${viewport}<base href="/other/">`)],
  ]) assert.throws(() => checkPageNavigation(source), reason)
  assert.throws(() => LAYOUT_HANDLERS.place_html({} as Editor, {
    html: navPage(navLink), check_navigation: true,
  }, () => {}, ''), /target id.*link 1/) // Abort before touching the editor.

  const cafe = '<a data-nav href="#caf%C3%A9">Menu</a><section id="café"></section>'
  assert.equal(checkPageNavigation('\uFEFF' + navPage(cafe)), 1)
  for (const extra of ['<p id="caf%C3%A9"></p>', '<a name="caf%C3%A9"></a>']) {
    assert.throws(() => checkPageNavigation(navPage(cafe + extra)), /Ambiguous encoded/)
  }
  assert.throws(() => checkPageNavigation(navPage(cafe.replace('#', '&nbsp;#'))), /local href/)
  assert.throws(() => checkPageNavigation(navPage(cafe.replace('A9', 'A9&nbsp;'))), /target id/)

  const routes = { nav_ids: ['bar'], target_ids: ['sale', 'lineup'], link_ids: [['buy', 'see']] }
  const menuPage = (first: string, second: string, extra = '') => navPage(
    '<nav id="bar"><a id="see" data-nav href="#' + second + '">Bands</a>'
    + '<a id="buy" data-nav href="#' + first + '">Tickets</a>' + extra + '</nav>'
    + '<section id="sale"></section><section id="lineup"></section>')
  assert.equal(checkPageNavigation(menuPage('sale', 'lineup'), routes), 2)
  assert.throws(() => checkPageNavigation(menuPage('lineup', 'sale'), routes), /buy.*sale.*bar/)
  assert.throws(() => checkPageNavigation(menuPage('sale', 'lineup', '<p id="buy"></p>'), routes), /buy/)
  assert.throws(() => checkPageNavigation(menuPage('sale', 'lineup'), { ...routes, link_ids: [[]] }), /link_ids/)

  const requiredNavigation = { nav_ids: ['wide', 'small'], target_ids: ['details'] }
  const wideNav = `<nav id="wide">${navLink}</nav>`
  const smallNav = `<nav id="small">${navLink}</nav>`
  assert.equal(checkPageNavigation(navPage(wideNav + smallNav + navTarget), requiredNavigation), 2)
  for (const [reason, body] of [
    ['missing nav', wideNav],
    ['duplicate nav ID', wideNav + smallNav + '<div id="small"></div>'],
    ['wrong element type', wideNav + `<div id="small">${navLink}</div>`],
    ['outside link', wideNav + `<nav id="small"></nav>${navLink}`],
    ['nested nav link', `<nav id="small">${wideNav}</nav>`],
    ['template link', wideNav + `<nav id="small"><template>${navLink}</template></nav>`],
  ]) assert.throws(() => checkPageNavigation(navPage(body + navTarget), requiredNavigation), reason)
  assert.throws(() => LAYOUT_HANDLERS.place_html({} as Editor, {
    html: navPage(wideNav + '<nav id="small"></nav>' + navTarget),
    check_navigation: true, required_navigation: requiredNavigation,
  }, () => {}, ''), /(?=.*\bsmall\b)(?=.*\bdetails\b)/)

  const checkCompact = (inner: string) => checkPageNavigation(
    navPage(wideNav + `<nav id="small">${inner}</nav>` + navTarget), requiredNavigation)
  const icon = '<svg aria-hidden="true"><title>Decoration</title><path d="M1 1"/></svg>'
  const compactLink = (attrs: string, label = icon) => `<a data-nav href="#details" ${attrs}>${label}</a>`
  for (const link of [compactLink(''), compactLink('aria-labelledby="missing"'),
    compactLink('', '<span hidden>Details</span>'), compactLink('', '<script>label()</script>')]) {
    assert.throws(() => checkCompact(link), /label.*details.*small/)
  }
  assert.equal(checkCompact(compactLink('aria-label="Details"')), 2)
  assert.equal(checkCompact(compactLink('aria-labelledby="later"') + '<span id="later" hidden>Details</span>'), 2)
  assert.equal(checkCompact(compactLink('') + compactLink('', '<img alt="Details">')), 3)

  for (const attr of ['hidden', 'inert', 'aria-hidden=" true "']) {
    assert.throws(() => checkCompact(`<div ${attr}>${navLink}</div>`), /label.*details.*small/)
    assert.throws(() => checkPageNavigation(
      navPage(wideNav + smallNav + `<div ${attr}>${navTarget}</div>`), requiredNavigation), /destination.*details/)
  }
  assert.throws(() => checkPageNavigation(
    navPage(wideNav + smallNav + '<template id="details"></template>'), requiredNavigation), /destination.*details/)
  const reveal = `<div hidden="until-found">${navTarget}</div>`
  assert.equal(checkPageNavigation(navPage(wideNav + smallNav + reveal), requiredNavigation), 2)
  assert.throws(() => checkCompact(compactLink('', '<span inert>More</span>')), /label.*small/)
  assert.equal(checkCompact(`<span inert>${navLink}</span><details><summary>Menu</summary>${navLink}</details>`), 3)

  // A hash match is not enough to open a dialog or popover. Keep native disclosure menus.
  for (const target of ['<dialog id="details"></dialog>', '<aside popover>' + reveal + '</aside>']) {
    const page = navPage(wideNav + smallNav + target)
    assert.equal(checkPageNavigation(page), undefined)
    assert.equal(checkPageNavigation(page, requiredNavigation), undefined)
  }
  assert.equal(checkPageNavigation(navPage(navLink + '<dialog open>' + navTarget + '</dialog>')), 1)
  const drawer = '<dialog>' + navLink + '</dialog>'
  assert.equal(checkCompact(drawer), undefined)
  assert.equal(checkCompact(drawer + navLink), 3)

  const blocked = compactLink('style="pointer-events:none"', 'Details')
  assert.equal(checkCompact(blocked), undefined)
  assert.equal(checkCompact(compactLink('', '<span style="opacity:0">Details</span>')), undefined)
  const smallType = (size: string) => compactLink('style="font-size:0"', '<span style="font-size:' + size + '">Details</span>')
  assert.equal(checkCompact(smallType('125%')), undefined)
  assert.equal(checkCompact(smallType('1rem')), 2)
  assert.equal(checkCompact(compactLink('aria-label="Details" style="font-size:0"')), 2)
  const transparent = '<svg opacity="0">' + compactLink('style="opacity:1"', '<text>Details</text>') + '</svg>'
  assert.equal(checkCompact(transparent), undefined)
  assert.equal(checkCompact(transparent + navLink), 3)
  assert.equal(checkPageNavigation(navPage(wideNav + smallNav +
    '<div style="content-visibility:/* fold */hidden">' + navTarget + '</div>'), requiredNavigation), undefined)
  assert.equal(checkCompact(blocked + navLink), 3)
  assert.throws(() => checkCompact('<div aria-disabled="true">' + navLink + '</div>'), /enabled/)
  assert.equal(checkCompact('<div style="pointer-events:none">' +
    compactLink('style="pointer-events:auto"', 'Details') + '</div>'), 2)
  assert.equal(checkPageNavigation(navPage(wideNav + smallNav +
    '<div style="display:none">' + navTarget + '</div>'), requiredNavigation), undefined)
  const bound = menuPage('sale', 'lineup', '<a data-nav href="#sale">Other</a>')
  assert.equal(checkPageNavigation(bound.replace('id="buy"', 'id="buy" style="visibility:hidden"'), routes), undefined)

  const withCopy = (copy: string) => navPage(navLink + navTarget + '\n' + copy)
  assert.throws(() => LAYOUT_HANDLERS.place_html({} as Editor, {
    html: withCopy('<p data-zh="按下"定时"后指示灯亮">Timer</p>'), check_navigation: true,
  }, () => {}, ''), /HTML attributes at 2:\d+.*&quot;/)
  assert.throws(() => checkPageTables('<p title="Low" TITLE="High">', ['spec'], ['row']), /Duplicate HTML attribute/)
  assert.throws(() => checkPageNavigation(withCopy('<p title="unfinished')), /HTML attributes/)
  assert.equal(checkPageNavigation(withCopy(
    `<p data-zh="按下&quot;定时&quot;" title='It&#39;s on'></p><script>const label = 'Press "Timer"'</script>`,
  )), 1)

  const hoursCopy = '<p id="hours" data-en="Sat &amp; Sun" data-zh="周六及周日">Sat &amp; Sun</p>'
  const labels: [string, string][] = [
    ['hours', createHash('sha256').update(JSON.stringify(['hours', 'Sat & Sun', '周六及周日'])).digest('hex')],
  ]
  assert.equal(checkPageCopy(hoursCopy, ['en', 'zh'], labels).checked_copy_rows, 1)
  for (const bad of [hoursCopy.replace('及周日', ''), hoursCopy.replace('>Sat', '>Fri'), hoursCopy + hoursCopy, `<template>${hoursCopy}</template>`]) {
    assert.throws(() => LAYOUT_HANDLERS.place_html({} as Editor, {
      html: bad, copy_languages: ['en', 'zh'], _copy_rows: labels,
    }, () => {}, ''), /copy row 1/i)
  }

  const checkHours = (html: string) => checkPageCopy(html, ['en', 'zh'], labels)
  assert.equal(checkHours(`<div aria-hidden="false">${hoursCopy}</div>`).checked_copy_rows, 1)
  for (const bad of [hoursCopy.replace('<p', '<p hidden="false"'), `<section aria-hidden="true">${hoursCopy}</section>`,
    `<div inert>${hoursCopy}</div>`, `<datalist>${hoursCopy}</datalist>`]) {
    assert.throws(() => checkHours(bad), /Copy row 1 needs exposed copy/)
  }
  assert.deepEqual(checkHours('<div style="opacity:0">' + hoursCopy + '</div>').copy_style_review,
    { row_count: 1, rows: [1] })
  assert.equal(checkHours(hoursCopy.replace('<p ', '<p style="pointer-events:none" ')).copy_style_review, undefined)
  assert.deepEqual(checkHours('<div style="font-size:0">' + hoursCopy + '</div>').copy_style_review?.rows, [1])
  assert.equal(checkHours('<div style="font-size:0">' + hoursCopy.replace('<p ', '<p style="font-size:1rem" ')
    + '</div>').copy_style_review, undefined)
  const painted = (style: string) => checkHours('<div style="color:#0003;background:#fff">'
    + hoursCopy.replace('<p ', `<p style="${style}" `) + '</div>').copy_style_review
  assert.deepEqual(painted('color:inherit')?.rows, [1])
  assert.equal(painted('color:#0008'), undefined)
  assert.deepEqual(painted('color:#959595!important;color:#000')?.rows, [1])
  assert.equal(painted('color:#949494'), undefined)
  assert.equal(painted('background:var(--paper)'), undefined)
  assert.equal(painted('background:linear-gradient(#111,#333);background-color:#fff'), undefined)
  const hoursSpan = hoursCopy.replace('<p ', '<span ').replace('</p>', '</span>')
  const closed = '<details><summary>Hours</summary>' + hoursSpan + '</details>'
  assert.deepEqual(checkHours(closed).disclosure_review, { row_count: 1, rows: [1] })
  assert.equal(checkHours('<details><summary>' + hoursSpan + '</summary></details>').disclosure_review, undefined)
  assert.equal(checkHours('<details open="false">' + hoursSpan + '</details>').disclosure_review, undefined)
  for (const wrapper of ['<dialog>', '<div popover>', '<details><summary>Hours</summary><summary>']) {
    assert.deepEqual(checkHours(wrapper + hoursSpan).disclosure_review?.rows, [1])
  }
  assert.throws(() => checkHours('<div inert>' + closed + '</div>'), /needs exposed copy/)
  const digestCells = (cells: string[]) => createHash('sha256').update(JSON.stringify(cells)).digest('hex')
  const altRow: [string, string] = ['pier', digestCells(['pier', 'Dock & gate 4', '四号闸门'])]
  const imageCopy = '<img id="pier" data-en="Dock &amp; gate 4" data-zh="四号闸门" alt="Dock &amp; gate 4">'
  const verifyImage = (image: string) => checkPageCopy(hoursCopy + image, ['en', 'zh'], [...labels, altRow])
  assert.equal(verifyImage(imageCopy + '<img alt="">').checked_copy_rows, 2)
  for (const bad of [imageCopy.replace('4">', '7">'), imageCopy.replace('四', '七'),
    imageCopy.replace('<img', '<img aria-label="Gate 7"'), `<div aria-hidden="true">${imageCopy}</div>`]) {
    assert.throws(() => verifyImage(bad), /Copy row 2/)
  }
  const headerHash = digestCells(['Pass', 'Member', 'Guest'])
  const feeRows = [digestCells(['Day', '€8', '€12'])]
  const feeTable = (id: string) => `<table id="${id}"><thead><tr><th>Pass</th><th>Member</th><th>Guest</th></tr></thead>
    <tbody><tr><td>Day</td><td>€8</td><td>€12</td></tr></tbody></table>`
  const fees = feeTable('full') + feeTable('phone')
  const feeIds = ['full', 'phone']
  assert.equal(checkPageTables(fees, feeIds, feeRows, headerHash).table_header_checked, true)
  const swapped = feeTable('full') + feeTable('phone').replace('Member</th><th>Guest', 'Guest</th><th>Member')
  assert.equal(checkPageTables(swapped, feeIds, feeRows).table_header_checked, undefined)
  assert.throws(() => LAYOUT_HANDLERS.place_html({} as Editor, {
    html: swapped, table_ids: feeIds, _table_rows: feeRows, check_table_header: true, _table_header: headerHash,
  }, () => {}, ''), /phone.*header/)

  // The CSV still matches when a narrow layout drops a condition or its column heading.
  const tariff = '<table id="fare"><thead><tr><th>Trip</th><th>Fare</th><th>Terms</th></tr></thead>'
    + '<tbody><tr><td>Ferry</td><td>€5</td><td>Under 16</td></tr></tbody></table>'
  const fares = (table: string) => checkPageTables(table, ['fare'],
    [digestCells(['Ferry', '€5', 'Under 16'])], digestCells(['Trip', 'Fare', 'Terms']))
  assert.equal(fares(tariff).table_hidden_cells, undefined)
  const faded = '<div style="background:#fff">' + tariff.replace('<tbody>', '<tbody style="color:#eed">')
    .replace('<td>Ferry', '<td style="color:#111">Ferry').replace('<td>Under', '<td style="background:#222">Under') + '</div>'
  assert.deepEqual(fares(faded).table_hidden_cells, [{ table_id: 'fare', row: 1, column: 2, attribute: 'style' }])
  const masked = fares(tariff.replace('<th>Terms', '<th aria-hidden="true">Terms')
    .replace('<td>Under', '<td hidden>Under'))
  assert.equal(masked.table_hidden_cell_count, 2)
  assert.deepEqual(masked.table_hidden_cells, [
    { table_id: 'fare', row: 'header', column: 3, attribute: 'aria-hidden' },
    { table_id: 'fare', row: 1, column: 3, attribute: 'hidden' },
  ])

  const tiny = fares(tariff.replace('<tbody>', '<tbody style="font-size:0!important">')
    .replace('<td>Ferry', '<td style="font-size:16px">Ferry')
    .replace('<td>€5', '<td style="font-size:100%">€5'))
  assert.deepEqual(tiny.table_hidden_cells?.map(cell => [cell.column, cell.attribute]), [[2, 'style'], [3, 'style']])
  const dim = fares(tariff.replace('<tbody>', '<tbody style="visibility:hidden">')
    .replace('<td>Ferry', '<td style="visibility:visible">Ferry'))
  assert.deepEqual(dim.table_hidden_cells?.map(cell => [cell.column, cell.attribute]), [[2, 'style'], [3, 'style']])
  assert.equal(fares('<div style="display:none">' + tariff + '</div>').table_hidden_cells, undefined)

  const rates = ['wide', 'small']
  const row = createHash('sha256').update(JSON.stringify(['Ink & paper', 'from £9'])).digest('hex')
  const menuTable = (id: string) => `<table id="${id}"><tr><th>Ink &amp; paper</th><td>from £9</td></tr></table>`
  const wide = menuTable('wide')
  const small = menuTable('small')
  const menu = checkPageTables(wide + small.replace('<td>', '<td style="opacity:0">'), rates, [row])
  assert.equal(menu.rows_per_table, 1)
  assert.deepEqual(menu.table_hidden_cells, [{ table_id: 'small', row: 1, column: 2, attribute: 'style' }])
  for (const wrong of [small.replace('from ', ''), small.replace('9', '8'), small + small, `<template>${small}</template>`]) {
    assert.throws(() => checkPageTables(wide + wrong, rates, [row]), /small/)
  }

  const first = await kit(firstPng, 'Use cool white type.')
  const second = await kit(secondPng, 'Use warm white type.')
  const ids = [first, second]
  for (let i = 2; i < 24; i++) ids.push(await kit(firstPng, `Use sample ${i}.`))
  assert.equal(new Set(ids).size, ids.length)

  const measuredReads: Record<string, string[]> = {}
  const measure = async <T>(label: string, run: () => Promise<T>) => {
    const offset = textReads.length
    const result = await run()
    measuredReads[label] = textReads.slice(offset)
    return result
  }
  const tool = (label: string, input: object) => measure(label, () => skillTool(input) as Promise<any>)
  const listed = await tool('list', { action: 'list' })
  const all = (await directoryPages({}, listed)).flatMap((page) => page.skills)
  assert.deepEqual(all.filter((s) => s.custom).map((s) => [s.id, s.name]),
    ids.map((id) => [id, 'Identity kit']))
  const page = await tool('resources', { action: 'resources', id: second, limit: 1 })
  assert.deepEqual(page.resources, [{ path: textPath, kind: 'text' }])
  assert.equal(page.next_offset, 1)
  const next = await skillTool({ action: 'resources', id: second, limit: 1, offset: page.next_offset }) as any
  assert.deepEqual(next.resources, [{ path, kind: 'image' }])
  assert.equal(next.next_offset, null)
  await measure('alias', () => assert.rejects(
    skillTool({ action: 'read', name: 'identity KIT' }), /Ambiguous skill name/,
  ))
  const result = await tool('image', { action: 'read', id: second, path })
  assert.deepEqual([result.source_width, result.source_height], [2, 2])
  assert.deepEqual(result.skill_image, { id: second, path })
  assert.equal((await tool('text', { action: 'read', id: second, path: textPath })).content, 'Use warm white type.')

  const frame = { id: 'shape:fr', type: 'frame', opacity: 1, props: { name: 'Proof', w: 200, h: 200 }, meta: {} }
  const shapes = new Map<string, any>([[frame.id, frame]])
  const assets = new Map<string, any>()
  const editor = {
    getShape: (id: string) => shapes.get(id),
    getAsset: (id: string) => assets.get(id),
    getShapeAndDescendantIds: (ids: string[]) =>
      new Set([...ids, ...[...shapes.values()].filter((shape) => ids.includes(shape.parentId)).map((shape) => shape.id)]),
    getBindingsFromShape: () => [],
    getShapeAncestors: () => [],
    getColorMode: () => 'light',
    createAssets: (entries: any[]) => entries.forEach((entry) => assets.set(entry.id, entry)),
    createShape: (shape: any) => shapes.set(shape.id, { opacity: 1, ...shape }),
    updateShape: (update: any) => Object.assign(shapes.get(update.id).props, update.props),
    run: (operation: () => void) => operation(),
  } as unknown as Editor
  const args = { skill_image: result.skill_image, frame: frame.id, x: 4, y: 6, width: 50, height: 100,
    crop: { left: 0, top: 0, right: .5, bottom: 1 } }
  const place = async (input: object) => LAYOUT_HANDLERS.place_image(editor, input, () => {}, '') as { id: string }
  const { id, ...receipt } = await measure('place', () => place(args))
  assert.deepEqual(receipt, { crop_width_px: 1, crop_height_px: 2, scale_x: 50, scale_y: 50 })
  assert.equal(shapes.size, 2)
  assert.equal(assets.size, 1)
  const shape = shapes.get(id)
  const asset = assets.get(shape.props.assetId)
  assert.equal(shape.parentId, frame.id)
  assert.deepEqual([shape.x, shape.y, shape.props.w, shape.props.h], [4, 6, 50, 100])
  assert.deepEqual(shape.props.crop, { topLeft: { x: 0, y: 0 }, bottomRight: { x: .5, y: 1 } })
  const filename = new URL(asset.props.src, location.origin).searchParams.get('filename')!
  assert.equal(Buffer.from(await storedImages.get(filename)!.arrayBuffer()).toString('base64'), secondPng)
  assert.equal(storedImages.size, ids.length, 'placement reuses imported bytes without a new upload')
  assert.deepEqual(requests, [requests[0], requests[0]], 'read and placement resolve only the selected image')
  console.log('Skill store reads', JSON.stringify(Object.fromEntries(
    Object.entries(measuredReads).map(([operation, reads]) => [operation, reads.length]),
  )))
  const definitions = ids.map((id) => `${folder(id)}/SKILL.md`)
  const definition = `${folder(second)}/SKILL.md`
  const imageIndex = `${folder(second)}/images.json`
  assert.deepEqual(measuredReads, {
    list: definitions,
    resources: [definition, imageIndex],
    alias: definitions,
    image: [definition, imageIndex],
    text: [definition, imageIndex, `${folder(second)}/files/${textPath}`],
    place: [imageIndex],
  })
  const unrelatedIndex = `${folder(first)}/images.json`
  const earlier = skillFiles.get(unrelatedIndex)!
  skillFiles.set(unrelatedIndex, 'invalid JSON')
  assert.deepEqual(await skillTool({ action: 'resources', id: second, limit: 1 }), page)
  const canvasCopy = await place({ ...args, skill_image: undefined, id })
  assert.equal(shapes.get(canvasCopy.id).props.assetId, shape.props.assetId)
  assert.equal(assets.size, 1)

  // Fit the intact asset, not the visible half of its source layer.
  const slot = { id, frame: frame.id, x: 8, y: 20, width: 90, height: 42, fit: 'contain' }
  const fit = await place(slot)
  const fitted = shapes.get(fit.id)
  assert.deepEqual(fit, { id: fit.id, crop_width_px: 2, crop_height_px: 2, scale_x: 21, scale_y: 21,
    placed_bounds: { x: 32, y: 20, width: 42, height: 42 } })
  assert.deepEqual([fitted.x, fitted.y, fitted.props.w, fitted.props.h, fitted.props.crop], [32, 20, 42, 42, null])
  assert.equal(fitted.props.assetId, shape.props.assetId)
  await assert.rejects(place({ ...slot, crop: args.crop }), /fit=contain/)
  shapes.delete(fit.id)

  // Both installations expose the same filename. Check the actual asset, including trimmed copies.
  let renderCalls = 0
  const lookupEditor = Object.assign({}, editor, {
    isShapeHidden: () => false,
    getShapeLocalTransform: (s: { x: number; y: number }) => Mat.Translate(s.x, s.y),
    getCurrentPage: () => ({ id: 'page:1' }), getAncestorPageId: () => 'page:1',
    getSortedChildIdsForParent: (id: string) =>
      [...shapes.values()].filter((shape) => shape.parentId === id).map((shape) => shape.id),
    toImage: () => {
      renderCalls++
      throw new Error('test render')
    },
  }) as unknown as Editor
  const locate = async (skillId: string) => LAYOUT_HANDLERS.get_canvas(lookupEditor, {
    ids: [frame.id], find_skill_image: { id: skillId, path },
  }, () => {}, '')
  const hits = (skillId: string, layers: string[]) => ({
    page: 'page:1', skill_image: { id: skillId, path }, image_hits: [{ frame: frame.id, ids: layers }],
  })
  assert.deepEqual(await locate(second), hits(second, [id, canvasCopy.id]))
  skillFiles.set(unrelatedIndex, earlier)
  assert.deepEqual(await locate(first), hits(first, []))

  const note = { id: 'shape:note', type: 'ca-text', parentId: frame.id, props: { text: 'Only at low speed', size: 15 } }
  shapes.set(note.id, note)
  const search = { ids: [frame.id], find_text: 'low speed' }
  const read = (extra: object) => LAYOUT_HANDLERS.get_canvas(lookupEditor, { ...search, ...extra }, () => {}, '')
  const hit = { frame: frame.id, ids: [note.id] }
  assert.deepEqual(await read({}), { page: 'page:1', text_hits: [hit] })
  assert.deepEqual(await read({ preview_width: 100 }), {
    page: 'page:1', preview_width: 100, text_hits: [{ ...hit, font_px: { [note.id]: 7.5 } }],
  })

  // A nominally legible label may still crowd the right edge at publication width.
  const margin = { ...note, x: 34, y: 40, props: { ...note.props, w: 160, h: 20 } }
  shapes.set(note.id, margin)
  const closest = async () => (await read({ preview_width: 100 }) as any).text_hits[0].nearest_edge
  assert.deepEqual(await closest(), { id: note.id, side: 'right', gap_px: 3 })
  const late = { ...margin, id: 'shape:late', x: 44 }
  shapes.set(late.id, late)
  assert.deepEqual(await closest(), { id: late.id, side: 'right', gap_px: -2 })
  // An off-board draft must remain searchable without winning the edge check.
  shapes.set(late.id, { ...late, opacity: 0, props: { ...late.props, size: 10 } })
  const visible = (await read({ preview_width: 100 }) as any).text_hits[0]
  assert.deepEqual(visible.ids, [note.id, late.id])
  assert.deepEqual(visible.font_px, { [note.id]: 7.5, [late.id]: 5 })
  assert.deepEqual(visible.nearest_edge, { id: note.id, side: 'right', gap_px: 3 })
  shapes.set(note.id, { ...margin, opacity: 0 })
  assert.equal(await closest(), undefined)
  shapes.delete(late.id)
  shapes.set(note.id, note)

  const span = (text: string, fontSize: string) =>
    ({ type: 'text', text, marks: [{ type: 'textStyle', attrs: { fontSize } }] })
  const rich = { type: 'doc', content: [
    { type: 'paragraph', content: [span('🚲 low speed', '36px')] },
    { type: 'paragraph', content: [span('low ', '120%'), span('speed', '12px'), span('*', '1rem')] },
  ] }
  shapes.set(note.id, { ...note, props: { ...note.props, rich } })
  const typePreview = (find_text: string) => read({ preview_width: 100, find_text })
  for (const [phrase, px] of [['🚲', 18], ['speed\nlow', 9], ['low speed', 6]] as const) {
    assert.deepEqual(await typePreview(phrase), {
      page: 'page:1', preview_width: 100, text_hits: [{ ...hit, font_px: { [note.id]: px } }],
    })
  }
  assert.throws(() => typePreview('*'), /view_canvas/)
  // Print styles can mix units within a phrase and repeat at a smaller size.
  rich.content[0].content = [span('🚲 low ', '1pc'), span('speed', '10.5pt')]
  rich.content[1].content = [span('low speed', '3.175mm')]
  for (const [phrase, px] of [['🚲', 8], ['🚲 low speed', 7], ['low speed', 6]] as const) {
    const match = (await typePreview(phrase) as any).text_hits[0]
    assert.equal(match.font_px[note.id], px)
  }
  shapes.set(note.id, note)

  // A local correction keeps the display type and fine print on the same layer.
  const price = { type: 'paragraph', content: [span('DAY PASS ', '28px'), span('$24', '42px')] }
  const ticket = { type: 'doc', content: [price] }
  const label = { ...note.props, text: 'DAY PASS $24', rich: ticket, h: 55 }
  shapes.set(note.id, { ...note, props: label })
  const revise = (text: string) => LAYOUT_HANDLERS.update_shapes(lookupEditor, { updates: [{ id: note.id, text }] }, () => {}, '')
  await revise('DAY PASS $19')
  assert.deepEqual(label.rich.content[0].content, [span('DAY PASS ', '28px'), span('$19', '42px')])
  assert.equal(price.content[1].text, '$24')
  assert.equal(label.h, 1)
  await revise('DAY PASS\n$19')
  assert.equal(label.rich, null)
  shapes.set(note.id, note)

  // Single-axis moves preserve the rotated layer's other page coordinate without measuring it.
  const motions: number[][] = []
  let origin = Mat.Translate(90, 120)
  const rotated = {
    ...lookupEditor,
    getShapePageTransform: () => Mat.Compose(origin, Mat.Rotate(Math.PI / 2)),
    getPointInParentSpace: (_id: string, point: object) => point,
    updateShape: ({ x, y }: { x: number; y: number }) => {
      origin = Mat.Translate(x, y)
      motions.push([x, y])
    },
  } as unknown as Editor
  const move = (...changes: object[]) => LAYOUT_HANDLERS.update_shapes(rotated, {
    updates: changes.map(change => ({ id: note.id, ...change })),
  }, () => {}, '')
  assert.throws(() => move({ x: 15 }, { y: Infinity }), /finite/)
  assert.deepEqual(motions, [])
  move({ y: 0 }, { x: 0 }, { x: 23, y: -4 })
  assert.deepEqual(motions, [[90, 0], [0, 0], [23, -4]])

  // A layout read must distinguish the visible box from the point used to move the layer.
  const proofPage = { id: 'page:1', name: 'Proof' }
  const pageEditor = {
    ...lookupEditor,
    getPageShapeIds: () => new Set([frame.id, note.id]),
    getPages: () => [proofPage],
    getCurrentPageId: () => proofPage.id,
    getDocumentSettings: () => ({ meta: {} }),
    getSelectedShapeIds: () => [],
    getShapePageBounds: (s: { id: string }) => s.id === note.id
      ? { x: 50.25, y: -8.5, w: 40, h: 90 } : { x: 0, y: 0, w: 200, h: 200 },
    getShapePageTransform: (s: { id: string }) => s.id === note.id
      ? Mat.Compose(Mat.Translate(90.25, -8.5), Mat.Rotate(Math.PI / 2)) : Mat.Identity(),
  } as unknown as Editor
  shapes.set(note.id, { ...note, meta: {} })
  const listing = await LAYOUT_HANDLERS.get_canvas(pageEditor, {}, () => {}, '') as any
  const [listedFrame, caption] = listing.shapes
  assert.ok(!('page_origin' in listedFrame))
  assert.deepEqual([caption.x, caption.y, caption.width, caption.height], [50, -8, 40, 90])
  assert.deepEqual(caption.page_origin, { x: 90.25, y: -8.5 })
  shapes.set(note.id, note)

  const required = ['5 m', '支持连拍', 'Only at low speed', 'Absent']
  const other = { ...frame, id: 'shape:other' }
  shapes.set(other.id, other)
  const copies = ['15 m, 15 m', '不支持连拍', '5 m', '5 m'].map((text, i) =>
    ({ ...note, id: `shape:copy${i}`, parentId: other.id, props: { text, size: 20 } }))
  for (const layer of copies) shapes.set(layer.id, layer)
  const audit = { ids: [other.id, frame.id], required_text: required }
  assert.deepEqual(await LAYOUT_HANDLERS.get_canvas(lookupEditor, audit, () => {}, ''), {
    page: 'page:1', required_text: required, text_coverage: [
      { frame: other.id, exact: [2, 0, 0, 0], partial: [1, 1, 0, 0] },
      { frame: frame.id, exact: [0, 0, 1, 0], partial: [0, 0, 0, 0] },
    ],
  })

  // Only whole-layer matches count. The smallest run wins across duplicates.
  const narrow = { type: 'doc', content: [{ type: 'paragraph', content: [span('5 ', '30px'), span('m', '10px')] }] }
  shapes.set(copies[2].id, { ...copies[2], props: { ...copies[2].props, rich: narrow } })
  const scaled = await LAYOUT_HANDLERS.get_canvas(lookupEditor, { ...audit, preview_width: 100 }, () => {}, '') as any
  assert.equal(scaled.preview_width, 100)
  assert.deepEqual(scaled.text_coverage[0].font_px, [5, null, null, null])
  assert.deepEqual(scaled.text_coverage[1].font_px, [null, null, 7.5, null])
  const proofEditor = {
    ...lookupEditor,
    isShapeHidden: (s: { id: string }) => s.id === copies[0].id,
    getShapeAncestors: (id: string) => id === copies[2].id ? [{ opacity: 0 }] : [],
  } as unknown as Editor
  shapes.set(copies[1].id, { ...copies[1], opacity: 0 })
  const proof = (query: object) => LAYOUT_HANDLERS.get_canvas(proofEditor, {
    ids: audit.ids, preview_width: 100, exclude_hidden: true, ...query,
  }, () => {}, '') as any
  const printed = await proof(audit)
  assert.equal(printed.exclude_hidden, true)
  assert.deepEqual(printed.text_coverage[0], { frame: other.id, exact: [1, 0, 0, 0],
    partial: [0, 0, 0, 0], font_px: [10, null, null, null] })
  const foundCopy = await proof({ find_text: '5 m' })
  assert.equal(foundCopy.exclude_hidden, true)
  assert.deepEqual(foundCopy.text_hits[0].ids, [copies[3].id])
  shapes.set(copies[1].id, copies[1])
  shapes.set(copies[2].id, copies[2])

  const firstImage = { id: first, path }
  const otherImage = await place({ ...args, frame: other.id, skill_image: firstImage })
  const exportBoard = async (board: typeof frame, requirements: object) =>
    LAYOUT_HANDLERS.export_artboard(lookupEditor, {
      id: board.id, width: board.props.w, height: board.props.h, ...requirements,
    }, () => {}, '')
  const exactText = { required_text: [note.props.text] }
  const secondImage = { required_skill_image: result.skill_image }
  await assert.rejects(exportBoard(other, { absent_text: ['未出现', '支持连拍'] }), /absent_text\[1\]/)
  await assert.rejects(exportBoard(other, { absent_text: ['5 m'] }), /absent_text\[0\]/)
  await assert.rejects(exportBoard(other, exactText), /required_text/, 'text on another artboard does not count')
  await assert.rejects(exportBoard(other, { required_text: ['支持连拍'] }), /required_text/, 'partial text does not count')
  await assert.rejects(exportBoard(other, { required_text: ['5 m'] }), /required_text/, 'two exact text layers do not count')
  await assert.rejects(exportBoard(other, secondImage), /required_skill_image/, 'the same filename in another installation does not count')
  await assert.rejects(exportBoard(frame, { ...exactText, ...secondImage }), /required_skill_image/, 'two source layers do not count')
  assert.equal(renderCalls, 0)

  const duplicateImage = shapes.get(canvasCopy.id)
  shapes.delete(canvasCopy.id)
  await assert.rejects(exportBoard(frame, { ...exactText, ...secondImage }), /test render/)
  await assert.rejects(exportBoard(other, { required_skill_image: firstImage }), /test render/)
  const detail = { left: .1, top: .2, right: .45, bottom: .8 }
  await assert.rejects(exportBoard(frame, { ...secondImage, keep_visible: detail }), /test render/)
  await assert.rejects(exportBoard(frame, { ...secondImage, keep_visible: { ...detail, right: .6 } }), /crop cuts into keep_visible/)
  assert.equal(renderCalls, 3)
  // Matching copy can still disappear behind a later solid panel.
  const panel = { id: 'shape:panel', parentId: frame.id, type: 'ca-shape', x: 5, y: 5, opacity: 1,
    props: { w: 100, h: 45, kind: 'rect', radius: 0, blend: 'normal', fillType: 'solid', fill: '#fff' } }
  shapes.set(note.id, { ...note, x: 10, y: 10, opacity: 1, props: { ...note.props, w: 80, h: 25 } })
  shapes.set(panel.id, panel)
  const preview = { ...lookupEditor, getCurrentPageId: () => 'page:other', updateShape: () => {},
    toImage: async () => ({ blob: new Blob(['fixture']) }) } as unknown as Editor
  const bitmap = globalThis.createImageBitmap
  Object.assign(globalThis, { createImageBitmap: async () => ({ width: 200, height: 200, close() {} }) })
  // Matching copy can fade into its backing panel even when nothing covers it.
  shapes.delete(note.id)
  shapes.set(panel.id, panel)
  const time = { ...note, x: 10, y: 10, opacity: 1, props: { ...note.props, color: '#aaa', w: 80, h: 25 } }
  shapes.set(note.id, time)
  const contrast = async (selection: object) => await LAYOUT_HANDLERS.export_artboard(preview,
    { id: frame.id, width: 200, height: 200, ...selection }, () => {}, '') as any
  // The same term on another board or in a hidden variant isn't a conflict.
  const old = { ...time, id: 'shape:old', opacity: 0, props: { ...time.props, text: '支持连拍' } }
  shapes.set(old.id, old)
  const revised = await contrast({ ...exactText, absent_text: ['支持连拍', '5 m'] })
  assert.equal(revised.absent_text_checked, 2)
  assert.equal(shapes.get(old.id), old)
  shapes.delete(old.id)
  // Moving a group can clip a label even when the text itself never moved.
  const band = { id: 'shape:band', type: 'group', parentId: frame.id, x: 115, y: 12 }
  shapes.set(band.id, band)
  shapes.set(note.id, { ...time, parentId: band.id })
  const grouped = { ...preview, getShapeAndDescendantIds: () => new Set([frame.id, band.id, note.id]) } as unknown as Editor
  const groupedGap = async () => (await LAYOUT_HANDLERS.get_canvas(grouped,
    { ...search, preview_width: 100 }, () => {}, '') as any).text_hits[0].nearest_edge
  const groupedExport = async () => (await LAYOUT_HANDLERS.export_artboard(grouped,
    { id: frame.id, width: 200, height: 200, ...exactText }, () => {}, '') as any).required_text_overflows
  assert.deepEqual(await groupedGap(), { id: note.id, side: 'right', gap_px: -2.5 })
  assert.deepEqual(await groupedExport(), [{ index: 0, right: 5 }])
  band.x = 96
  assert.deepEqual(await groupedGap(), { id: note.id, side: 'right', gap_px: 7 })
  assert.equal(await groupedExport(), undefined)
  // An inner quarter turn followed by an outer translation puts the first
  // label at x=8..10, y=20..24. The second label can move with its own group.
  const outer = { ...band, x: 10, y: 20 }
  const turn = { ...band, id: 'shape:turn', parentId: outer.id, x: 0, y: 0 }
  const side = { ...band, id: 'shape:side', x: 9, y: 21, opacity: 1 }
  const left = { ...time, parentId: turn.id, x: 0, y: 0, props: { ...time.props, w: 4, h: 2 } }
  const right = { ...left, id: 'shape:right', parentId: side.id, props: { ...left.props, text: 'AM', w: 2 } }
  const parts = [outer, turn, side, left, right]
  for (const layer of parts) shapes.set(layer.id, layer)
  const nested = { ...preview, getShapeAndDescendantIds: () => new Set(parts.map(s => s.id)),
    getShapeAncestors: (id: string) => id === right.id ? [side] : [outer, turn],
    getShapeLocalTransform: (s: typeof band) => s.id === turn.id ? Mat.Rotate(Math.PI / 2) : Mat.Translate(s.x, s.y),
  } as unknown as Editor
  const collisions = async () => (await LAYOUT_HANDLERS.export_artboard(nested, {
    id: frame.id, width: 200, height: 200, required_text: [right.props.text, left.props.text],
  }, () => {}, '') as any).required_text_label_overlaps
  assert.deepEqual(await collisions(), [0, 1])
  side.x = 10
  assert.equal(await collisions(), undefined)
  side.x = 9
  side.opacity = 0
  assert.equal(await collisions(), undefined)
  for (const layer of parts) shapes.delete(layer.id)
  shapes.set(note.id, time)
  assert.deepEqual((await contrast(exactText)).required_text_low_contrast, [0])
  assert.deepEqual((await contrast({ _row_text_ids: [note.id] })).row_text_low_contrast, [0])
  // A light ramp washes out this label everywhere. One dark stop prevents that guarantee.
  for (const fillType of ['linear', 'radial']) {
    const stops = [{ offset: 0, color: '#fff' }, { offset: 1, color: '#eee' }]
    shapes.set(panel.id, { ...panel, props: { ...panel.props, fillType, angle: 45, stops } })
    assert.deepEqual((await contrast(exactText)).required_text_low_contrast, [0])
    assert.deepEqual((await contrast({ _row_text_ids: [time.id] })).row_text_low_contrast, [0])
    stops[1].color = '#123'
    assert.equal((await contrast(exactText)).required_text_low_contrast, undefined)
  }
  shapes.set(panel.id, panel)
  // The text sits 5 px from the rim. A centred 6 px line leaves it clear.
  for (const strokeAlign of ['center', 'inside', 'outside']) {
    const props = { ...panel.props, stroke: '#222', strokeWidth: 6, strokeAlign }
    shapes.set(panel.id, { ...panel, props })
    const expected = strokeAlign === 'center' ? [0] : undefined
    assert.deepEqual((await contrast(exactText)).required_text_low_contrast, expected)
    assert.deepEqual((await contrast({ _row_text_ids: [time.id] })).row_text_low_contrast, expected)
  }
  shapes.set(panel.id, panel)
  // A curved backing must cover the actual text box, not just its centre.
  panel.props.radius = 12
  assert.deepEqual((await contrast(exactText)).required_text_low_contrast, [0])
  panel.props.radius = 22
  assert.equal((await contrast(exactText)).required_text_low_contrast, undefined)
  panel.props.kind = 'ellipse'
  time.x = 28
  time.props.w = 54
  assert.deepEqual((await contrast({ _row_text_ids: [time.id] })).row_text_low_contrast, [0])
  time.x = 10
  time.props.w = 80
  assert.equal((await contrast(exactText)).required_text_low_contrast, undefined)
  panel.props.kind = 'rect'
  panel.props.radius = 0
  // Each opacity alone is legible. Together they wash the label out.
  time.props.color = '#224a'
  time.opacity = .6
  assert.deepEqual((await contrast(exactText)).required_text_low_contrast, [0])
  time.opacity = 1
  assert.equal((await contrast(exactText)).required_text_low_contrast, undefined)
  time.props.color = '#22224455'
  assert.deepEqual((await contrast({ _row_text_ids: [time.id] })).row_text_low_contrast, [0])
  time.props.color = '#aaa'
  panel.props.fill = '#ffffff50'
  assert.equal((await contrast(exactText)).required_text_low_contrast, undefined)
  // A weak tint alone cannot establish low contrast on every possible base.
  const originalDocument = globalThis.document
  const style = { fill: '#fff', radius: 0 }
  shapes.set(frame.id, { ...frame, meta: { style } })
  Object.assign(globalThis, { document: { documentElement: { dataset: { theme: 'light' } },
    createElement: () => ({
      getContext: () => ({ beginPath() {}, roundRect() {}, fill() {}, drawImage() {},
        letterSpacing: '0px',
        measureText(text: string) {
          return { width: text === note.props.text ? (this.letterSpacing === '1px' ? 90 : 80) : 40 }
        },
      }),
      toBlob: (done: BlobCallback) => done(new Blob(['fixture'])),
    }) } })
  try {
    const order = [panel.id, time.id]
    const onBoard = { ...preview, getSortedChildIdsForParent: () => order } as unknown as Editor
    const read = async (selection: object) => await LAYOUT_HANDLERS.export_artboard(onBoard,
      { id: frame.id, width: 200, height: 200, ...selection }, () => {}, '') as any
    assert.deepEqual((await read(exactText)).required_text_low_contrast, [0])
    // The query matches part of the label. Measure all of it at the requested scale.
    const fixed = { ...time, props: { ...time.props, font: 'Arial', weight: 400, line: 1.2,
      transform: 'none', autoSize: false, letter: 1 } }
    shapes.set(time.id, fixed)
    const widths = async (preview_width: number) => (await LAYOUT_HANDLERS.get_canvas(onBoard,
      { ...search, preview_width }, () => {}, '') as any).text_hits[0].single_line_shortfall_px
    assert.deepEqual(await widths(100), { [time.id]: 5 })
    assert.deepEqual(await widths(200), { [time.id]: 10 })
    assert.deepEqual((await read(exactText)).required_text_wrap_risk, [0])
    fixed.props.h = 36
    assert.equal((await read(exactText)).required_text_wrap_risk, undefined)
    fixed.props.letter = 0
    assert.deepEqual(await widths(100), { [time.id]: 0 })
    fixed.props.autoSize = true
    assert.equal(await widths(100), undefined)
    shapes.set(time.id, time)
    // White text fades when the pale panel sits above the dark one.
    const shade = { ...panel, id: 'shape:shade', opacity: .5, props: { ...panel.props, fill: '#000' } }
    shapes.set(shade.id, shade)
    panel.props.fill = '#ffffff80'
    time.props.color = '#fff'
    order.unshift(shade.id)
    assert.deepEqual((await read({ _row_text_ids: [time.id] })).row_text_low_contrast, [0])
    order.splice(0, 2, panel.id, shade.id)
    assert.equal((await read(exactText)).required_text_low_contrast, undefined)
    shade.opacity = 1
    order.splice(0, 2, shade.id, panel.id)
    assert.equal((await read(exactText)).required_text_low_contrast, undefined)
    // The same two tints above white text on black cross 3:1 when reversed.
    shade.opacity = .35
    order.splice(0, 3, time.id, shade.id, panel.id)
    style.fill = '#000'
    assert.deepEqual((await read(exactText)).required_text_low_contrast, [0])
    assert.deepEqual((await read({ _row_text_ids: [time.id] })).row_text_low_contrast, [0])
    order.splice(1, 2, panel.id, shade.id)
    assert.equal((await read(exactText)).required_text_low_contrast, undefined)
    shade.x = 50
    assert.equal((await read(exactText)).required_text_low_contrast, undefined)
    style.fill = '#fff'
    order.splice(0, 3, shade.id, panel.id, time.id)
    shapes.delete(shade.id)
    order.shift()
    // A full tint can wash out text even on the best possible photo.
    const photo = { id: 'shape:photo', type: 'image', parentId: frame.id, x: 0, y: 0,
      opacity: 1, props: { w: 200, h: 200 } }
    shapes.set(photo.id, photo)
    order.splice(0, 2, photo.id, time.id, panel.id)
    time.props.color = '#fff'
    panel.props.fill = '#000e'
    assert.deepEqual((await read(exactText)).required_text_low_contrast, [0])
    assert.deepEqual((await read({ _row_text_ids: [time.id] })).row_text_low_contrast, [0])
    panel.props.fill = '#0002'
    assert.equal((await read(exactText)).required_text_low_contrast, undefined)
    order.splice(1, 2, panel.id, time.id)
    panel.props.fill = '#fffe'
    assert.deepEqual((await read(exactText)).required_text_low_contrast, [0])
    // Both black and white fail, but a dark grey can exceed 3:1.
    time.props.color = '#fff5'
    panel.props.fill = '#00000001'
    assert.equal((await read(exactText)).required_text_low_contrast, undefined)
    order.shift()
    shapes.delete(photo.id)
    panel.props.fill = '#ffffff80'
    time.props.color = '#aaa'
    panel.x = 110
    assert.deepEqual((await read(exactText)).required_text_low_contrast, [0])
    assert.deepEqual((await read({ _row_text_ids: [time.id] })).row_text_low_contrast, [0])
    time.props.color = '#224'
    time.opacity = .25
    assert.deepEqual((await read(exactText)).required_text_low_contrast, [0])
    time.opacity = 1
    time.props.color = '#aaa'
    // The label misses the filled ellipse, then clips its edge.
    panel.props.kind = 'ellipse'
    panel.x = 85
    panel.y = 30
    assert.deepEqual((await read(exactText)).required_text_low_contrast, [0])
    panel.y = 5
    assert.equal((await read(exactText)).required_text_low_contrast, undefined)
    panel.props.kind = 'rect'
    panel.x = 110
    style.radius = 32
    assert.deepEqual((await read(exactText)).required_text_low_contrast, [0])
    style.radius = 40
    assert.equal((await read(exactText)).required_text_low_contrast, undefined)
  } finally {
    Object.assign(globalThis, { document: originalDocument })
    shapes.set(frame.id, frame)
    panel.x = 5
  }
  panel.props.fill = '#fff'
  time.props.color = '#224'
  assert.equal((await contrast(exactText)).required_text_low_contrast, undefined)
  shapes.delete(panel.id)
  shapes.set(panel.id, panel)
  const check = async () => (await LAYOUT_HANDLERS.export_artboard(preview,
    { id: frame.id, width: 200, height: 200, ...exactText }, () => {}, '') as any).required_text_covered
  const upload = { required_upload: 'loose:0', _attached_image: asset.props.src }
  const uploadReceipt = await LAYOUT_HANDLERS.export_artboard(preview, { id: frame.id, width: 200, height: 200, ...upload }, () => {}, '') as any
  assert.equal(uploadReceipt.upload_checked, upload.required_upload)
  assert.equal(uploadReceipt.layers_checked, true)
  const inspectImage = async (source: object) => await LAYOUT_HANDLERS.export_artboard(preview,
    { id: frame.id, width: 200, height: 200, ...source }, () => {}, '') as any
  shapes.set(id, { ...shape, x: 200 })
  assert.equal((await inspectImage(upload)).required_image_outside, true)
  shapes.set(id, { ...shape, x: 199 })
  assert.equal((await inspectImage(upload)).required_image_outside, undefined)
  shapes.set(id, { ...shape, opacity: 0 })
  assert.equal((await inspectImage(upload)).required_upload_hidden, true)
  shapes.set(id, shape)
  const mask = { ...panel, id: 'shape:mask', x: 0, y: 0, props: { ...panel.props, w: 200, h: 200 } }
  shapes.set(mask.id, mask)
  assert.equal((await inspectImage(secondImage)).required_image_covered, true)
  mask.opacity = 0.5
  assert.equal((await inspectImage(upload)).required_image_covered, undefined)
  // After cropping, the protected part spans x=14..49 and y=26..86.
  mask.opacity = 1
  Object.assign(mask, { x: 14, y: 26 })
  Object.assign(mask.props, { w: 35, h: 60 })
  const protectedImage = await inspectImage({ ...secondImage, keep_visible: detail })
  assert.deepEqual(protectedImage.detail_crop, { x: 14, y: 26, width: 35, height: 60 })
  assert.equal(protectedImage.required_detail_overlap, undefined)
  assert.equal(protectedImage.required_detail_covered, true)
  assert.equal(protectedImage.required_image_covered, undefined)
  assert.equal((await inspectImage({ ...upload, keep_visible: detail })).required_detail_covered, true)
  shapes.set(mask.id, { ...mask, x: 0, y: 0, props: { ...mask.props, kind: 'ellipse', w: 100, h: 120 } })
  const badge = await inspectImage({ ...upload, keep_visible: detail })
  assert.equal(badge.required_detail_covered, true)
  assert.equal(badge.required_image_covered, undefined)
  assert.equal(badge.required_detail_overlap, undefined)
  assert.deepEqual(badge.detail_crop, protectedImage.detail_crop)
  shapes.set(mask.id, mask)
  mask.props.w--
  const partialDetail = await inspectImage({ ...upload, keep_visible: detail })
  assert.equal(partialDetail.required_detail_covered, undefined)
  assert.equal(partialDetail.required_detail_overlap, true)
  assert.deepEqual(partialDetail.detail_crop, protectedImage.detail_crop)
  shapes.set(id, { ...shape, y: 80 })
  const movedDetail = await inspectImage({ ...upload, keep_visible: detail })
  assert.deepEqual(movedDetail.detail_crop, { x: 14, y: 100, width: 35, height: 60 })
  assert.equal(movedDetail.required_detail_overlap, undefined)
  shapes.set(id, shape)
  shapes.delete(mask.id)
  await assert.rejects(exportBoard(other, upload), /required_upload/)
  assert.deepEqual(await check(), [0])
  assert.equal((await contrast(exactText)).required_text_panel_overlaps, undefined)
  panel.x = 89
  assert.deepEqual((await contrast(exactText)).required_text_panel_overlaps, [0])
  assert.deepEqual((await contrast({ _row_text_ids: [note.id] })).row_text_panel_overlaps, [0])
  panel.x = 90
  assert.equal((await contrast(exactText)).required_text_panel_overlaps, undefined)
  panel.x = 5
  // The measured label is x=10..90, y=10..35. A badge can obscure
  // its last digit, or miss it entirely despite overlapping bounds.
  for (const kind of ['rect', 'ellipse']) {
    const stops = [{ offset: 0, color: '#fff' }, { offset: 1, color: '#123456ff' }]
    const props = { ...panel.props, kind, radius: 20, w: 100, h: 100, stops,
      fillType: kind === 'rect' ? 'linear' : 'radial', angle: 30 }
    const badge = { ...panel, x: 0, y: kind === 'rect' ? 0 : -28, props }
    shapes.set(panel.id, badge)
    assert.deepEqual(await check(), [0])
    stops[1].color = '#12345600'
    assert.equal(await check(), undefined)
    assert.equal((await contrast(exactText)).required_text_panel_overlaps, undefined)
    stops[1].color = '#123'
    for (const [x, y] of [[89, 34], [90, -27.5], [89, -27.5]]) {
      Object.assign(badge, { x, y })
      const result = await contrast(exactText)
      assert.equal(result.required_text_covered, undefined)
      assert.deepEqual(result.required_text_panel_overlaps, x === 89 && y < 0 ? [0] : undefined)
    }
  }
  shapes.set(panel.id, panel)
  panel.props.fill = '#ffffff80'
  assert.equal(await check(), undefined)
  shapes.delete(panel.id)
  // Even a partial image overlap needs visual review. Touching the edge does not.
  const photo = { ...duplicateImage, x: 89, y: 12, opacity: 1, props: { ...duplicateImage.props, w: 20, h: 20 } }
  shapes.set(photo.id, photo)
  await assert.rejects(exportBoard(frame, upload), /required_upload/, 'two uses of one upload are ambiguous')
  const overlaps = async () => (await LAYOUT_HANDLERS.export_artboard(preview,
    { id: frame.id, width: 200, height: 200, ...exactText }, () => {}, '') as any).required_text_image_overlaps
  assert.deepEqual(await overlaps(), [0])
  const table = { id: frame.id, width: 200, height: 200, _row_text_ids: [note.id] }
  const rowsOnly = await LAYOUT_HANDLERS.export_artboard(preview, table, () => {}, '') as any
  assert.deepEqual(rowsOnly.row_text_image_overlaps, [0])
  const both = await LAYOUT_HANDLERS.export_artboard(preview, { ...table, ...exactText }, () => {}, '') as any
  assert.deepEqual(both.required_text_image_overlaps, [0])
  assert.equal(both.row_text_image_overlaps, undefined)
  // A second label can collide even when the price or condition is above it.
  const rival = { ...time, id: 'shape:second-label', x: 89, props: { ...time.props, text: 'Limit' } }
  shapes.set(rival.id, rival)
  const mixed = await contrast(exactText)
  assert.deepEqual(mixed.required_text_label_overlaps, [0])
  assert.deepEqual(mixed.required_text_image_overlaps, [0])
  photo.x = 90
  assert.equal(await overlaps(), undefined)
  shapes.delete(time.id)
  shapes.set(time.id, time)
  assert.deepEqual((await contrast(table)).row_text_label_overlaps, [0])
  rival.opacity = 0
  assert.equal((await contrast(exactText)).required_text_label_overlaps, undefined)
  rival.opacity = 1
  rival.x = 90
  assert.equal((await contrast(exactText)).required_text_label_overlaps, undefined)
  shapes.delete(rival.id)
  Object.assign(globalThis, { createImageBitmap: bitmap })
  shapes.set(canvasCopy.id, duplicateImage)
  assets.delete(shapes.get(otherImage.id).props.assetId)
  shapes.delete(otherImage.id)

  for (const layer of [other, ...copies]) shapes.delete(layer.id)
  shapes.delete(note.id)

  const shapeCount = shapes.size
  observeRead(() => { shapes.set(id, { ...shape, x: shape.x + 5 }) })
  await assert.rejects(place(args), /destination frame changed/, 'must detect a moved child with an unchanged frame')
  assert.equal(shapes.size, shapeCount)
  assert.equal(assets.size, 1)

  const updatedSource = '/api/view?filename=changed.png&type=input&subfolder=comfyart'
  observeRead(() => {
    assets.set(asset.id, { ...asset, props: { ...asset.props, src: updatedSource } })
  })
  await assert.rejects(place(args), /destination frame changed/, 'must detect a replaced child asset with an unchanged frame')
  assert.equal(shapes.size, shapeCount)
  assert.equal(assets.size, 1)
  assert.deepEqual(await locate(second), hits(second, []))

  observeRead(() => { shapes.set('shape:outside', { id: 'shape:outside', parentId: 'page:page' }) })
  const unrelated = await place(args)
  assert.ok(shapes.has(unrelated.id), 'an unrelated edit should allow placement')
  assert.equal(shapes.size, shapeCount + 2)
  assert.equal(assets.size, 2)
  observeRead(() => {})

  const sequential = await place(args)
  assert.ok(shapes.has(sequential.id), 'a new call can use the updated frame revision')
  const raceShapes = shapes.size
  const raceAssets = assets.size
  const outcomes = await Promise.allSettled([place(args), place(args)])
  assert.equal(outcomes.filter((result) => result.status === 'fulfilled').length, 1)
  const stale = outcomes.find((result) => result.status === 'rejected')
  assert.match(stale?.reason.message, /destination frame changed/)
  assert.equal(shapes.size, raceShapes + 1)
  assert.equal(assets.size, raceAssets + 1)

  const { id: attachmentId, ...attachmentReceipt } = await place({
    id: 'loose:0', _attached_image: asset.props.src, frame: frame.id,
    x: 4, y: 6, width: 75.25, height: 120,
    crop: { left: .125, top: 0, right: .75, bottom: 1 },
  })
  assert.ok(shapes.has(attachmentId))
  assert.deepEqual(attachmentReceipt, { crop_width_px: 1.25, crop_height_px: 2, scale_x: 60.2, scale_y: 60 })

  const target = { frame: frame.id, x: 4, y: 6 }
  const portrait = { ...target, skill_image: result.skill_image, width: 50, height: 100 }
  const landscape = { ...target, id: canvasCopy.id, width: 100, height: 50 }
  const { id: portraitId, ...portraitReceipt } = await place({
    ...portrait, keep_visible: { left: .5, top: .25, right: .875, bottom: .75 },
  })
  assert.deepEqual(portraitReceipt, {
    crop_width_px: 1, crop_height_px: 2, scale_x: 50, scale_y: 50,
    applied_crop: { left: .375, top: 0, right: .875, bottom: 1 },
  })
  assert.deepEqual(shapes.get(portraitId).props.crop, {
    topLeft: { x: .375, y: 0 }, bottomRight: { x: .875, y: 1 },
  })
  const { id: landscapeId, ...landscapeReceipt } = await place({
    ...landscape, keep_visible: { left: .25, top: .125, right: .75, bottom: .5 },
  })
  assert.deepEqual(landscapeReceipt, {
    crop_width_px: 2, crop_height_px: 1, scale_x: 50, scale_y: 50,
    applied_crop: { left: 0, top: .125, right: 1, bottom: .625 },
  })
  assert.deepEqual(shapes.get(landscapeId).props.crop, {
    topLeft: { x: 0, y: .125 }, bottomRight: { x: 1, y: .625 },
  })
  assert.equal(shapes.get(landscapeId).props.assetId, shape.props.assetId)

  const writes = shapes.size
  const assetCount = assets.size
  await assert.rejects(place({
    ...portrait, keep_visible: { left: .125, top: .25, right: .875, bottom: .75 },
  }), /keep_visible/)
  await assert.rejects(place({ ...landscape, keep_visible: null }), /keep_visible/)
  assert.equal(shapes.size, writes)
  assert.equal(assets.size, assetCount)

  const reads = requests.length
  await assert.rejects(place({ ...args, id }), /either a canvas id or a skill_image/)
  await assert.rejects(place({ ...args, skill_image: { id: second, path: 'references/missing.png' } }), /installed local image/)
  const imageList = [...skillFiles.keys()].find((key) => key.endsWith(`/${second}/images.json`))!
  const originalFiles = skillFiles.get(imageList)!
  skillFiles.set(imageList, JSON.stringify({ [path]: 'https://example.invalid/private.png' }))
  await assert.rejects(skillTool({ action: 'read', id: second, path }), /installed local image/)
  const previewSource = async (input: object) => LAYOUT_HANDLERS.view_canvas(editor, input, () => {}, '')
  await assert.rejects(previewSource({ skill_image: result.skill_image, ids: [id] }), /alone/)
  await assert.rejects(previewSource({ skill_image: result.skill_image }), /installed local image/)
  await assert.rejects(place(args), /installed local image/)
  assert.equal(requests.length, reads, 'an untrusted stored URL was never resolved')
  skillFiles.set(imageList, originalFiles)
  await assert.rejects(place({ ...args, width: 100 }), /aspect ratio/)
  observeRead(() => { shapes.delete(frame.id) })
  await assert.rejects(place(args), /destination must be a frame/)
  assert.equal(shapes.size, writes - 1)
  assert.equal(assets.size, assetCount)
  return ids
}

const installedIds = await main()
console.log('Bundled image discovery, placement, and refusal paths passed.')

if (process.env.SKILL_PAGE_REPORT) {
  const escaped = JSON.stringify({ path: '\\"'.repeat(560), label: '亮部 🖌️' })
  const unicode = 'a'.repeat(2999) + '🖌️打开原件。'
  const instructions = '按确认的参考图配色。保留原件和可编辑文字。'.repeat(200)
  const description = '目录预览 🖌️ 带引号和斜线。'.repeat(240)
  const files = Object.fromEntries(Array.from({ length: 160 }, (_, i) => [
    `wire-proof/notes/asset-review-${i}.md`,
    strToU8('Use the confirmed reference.'),
  ]))
  const zipped = zipSync({
    ...files,
    'wire-proof/SKILL.md': strToU8(`---\nname: Wire proof\ndescription: ${JSON.stringify(description)}\n---\n\n${instructions}`),
    'wire-proof/recipe.json': strToU8(escaped),
    'wire-proof/reference.md': strToU8(unicode),
  })
  const { skill } = await importZip(new File([new Uint8Array(zipped)], 'wire-proof.zip'))
  const query = { action: 'read', id: skill.id }
  type Page = { content?: string; instructions?: string; next_offset?: number | null }
  async function readAll(path?: string) {
    const args = { ...query, ...(path ? { path } : {}) }
    const first = await skillTool(args) as Page
    const pages = [first]
    let offset = first.next_offset
    while (offset != null) {
      const page = await skillTool({ ...args, offset }) as Page
      assert.ok(page.next_offset == null || page.next_offset > offset, 'page advances')
      pages.push(page)
      offset = page.next_offset
    }
    return pages
  }
  await writeFile(process.env.SKILL_PAGE_REPORT, JSON.stringify({
    catalog: {
      expected: [...installedIds, skill.id, ...listedSkills(BUILTIN_SKILLS).map((item) => item.id)],
      pages: await directoryPages({}),
      matches: await directoryPages({ query: ' IDENTITY Kit ', limit: 4 }),
      expected_matches: installedIds,
      preview: await skillTool({ action: 'list', query: 'wire-proof' }),
      empty: await skillTool({ action: 'list', query: 'not-a-listed-skill-438en' }),
      past: await skillTool({ action: 'list', offset: 1000 }),
      resources_past: await skillTool({ action: 'resources', id: skill.id, offset: 1000 }),
    },
    escaped: { original: escaped, pages: await readAll('recipe.json') },
    unicode: { original: unicode, pages: await readAll('reference.md') },
    instructions: { original: instructions, pages: await readAll() },
    one: await skillTool({ ...query, path: 'reference.md', offset: 2999, limit: 1 }),
  }))
  const term = 'visual rhythm'
  const long = '🖌'.repeat(124) + term + '🖌'.repeat(140)
  skillFiles.set(`${folder(skill.id)}/SKILL.md`, `---\nname: Wire proof\ndescription: |\n  ${long}\ntags:\n  - hidden-tag\n---\nBody`)
  const found = await skillTool({ action: 'list', query: term }) as { skills: Array<{ id: string; description: string }> }
  const hit = found.skills.find((item) => item.id === skill.id)
  assert.ok(hit, 'match the full description before truncating the preview')
  const preview = hit.description
  assert.ok(preview.includes(term) && preview.length <= 181)
  assert.equal(new TextDecoder().decode(strToU8(preview)), preview)
  assert.deepEqual((await directoryPages({ query: 'hidden-tag' }))[0].skills, [])
}
{
  const ids: string[] = []
  async function install(slug: string, header: string, name: string, description: string) {
    const body = 'Check bodymarker before export.'
    const zip = zipSync({
      [`${slug}/SKILL.md`]: strToU8(`---\n${header}\n---\n\n${body}`.replace(/\n/g, '\r\n')),
      [`${slug}/notes.md`]: strToU8('Use resourcemarker for drafts.'),
    })
    const { skill } = await importZip(new File([new Uint8Array(zip)], `${slug}.zip`))
    ids.push(skill.id)
    const saved = await skillTool({ action: 'read', id: skill.id }) as typeof skill
    assert.deepEqual([saved.name, saved.description, saved.instructions], [name, description, body])
  }
  await install('contact-sheet', 'name: "Contact Sheet"\ndescription: >-\n  Curate a Fieldfolio\n  for 纪实作品.',
    'Contact Sheet', 'Curate a Fieldfolio for 纪实作品.')
  await install('caption-guide', 'description: |\n  Edit Fieldfolio captions\n  for 纪实作品.\nname: Caption Guide',
    'Caption Guide', 'Edit Fieldfolio captions for 纪实作品.')
  await install('fieldfolio', 'description:\nname: Fieldfolio', 'Fieldfolio', '')
  const matchingIds = async (query: string, limit?: number) =>
    (await directoryPages({ query, limit })).flatMap((page) => page.skills.map(({ id }) => id))
  assert.deepEqual(await matchingIds('纪实作品', 1), ids.slice(0, 2))
  const ranked = [ids[2], ...ids.slice(0, 2)]
  assert.deepEqual(await matchingIds(' fIeLdFoLiO ', 1), ranked)
  assert.deepEqual(await matchingIds('fieldfolio'), ranked)
  assert.deepEqual(await matchingIds('Fieldfolio for 纪实'), [ids[0]])
  assert.deepEqual(await matchingIds('bodymarker'), [])
  assert.deepEqual(await matchingIds('resourcemarker'), [])
}
process.exit(0)
