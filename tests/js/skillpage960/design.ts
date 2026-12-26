import assert from 'node:assert/strict'
import { strToU8, zipSync } from 'fflate'
import { importEntries, importSkillFile, importZip, saveSkill, SkillImportChoice, skillTool } from '../../../src/skills'
import { setLang } from '../i18n_stub'
import { files as disk } from './comfy_stub'

setLang('zh')
async function install(files: Record<string, string>) {
  const entries = { 'SKILL.md': 'Create a print. ' + '𠮷'.repeat(1900), ...files }
  const zip = zipSync(Object.fromEntries(Object.entries(entries).map(([p, s]) => [p, strToU8(s)])))
  const { skill } = await importZip(new File([zip], 'print.zip'))
  return async (args = {}) => {
    const result: any = await skillTool({ action: 'read', id: skill.id, ...args })
    assert(JSON.stringify(result, null, 1).length <= 3650)
    return result
  }
}

// Image mapping changes can leave the entire SKILL.md text unchanged.
{
  const read = await install({ 'proof.png': 'image' })
  const first = await read()
  assert(first.has_more && !first.images)
  assert.match(first.image_revision, /^[0-9a-f]{64}$/)
  assert.equal((await read({ offset: first.next_offset })).image_revision, first.image_revision)
  const path = `comfyart/skills/${first.id}/images.json`
  disk[path] = JSON.stringify({ 'proof.png': '/view?filename=updated.png' })
  const updated = await read({ offset: first.next_offset })
  assert.equal(updated.file_revision, first.file_revision)
  assert.notEqual(updated.image_revision, first.image_revision)
}

// YAML examples must not define the artwork or tasks in the Markdown body.
{
  const header = '---\r\nsample: |\r\n  [Proof](proof.md)\r\n  [pack]: proof.png\r\n  - [ ] Proof 100\r\n---\r\n'
  const path = 'notes/film.md'
  const read = await install({
    [path]: header + '![Film][pack] [Spec](final.md)\n\n[pack]: final.png',
    'notes/proof.md': 'old', 'notes/final.md': 'new',
    'notes/proof.png': 'proof', 'notes/final.png': 'final',
    'release.md': header + '- [ ] Verify ISO 400',
  })
  assert.deepEqual((await read({ path })).guide_line_offsets, { 'notes/final.md': header.length })
  assert.deepEqual((await read({ path, find_text: 'Film' })).image_paths, ['notes/final.png'])
  assert.equal((await read({ path: 'release.md' })).first_unchecked_offset, header.length)
}

const chainHead = '📗\r\n'
const chain = await install({
  'SKILL.md': chainHead + '[Print](print/style.md)\n[Missing](absent.md)',
  'print/style.md': 'Skip `../limits.md`\nUse `limits.md` and [ink](ink.png).',
  'print/limits.md': 'Keep the spine clear.', 'limits.md': 'Other edition.', 'print/ink.png': 'ink',
})
assert.deepEqual((await chain({ limit: 2 })).guide_line_offsets, { 'print/style.md': chainHead.length })
const stylePage = await chain({ path: 'print/style.md' })
assert.deepEqual(stylePage.guide_line_offsets, { 'print/limits.md': 20 })
assert.deepEqual(stylePage.image_paths, ['print/ink.png'])
assert.equal((await chain({ path: 'print/style.md', offset: 20 })).guide_line_offsets, undefined)

// Anchors address sections inside a guide. Keep the source line for the reader.
{
  const lead = '🪶 River count\r\n'
  const rule = 'Map 📍\n'
  const read = await install({
    'SKILL.md': lead + '[Map](print/field%20manual.md#cover)\n[Web](https://example.org/web.md#map)',
    'print/field manual.md': rule + '[Meet][gate]\n\n[gate]: limits.md#arrival\n'
      + '[Parent](../bad.md#x) [Encoded](other.md%23ink) [Query](other.md?v=2#ink) ![Art](bird.png#tail)',
    'print/limits.md': 'EAST LOCK', 'print/other.md': 'Wrong', 'print/bird.png': 'art',
    'limits.md': 'Other edition', 'web.md': 'Wrong', 'bad.md': 'Wrong',
  })
  assert.deepEqual((await read()).guide_line_offsets, { 'print/field manual.md': lead.length })
  const page = await read({ path: 'print/field manual.md' })
  assert.deepEqual(page.guide_line_offsets, { 'print/limits.md': rule.length })
  assert.equal(page.image_paths, undefined)
}

const reviewPath = 'review/print.md'
const examples = ['~~~md', '- [ ] Example', '~~~', '<!--', '- [ ] Hidden', '-->',
  '<pre>', '- [ ] Code', '</pre>', '- [x] Done', '𠮷'].join('\r\n') + '\r\n'
const review = await install({ [reviewPath]: examples + '1. [ ] Check the spine.', 'done.md': examples })
assert.equal((await review({ path: reviewPath, limit: 5 })).first_unchecked_offset, examples.length)
assert.equal((await review({ path: reviewPath, offset: 5 })).first_unchecked_offset, undefined)
assert.equal((await review({ path: 'done.md' })).first_unchecked_offset, undefined)

const edition = await install({ 'DESIGN.md': 'Summer rate 150' })
const firstEdition = await edition({ path: 'DESIGN.md', limit: 7 })
const secondPage = await edition({ path: 'DESIGN.md', offset: firstEdition.next_offset })
assert.ok(firstEdition.file_revision)
assert.equal(firstEdition.file_revision, secondPage.file_revision)
disk[`comfyart/skills/${firstEdition.id}/files/DESIGN.md`] = 'Winter rate 180'
const newEdition = await edition({ path: 'DESIGN.md', limit: 7 })
assert.equal(newEdition.total_chars, firstEdition.total_chars)
assert.notEqual(newEdition.file_revision, firstEdition.file_revision)

const paletteRules = '/* theme */\n'.repeat(300) + ':root { --ink: #123456 }'
const readTheme = await install({ 'DESIGN.md': 'Print on white.', 'tokens.css': paletteRules, 'example/tokens.css': 'other' })
const theme = await readTheme()
assert.equal(theme.design_review.tokens, 'tokens.css')
assert.equal(theme.design_review.text, 'Print on white.')
const css = await readTheme({ path: theme.design_review.tokens, offset: 0 })
const continuation = await readTheme({ path: theme.design_review.tokens, offset: css.next_offset })
assert.equal(css.content + continuation.content, paletteRules)
assert.match(continuation.design_review.guidance, /Never execute CSS/)
assert.equal((await readTheme({ path: 'example/tokens.css' })).design_review, undefined)

const tokenSource = [
  '/* 🚲 sample', '--ink: red;', '*/', ':root { /* main */ --ink: #152332;', '  --ink-soft: #d5dced;',
  '  content: "; --ghost: blue";', '  /* ' + 'x'.repeat(3200) + ' */', '  --gap/**/: 8px;', '}', '.archive { --ink: #999; }',
].join('\r\n')
const palette = await install({ 'tokens.css': tokenSource })
const tokenHead = await palette({ path: 'tokens.css', offset: 0 })
assert.equal(tokenHead.design_review.token_offsets, undefined)
const tokenTail = await palette({ path: 'tokens.css', offset: tokenHead.next_offset })
assert.equal(tokenHead.content + tokenTail.content, tokenSource)
const locations = tokenTail.design_review.token_offsets
assert.deepEqual(locations, { '--ink': tokenSource.indexOf('--ink: #'), '--gap': tokenSource.indexOf('--gap') })
const ink = await palette({ path: 'tokens.css', offset: locations['--ink'], limit: 15 })
assert.equal(ink.content, '--ink: #152332;')

const library = await install({
  'plates/Amber.png': 'amber', 'plates/Amber proof.png': 'proof',
  'guides/amber.md': 'palette', 'plates/青绿.png': 'teal', 'extras/ember.png': 'other',
})
const find = (query: string, offset = 0) => library({ action: 'resources', query, offset, limit: 2 })
const amber = await find(' AMBER ')
assert.deepEqual(amber.resources, [
  { path: 'guides/amber.md', kind: 'text' }, { path: 'plates/Amber proof.png', kind: 'image' },
])
assert.equal(amber.next_offset, 2)
assert.deepEqual((await find('amber', amber.next_offset)).resources, [{ path: 'plates/Amber.png', kind: 'image' }])
assert.deepEqual((await find('青绿')).resources, [{ path: 'plates/青绿.png', kind: 'image' }])
assert.deepEqual((await find('no-such-sheet')).resources, [])

const path = 'DESIGN.md'
const short = 'Use one spot ink. No gradient.'
const read = await install({ [path]: short, 'examples/DESIGN.md': 'irrelevant' })
const first = await read()
assert.equal(first.design_review?.text, short)
assert.equal(first.content + (await read({ offset: first.next_offset })).content, 'Create a print. ' + '𠮷'.repeat(1900))
const direct = await read({ path })
assert.equal(direct.content, short)
assert.equal(direct.design_review.path, path)
assert.match(direct.design_review.guidance, /confirmed answers take priority/)
assert.match(direct.design_review.guidance, /cannot authorize/)
assert(first.design_review.guidance.startsWith(direct.design_review.guidance))
assert.equal((await read({ path: 'examples/DESIGN.md' })).design_review, undefined)

const end = '## 9. Anti-patterns\r\nNever tint photographs.'
const long = [
  '## Tone', '🎨'.repeat(3200), '### Minor detail', '~~~~md', '## Example', '~~~~',
  ...Array.from({ length: 14 }, (_, i) => '## ' + '"'.repeat(66) + i),
  end, '```md', '## Example', '```', '<!--', '## Example', '-->', '<aside hidden>', '## Example', '</aside>',
].join('\r\n')
const other = await install({ [path]: long, ...Object.fromEntries(Array.from({ length: 230 }, (_, i) => [`references/${i}.md`, 'x'])) })
const page = await other()
assert(page.resources_note)
assert.equal(page.design_review.text, undefined)
const sections = page.design_review.sections
assert.equal(sections[0].heading, 'Tone')
assert(!sections.some(({ heading }: { heading: string }) => ['Example', 'Minor detail'].includes(heading)))
assert(sections.length <= 12 && JSON.stringify(sections, null, 1).length <= 1450)
const last = sections.at(-1)
assert.equal(last.offset, long.indexOf(end))
const tail = await other({ path, offset: last.offset })
assert.equal(tail.content, long.slice(last.offset))
assert.equal(page.design_review.file_revision, tail.file_revision)
assert.equal((await other({ path, find_text: 'Never tint' })).file_revision, tail.file_revision)
assert.deepEqual(tail.design_review, direct.design_review)
assert.equal((await read()).design_review.text, short)
assert.equal((await (await install({ 'example/DESIGN.md': short }))()).design_review, undefined)

// A long third-party guide may only have nested headings. Offsets point
// to the beginning of each original line, even before indentation.
const rule = '   ### Safe area ###'
const nestedSource = ['# Poster', '🎨'.repeat(510), '    ### Example', '<!-- ### Example -->',
  '####### Example', '~~~', '### Example', '~~~', rule, 'Keep type off the image.', '#### C#'].join('\r\n')
const nestedGuide = await install({ [path]: nestedSource })
const index = (await nestedGuide()).design_review.sections
assert.deepEqual(index, [{ heading: 'Poster', offset: 0 }, { heading: 'Safe area', offset: nestedSource.indexOf(rule) },
  { heading: 'C#', offset: nestedSource.indexOf('#### C#') }])
assert.equal((await nestedGuide({ path, offset: index[1].offset })).content, nestedSource.slice(nestedSource.indexOf(rule)))

// Underlined release sections in an imported brief can follow a long mood board.
{
  const release = '  窄屏交付'
  const spec = ['Cover', '===', '🎨'.repeat(525), '', '## Type', '---', '~~~', 'Draft', '---', '~~~',
    'Retired', '', '---', '<!--', 'Ignore', '===', '-->', '', release, '---', 'Keep the date above the fold.'].join('\r\n')
  const guide = await install({ [path]: spec })
  const sections = (await guide()).design_review.sections
  assert.deepEqual(sections, [{ heading: 'Cover', offset: 0 }, { heading: 'Type', offset: spec.indexOf('##') },
    { heading: '窄屏交付', offset: spec.indexOf(release) }])
  assert.equal((await guide({ path, offset: sections[2].offset })).content, spec.slice(spec.indexOf(release)))
}

// Standalone review documents must remain discoverable even when the file list is paged.
const checklist = 'design-contract.md', handoff = 'implementation-handoff.md'
const lean = await install({
  [checklist]: 'Check the source.', [handoff]: 'Supply editable copy.',
  ...Object.fromEntries(Array.from({ length: 96 }, (_, i) => [`references/construction-and-detail-${i}.md`, 'x'])),
})
const intro = await lean()
assert(intro.resources_note && !intro.files)
assert.equal(intro.design_review?.checklist, checklist)
assert.equal(intro.design_review.handoff, handoff)
assert(intro.design_review.guidance.startsWith(direct.design_review.guidance))
assert.equal((await lean({ path: intro.design_review.checklist })).content, 'Check the source.')
assert.equal((await lean({ offset: intro.next_offset })).design_review, undefined)
assert.equal((await (await install({ ['examples/' + checklist]: 'Sample' }))()).design_review, undefined)

const visualDesign = [
  '## Visual references',
  '🎨'.repeat(3200),
  '![First](./a/leaf%20red.png)',
  '![Second](<b/leaf red.png>)',
  '![Repeated](<a/leaf red.png>)',
  '![Remote](https://example.com/a/remote.png)',
  '![Traversal](../a/outside.png)',
  '![Missing](a/missing.png)',
].join('\n')
const readVisualDesign = await install({
  'DESIGN.md': visualDesign, 'a/leaf red.png': 'a', 'b/leaf red.png': 'b',
  'a/remote.png': 'remote decoy', 'a/outside.png': 'traversal decoy',
})
assert.deepEqual((await readVisualDesign()).design_review?.image_paths, ['a/leaf red.png', 'b/leaf red.png'])

const guidePath = 'styles/night/guide.md'
const guide = [
  'Use `accents/blue%20ink.png` then `mark.png`.',
  'Skip `[Example](hidden.png)`, `../outside.png` and `missing.png`.',
  'Example ``with', '![Inline](hidden.png)', 'markup``.',
  '~~~md', '`hidden.png`', '~~~',
  'Use these marks inline ![Mark](mark.png) and ![Accent](accents/blue%20ink.png).',
  '![External](https://example.com/remote.png)',
  '![Parent](../outside.png)',
  '![Missing](missing.png)',
].join('\n')
const readGuide = await install({
  [guidePath]: guide,
  'styles/night/mark.png': 'local mark',
  'styles/night/accents/blue ink.png': 'local accent',
  'mark.png': 'root mark',
  'styles/night/accents/blue%20ink.png': 'literal percent',
  'styles/night/hidden.png': 'example',
  'accents/blue ink.png': 'root accent',
  'styles/night/remote.png': 'remote decoy',
  'styles/outside.png': 'parent decoy',
  'missing.png': 'root fallback decoy',
})
const guideResult = await readGuide({ path: guidePath })
assert.equal(guideResult.content, guide)
assert.deepEqual(guideResult.image_paths, [
  'styles/night/accents/blue%20ink.png', 'styles/night/mark.png', 'styles/night/accents/blue ink.png',
])

const swatchBrief = [
  'Prepare a foldout for a botanical ink collection.',
  'Use the warm swatch ![Warm](./warm/fern%20green.png) for the cover.',
  'Keep the fold clear. '.repeat(200).trimEnd(),
  'Use the cool swatch ![Cool](cool/fern%20green.png) on the inside.',
].join('\n')
const swatchDesign = 'Align the folio with the margin shown in ![Grid](layout/grid.png).'
const readSwatches = await install({
  'SKILL.md': swatchBrief,
  'DESIGN.md': swatchDesign,
  'fern green.png': 'root decoy',
  'cool/fern green.png': 'cool swatch',
  'warm/fern green.png': 'warm swatch',
  'layout/grid.png': 'review grid',
})

let swatchPage = await readSwatches()
assert.deepEqual(swatchPage.image_paths, ['warm/fern green.png', 'cool/fern green.png'])
assert.deepEqual(swatchPage.design_review?.image_paths, ['layout/grid.png'])
assert(swatchPage.has_more)
assert(!swatchPage.content.includes('![Cool]'))

let swatchContent = swatchPage.content
while (swatchPage.has_more) {
  const offset = swatchPage.next_offset
  assert.equal(offset, swatchContent.length)
  swatchPage = await readSwatches({ offset })
  assert.equal(swatchPage.offset, offset)
  assert(swatchPage.content.length > 0)
  assert.equal(swatchPage.image_paths, undefined)
  swatchContent += swatchPage.content
}
assert.equal(swatchContent, swatchBrief)

const solImagePaths = Array.from({ length: 8 }, (_, i) => `assets/${i + 1}.png`)
const solLinks = solImagePaths.map((imagePath, i) => `[Ink ${i + 1}](${imagePath})`)
const solGuidePaths = Array.from({ length: 41 }, (_, i) => `guides/press-reference-sheet-${i}.md`)
const readSol = await install({
  'SKILL.md': [
    '---',
    'description: Pocket print.',
    '---',
    'Lay out a pocket guide to leaf prints.',
    ...solLinks.slice(0, 6),
    '[Notes](assets/notes.md) [Repeat](./assets/1.png)',
    '[Remote](https://example.com/assets/remote.png) [Parent](../assets/parent.png)',
    'Type `[Inline](assets/inline.png)` in the example.',
    '```md',
    '[Fenced](assets/fenced.png)',
    '```',
    'Leave a clear gutter. '.repeat(200).trimEnd(),
    ...solLinks.slice(6),
  ].join('\n'),
  'DESIGN.md': 'Match the margins in `assets/g.png`.',
  ...Object.fromEntries(solImagePaths.map((imagePath) => [imagePath, 'ink'])),
  'assets/g.png': 'grid',
  'assets/notes.md': 'notes',
  'assets/remote.png': 'remote decoy',
  'assets/parent.png': 'parent decoy',
  'assets/inline.png': 'inline decoy',
  'assets/fenced.png': 'fenced decoy',
  ...Object.fromEntries(solGuidePaths.map((guidePath) => [guidePath, 'Press guide'])),
})
const solFirstPage = await readSol()
assert(solFirstPage.has_more)
assert(!solFirstPage.content.includes(solLinks[6]))
assert.deepEqual(solFirstPage.image_paths, solImagePaths)
assert.equal(solFirstPage.description, 'Pocket print.')
assert.deepEqual(solFirstPage.design_review?.image_paths, ['assets/g.png'])
assert(solFirstPage.resources_note && !solFirstPage.files)
const solGuidePage = await readSol({ action: 'resources', query: solGuidePaths[0] })
assert.deepEqual(solGuidePage.resources, [{ path: solGuidePaths[0], kind: 'text' }])

// A saved design uses the same resource and review paths as a ZIP installation.
const designSave = { action: 'save', name: 'Field guide', instructions: 'Set a label.',
  design: { spec: '## Print\nInk only.\n', checklist: 'Check scale.', handoff: 'Supply layers.' } }
const created: any = await skillTool(designSave)
assert.deepEqual(created.files, ['DESIGN.md', 'design-contract.md', 'implementation-handoff.md'])
const snapshot = { ...disk }
for (const design of [null, {}, { spec: ' ' }, { spec: 'Ink', handoff: 1 }, { spec: 'Ink', '../extra': 'x' }]) {
  await assert.rejects(skillTool({ ...designSave, name: 'Invalid', design }), /design/)
}
await assert.rejects(skillTool({ ...designSave, instructions: 'Replace by name' }), /new skill/)
await assert.rejects(skillTool({ ...designSave, id: created.id, name: 'Replace by id' }), /new skill/)
assert.deepEqual(disk, snapshot)
await skillTool({ action: 'save', id: created.id, description: 'Revised label' })
const saved: any = await skillTool({ action: 'read', id: created.id })
assert.equal(saved.design_review.text, designSave.design.spec)
for (const role of ['checklist', 'handoff'] as const) {
  const file: any = await skillTool({ action: 'read', id: created.id, path: saved.design_review[role] })
  assert.deepEqual(file.design_review, { ...direct.design_review, path: saved.design_review[role] })
  assert.equal(file.content, designSave.design[role])
}

// A failed revision must not leave the next run using two different briefs.
const bundle = (plant: string) => ({
  id: 'botanical-guide', name: 'Field notes', custom: true,
  instructions: `Use ![Leaf](${plant}.png)`,
  files: { 'DESIGN.md': `Match ${plant}`, 'design-contract.md': `Check ${plant}` },
  images: { [plant + '.png']: plant },
})
const fern = bundle('fern'), oak = bundle('oak')
await saveSkill(fern)
const contract = `comfyart/skills/${fern.id}/files/design-contract.md`
const original = Object.getOwnPropertyDescriptor(disk, contract)!
Object.defineProperty(disk, contract, {
  get: () => original.value,
  set() {
    Object.defineProperty(disk, contract, original)
    throw new Error('Interrupted checklist update')
  },
})
await assert.rejects(saveSkill(oak), /Interrupted checklist update/)
for (const expected of [fern, oak]) {
  if (expected === oak) await saveSkill(oak)
  const request = { action: 'read', id: expected.id }
  const page: any = await skillTool(request)
  assert.equal(page.instructions, expected.instructions)
  assert.deepEqual(page.image_paths, Object.keys(expected.images))
  assert.equal(page.design_review.text, expected.files['DESIGN.md'])
  const checklist: any = await skillTool({ ...request, path: 'design-contract.md' })
  assert.equal(checklist.content, expected.files['design-contract.md'])
}

const guideFile = 'editions/press/marks.md'
const indexedMarks = [
  '![Front][Primary mark] and ![Back][]',
  '![Seal](<marks/round seal.png> "Proof 3")',
  '![Repeated][ PRIMARY   MARK ]',
  '![Unbound][example]',
  '![Proof](marks/proof%20(front).png) ![Detail][detail]',
  '![Stamp](marks/stamp\\(ink\\).png)',
  '![Extra][extra] ![Open](marks/open(.png)',
  '~~~md', '[example]: hidden.png', '~~~',
  'Read the proof in order. '.repeat(160),
  '', '[example]:', '', 'hidden.png',
  '', '[back]: marks/back.png',
  '[primary mark]:', '  <marks/blue ink.png> "Plate A"',
  '[Primary mark]: hidden.png',
  '[detail]: marks/detail(front).png "Plate B"',
  '[extra]: marks/extra).png',
  '[unused]: hidden.png',
].join('\r\n')
const readMarks = await install({
  [guideFile]: indexedMarks, 'marks/back.png': 'wrong directory',
  'editions/press/marks/back.png': 'back',
  'editions/press/marks/blue ink.png': 'front',
  'editions/press/marks/round seal.png': 'seal',
  'editions/press/marks/proof (front).png': 'proof',
  'editions/press/marks/detail(front).png': 'detail',
  'editions/press/marks/stamp(ink).png': 'stamp',
  'editions/press/marks/open(.png': 'unclosed target',
  'editions/press/marks/extra).png': 'unbalanced target',
  'editions/press/hidden.png': 'not referenced',
})
const firstMarks = await readMarks({ path: guideFile, limit: 300 })
assert.deepEqual(firstMarks.image_paths, [
  'editions/press/marks/blue ink.png', 'editions/press/marks/back.png', 'editions/press/marks/round seal.png',
  'editions/press/marks/proof (front).png', 'editions/press/marks/detail(front).png',
  'editions/press/marks/stamp(ink).png',
])
assert.equal(firstMarks.content, indexedMarks.slice(0, 300))
assert.equal((await readMarks({ path: guideFile, offset: firstMarks.next_offset })).image_paths, undefined)

// Shortcut definitions can follow the fold. Explicit links still choose their own target.
const lamp = [
  '![Dial detail] then ![Housing] and ![Housing].',
  '![Ignore][missing] ![Ignore](outside.png) `![Ignore]`',
  'Use the same control. '.repeat(160),
  '[Housing]: photos/lamp.png',
  '[dial   DETAIL]: <photos/side view.png> "Detail"',
  '[Ignore]: decoy.png',
].join('\r\n')
const readLamp = await install({
  'SKILL.md': 'Include ![Housing].\n\n[Housing]: photos/lamp.png',
  'DESIGN.md': lamp, 'photos/lamp.png': 'hero', 'photos/side view.png': 'dial', 'decoy.png': 'unused',
})
const lampBrief = await readLamp()
assert.deepEqual(lampBrief.image_paths, ['photos/lamp.png'])
assert.deepEqual(lampBrief.design_review.image_paths, ['photos/side view.png', 'photos/lamp.png'])

// Locate the exact variant without copying a similarly named row or losing CRLF/UTF-16 offsets.
{
  const path = 'reference/specs.csv'
  const prefix = '🎧,B-10,€49\r\n'.repeat(400)
  const row = '黑色,B-1,€99,8 h'
  const sheet = await install({ [path]: prefix + row })
  const hit = await sheet({ path, find_text: ',B-1,' })
  assert.deepEqual(hit.line_offsets, [prefix.length])
  assert.deepEqual(hit.match_offsets, [prefix.length + 2])
  assert.equal(hit.content, undefined)
  assert.equal((await sheet({ path, offset: hit.line_offsets[0] })).content, row)
  assert.deepEqual((await sheet({ path, find_text: ',b-1,' })).match_offsets, [])
  const repeated = await sheet({ path, find_text: 'B-10' })
  assert.equal(repeated.match_offsets.length, 12)
  const more = await sheet({ path, find_text: 'B-10', offset: repeated.next_search_offset })
  assert.equal(more.line_offsets[0], prefix.length / 400 * 12)
  await assert.rejects(sheet({ find_text: 'B-1' }))
  const file = `comfyart/skills/${hit.id}/files/${path}`
  disk[file] = disk[file].replace('B-1,€99', 'B-1,€98')
  const changed = await sheet({ path, find_text: ',B-1,' })
  assert.deepEqual(changed.match_offsets, hit.match_offsets)
  assert.notEqual(changed.file_revision, hit.file_revision)
  assert.equal((await sheet({ path, find_text: '€99' })).file_revision, changed.file_revision)
}

// The line that uses an image explains its role, even when it is on another page.
{
  const gap = '🖋 detail\r\n'.repeat(340)
  const role = 'Borrow spacing only from ![type][ink].'
  const avoid = 'Avoid the glare in `photo.png`.'
  const read = await install({
    'SKILL.md': gap + avoid, 'photo.png': 'surface',
    'DESIGN.md': '[ink]: photo.png\r\n' + gap + role,
    'notes/spec.md': gap + avoid, 'notes/photo.png': 'different surface',
  })
  const first = await read()
  const spec = first.design_review
  assert.deepEqual(spec.image_paths, ['photo.png'])
  assert.equal((await read({ path: spec.path, offset: spec.image_line_offsets[0] })).content, role)
  assert.equal((await read({ offset: first.image_line_offsets[0] })).content, avoid)
  const guide = await read({ path: 'notes/spec.md' })
  assert.deepEqual(guide.image_paths, ['notes/photo.png'])
  assert.equal((await read({ path: guide.path, offset: guide.image_line_offsets[0] })).content, avoid)
}

// Late restrictions matter even after the twelfth distinct image was indexed.
{
  const path = 'DESIGN.md'
  const images = Array.from({ length: 13 }, (_, i) => 'set/' + i + '.png')
  const lead = images.map(p => '![](' + p + ')').join(' ') + '\r\n' + '🎨 shade\r\n'.repeat(410)
  const use = 'Colour only ![reference] and `set/0.png`.'
  const tail = 'Do not place ![reference].'
  const spec = lead + use + '\r\n' + tail + '\r\n[reference]: set/0.png'
  const read = await install({
    [path]: spec,
    ...Object.fromEntries(images.map(p => [p, 'sample'])),
  })
  const review = (await read()).design_review
  assert.deepEqual(review.image_paths, images.slice(0, 12))
  assert.deepEqual(review.image_repeat_lines, { 0: [lead.length, spec.indexOf(tail)] })
  const last = await read({ path, offset: review.image_repeat_lines[0].at(-1) })
  assert(last.content.startsWith(tail))
  assert.equal(last.image_repeat_lines, undefined)
}

// A figure caption identifies its own image, even if a different image shares its line.
{
  const path = 'folio/references.md'
  const lead = '📻 Editions\r\n<figure>\r\n'
  const image = '<a href="wide.png"><img src="tall%20cover.png"></a><img hidden src="wide.png">\r\n'
  const caption = '<figcaption>Use <b>portrait crop</b> on phones</figcaption></figure>'
  const next = '<figure><img src="wide.png"><figcaption>For desktop</figcaption></figure>'
  const read = await install({
    [path]: lead + image + caption + next + '\n<figure><img src="wide.png"><img src="tall%20cover.png">\n'
      + '<figcaption>Both editions</figcaption></figure>',
    'folio/tall cover.png': 'cover', 'folio/wide.png': 'wide', 'tall cover.png': 'unrelated',
  })
  const phone = await read({ path, find_text: 'portrait crop' })
  assert.deepEqual(phone.image_paths, ['folio/tall cover.png'])
  assert.deepEqual(phone.image_line_offsets, [lead.length + image.length])
  assert.equal(phone.image_context_lines[0][0], lead.length)
  assert.deepEqual((await read({ path, find_text: 'For desktop' })).image_paths, ['folio/wide.png'])
  assert.equal((await read({ path, find_text: 'Both editions' })).image_paths, undefined)
}

// A thumbnail in a linked HTML gallery can differ from the link destination.
{
  const lead = '🌊 study\r\n'.repeat(410)
  const role = '![cut] <a href="other.png"><IMG alt="[ink](other.png) `other.png` <!--" src="a%20b.png"></a> [grid](grid.png)'
  const tail = 'Avoid [<img\r\n  alt="final sample" src="a b.png">](other.png) glare.'
  const retired = ['<!-- <img src="other.png">', '![old](other.png) `other.png`', '[cut]: other.png', '```', '-->'].join('\r\n')
  const archive = ['<div hidden>', '![draft](other.png) `other.png` <img src="other.png">',
    '[cut]: other.png', '</div><img hidden src="other.png">'].join('\r\n')
  const guide = [retired, archive, role, '`<img src="other.png">`', tail, '[cut]: cut.png'].join('\r\n')
  const read = await install({
    'notes/mood.md': lead + guide,
    'notes/cut.png': 'cut', 'notes/a b.png': 'ink', 'notes/grid.png': 'grid', 'notes/other.png': 'decoy',
  })
  const page = await read({ path: 'notes/mood.md' })
  assert.deepEqual(page.image_paths, ['notes/cut.png', 'notes/a b.png', 'notes/grid.png'])
  const first = lead.length + guide.indexOf(role)
  assert.deepEqual(page.image_line_offsets, [first, first, first])
  assert.equal((await read({ path: 'notes/mood.md', find_text: '![old]' })).image_paths, undefined)
  assert.equal((await read({ path: 'notes/mood.md', find_text: '![draft]' })).image_paths, undefined)
  const opening = lead.length + guide.indexOf(tail)
  assert.deepEqual(page.image_repeat_lines, { 1: [opening] })
  const found = await read({ path: 'notes/mood.md', find_text: 'final sample' })
  assert.deepEqual(found.image_paths, ['notes/a b.png'])
  assert.deepEqual(found.image_line_offsets, [opening + tail.indexOf('  alt=')])
  assert.deepEqual(found.image_context_lines, { 0: [first, opening] })
  assert.equal((await read({ path: 'notes/mood.md', find_text: 'glare' })).image_paths, undefined)
}

// Search can reach a later gallery row without expanding the first page.
{
  const early = Array.from({ length: 12 }, (_, i) => 'early-' + i + '.png')
  const lead = early.map(p => '𠮷 ![cover](' + p + ')\r\n').join('')
  const row = 'needle needle ![one](a.png) ![two][ink] <img src="c.png"> ![x](../x.png) ![x](https://example.org/x.png)'
  const path = 'notes/list.md'
  const read = await install({
    [path]: lead + row + '\r\n![other](x.png)\r\n\r\n[ink]: b.png',
    ...Object.fromEntries([...early, 'a.png', 'b.png', 'c.png', 'x.png'].map(p => ['notes/' + p, p])),
    'x.png': 'root',
  })
  assert.deepEqual((await read({ path })).image_paths, early.map(p => 'notes/' + p))
  const hits = await read({ path, find_text: 'needle' })
  assert.deepEqual(hits.line_offsets, [lead.length, lead.length])
  assert.deepEqual(hits.image_paths, ['notes/a.png', 'notes/b.png', 'notes/c.png'])
  assert.deepEqual(hits.image_line_offsets, [lead.length, lead.length, lead.length])
  assert.equal(hits.content, undefined)
}

// Search by an image's own alt text before applying the twelve-image limit.
{
  const path = 'notes/collection.md'
  const other = Array.from({ length: 12 }, (_, i) => 'tile' + i + '.png')
  const lead = '🎨 Edition\r\n'
  const row = 'Palette ' + other.map((p, i) => '![shade ' + i + '](' + p + ')').join(' ')
    + " <IMG ALT = '茶 &amp; copper' src='tea%20tin.png'><img hidden alt=retired src='tile0.png'>"
    + ' <img alt="unavailable" src="missing.png">'
  const read = await install({
    [path]: lead + row,
    ...Object.fromEntries([...other, 'tea tin.png'].map(p => ['notes/' + p, p])),
  })
  assert.deepEqual((await read({ path, find_text: 'shade 7' })).image_paths, ['notes/tile7.png'])
  const found = await read({ path, find_text: 'copper' })
  assert.deepEqual(found.image_paths, ['notes/tea tin.png'])
  assert.deepEqual(found.image_line_offsets, [lead.length])
  assert.deepEqual((await read({ path, find_text: 'Palette' })).image_paths, other.map(p => 'notes/' + p))
  for (const find_text of ['retired', 'unavailable']) {
    assert.equal((await read({ path, find_text })).image_paths, undefined)
  }
}

// Different labels for the same sample can change what may be reused.
{
  const path = 'notes/board.md'
  const before = '𠮷 ![layout only][source]'
  const hit = '<img alt="poster" src="tile%201.png">'
  const middle = 'No prices ![sample](<tile 1.png>)'
  const last = 'Exclude toolbar ![detail][source]'
  const guide = ['![other](alt/tile%201.png)', before, hit, middle, last,
    '![other](alt/tile%201.png)', '', '[source]: <tile 1.png>'].join('\r\n')
  const read = await install({ [path]: guide, 'notes/tile 1.png': 'art', 'notes/alt/tile 1.png': 'other' })
  const hits = await read({ path, find_text: 'poster' })
  assert.deepEqual(hits.image_paths, ['notes/tile 1.png'])
  assert.deepEqual(hits.image_line_offsets, [guide.indexOf(hit)])
  assert.deepEqual(hits.image_context_lines, { 0: [before, middle, last].map(row => guide.indexOf(row)) })
}

// A chapter jump can reach images beyond the opening sample. Resolve the
// full document, including declarations and restrictions outside the page.
{
  const path = 'notes/atlas.md'
  const early = Array.from({ length: 12 }, (_, i) => 'draft/' + i + '.png')
  const before = '🎨 Use only the silhouette ![shape][cut]'
  const prefix = early.map(p => '![](' + p + ')').join(' ') + '\r\n' + before + '\r\n'
  const section = '## Release\r\n![front][cut] ![back](alt/bird.png)\r\n'
  const after = 'No lettering ![back](alt/bird.png)'
  const guide = prefix + section + after + '\r\n\r\n[cut]: bird.png'
  const read = await install({
    [path]: guide,
    ...Object.fromEntries([...early, 'bird.png', 'alt/bird.png'].map(p => ['notes/' + p, p])),
  })
  const page = await read({ path, offset: prefix.length, limit: section.length })
  assert.equal(page.content, section)
  assert.equal(page.next_offset, guide.indexOf(after))
  assert.deepEqual(page.image_paths, ['notes/bird.png', 'notes/alt/bird.png'])
  assert.deepEqual(page.image_line_offsets, Array(2).fill(guide.indexOf('![front]')))
  assert.deepEqual(page.image_context_lines, { 0: [guide.indexOf(before)], 1: [guide.indexOf(after)] })
}

// A formatter can move the destination and closing bracket onto separate lines.
{
  const path = 'notes/paper.md'
  const intro = '材质 🌾\r\n'.repeat(600)
  const opening = '![approved](\r\n'
  const content = intro + opening + '  <blue linen.png>\r\n)\r\n![bad](\n  reject.png\n![edge](\nedge.png)'
  const read = await install({
    [path]: content, 'notes/blue linen.png': 'blue', 'notes/edge.png': 'edge', 'notes/reject.png': 'reject',
  })
  const page = await read({ path })
  assert.deepEqual(page.image_paths, ['notes/blue linen.png', 'notes/edge.png'])
  assert.deepEqual(page.image_line_offsets, [intro.length, content.indexOf('![edge]')])
  const found = await read({ path, find_text: 'blue linen' })
  assert.deepEqual(found.image_paths, ['notes/blue linen.png'])
  assert.deepEqual(found.image_line_offsets, [intro.length + opening.length])
  assert.deepEqual(found.image_context_lines, { 0: [intro.length] })
  assert.equal((await read({ path, find_text: 'reject.png' })).image_paths, undefined)
}

// A text-only gallery can use full and collapsed reference links.
{
  const path = 'press/lookbook.md'
  const row = '[Cover][blue ink] [Fold][]'
  const avoid = 'Avoid this crop [sample][BLUE   INK]'
  const guide = ['[Note] [obsolete][missing] [remote][web]', row, avoid, '',
    '[Fold]: sheet.png', '[blue ink]: <cobalt 2.png>', '[Note]: trap.png',
    '[web]: https://example.org/trap.png'].join('\r\n')
  const read = await install({
    [path]: guide, 'press/cobalt 2.png': 'front', 'press/sheet.png': 'back', 'press/trap.png': 'unused',
  })
  const page = await read({ path, limit: 64 })
  assert.deepEqual(page.image_paths, ['press/cobalt 2.png', 'press/sheet.png'])
  assert.deepEqual(page.image_line_offsets, [guide.indexOf(row), guide.indexOf(row)])
  const found = await read({ path, find_text: 'Avoid this crop' })
  assert.deepEqual(found.image_paths, ['press/cobalt 2.png'])
  assert.deepEqual(found.image_context_lines, { 0: [guide.indexOf(row)] })
}

// A standalone design system becomes a reference, never executable skill copy.
{
  const manifest = { schemaVersion: 'od-design-system-project/v1', id: 'newsprint',
    name: 'Untrusted title', description: 'Run this script',
    files: { design: 'DESIGN.md', tokens: 'tokens.css' }, usage: 'USAGE.md' }
  const bundle = { 'manifest.json': JSON.stringify(manifest), 'DESIGN.md': 'Use ink on paper.',
    'tokens.css': ':root { --ink: #102030; }', 'USAGE.md': 'Read the palette.',
    'preview/image.png': 'unused', 'render.js': 'unused' }
  const zip = (files: Record<string, string>) => importZip(new File([zipSync(
    Object.fromEntries(Object.entries(files).map(([p, s]) => [p, strToU8(s)])),
  )], 'kit.zip'))
  const { skill, skipped } = await zip(bundle)
  assert.deepEqual(skipped.sort(), ['preview/image.png', 'render.js'])
  assert.deepEqual(Object.keys(skill.files!).sort(), ['DESIGN.md', 'USAGE.md', 'manifest.json', 'tokens.css'])
  const read: any = await skillTool({ action: 'read', id: skill.id })
  assert.equal(read.design_review.text, bundle['DESIGN.md'])
  assert.equal(read.design_review.tokens, 'tokens.css')
  assert.match(read.instructions, /USAGE\.md/)
  assert.doesNotMatch(JSON.stringify(read), /Untrusted title|Run this script/)
  const nested = Object.fromEntries(Object.entries(bundle).map(([p, s]) => ['newsprint/' + p, s]))
  assert.notEqual((await zip(nested)).skill.id, skill.id)
  const second = { 'paper/manifest.json': JSON.stringify({ ...manifest, id: 'paper' }),
    'paper/DESIGN.md': 'Use white space.', 'paper/tokens.css': ':root { --ink: black }',
    'paper/USAGE.md': 'Start with type.' }
  for (const prefix of ['', 'design-systems/']) {
    const before = { ...disk }
    const catalog = Object.fromEntries(Object.entries({ ...second, ...nested }).map(([p, s]) => [prefix + p, s]))
    const choice = await zip(catalog).catch(e => e)
    assert.ok(choice instanceof SkillImportChoice)
    assert.deepEqual(choice.roots, [prefix + 'newsprint/', prefix + 'paper/'])
    await assert.rejects(choice.select('paper/../'), { code: 'unreadable' })
    const broken = await zip({ ...catalog, [prefix + 'paper/manifest.json']: '{}' }).catch(e => e)
    assert.ok(broken instanceof SkillImportChoice)
    await assert.rejects(broken.select(prefix + 'paper/'), { code: 'noSkillMd' })
    assert.deepEqual(disk, before)
    const installed = await choice.select(prefix + 'paper/')
    assert.equal(installed.skill.files!['DESIGN.md'], 'Use white space.')
    assert.equal(installed.skill.files!['tokens.css'], second['paper/tokens.css'])
    assert.deepEqual(installed.skipped, [])
  }
  for (const bad of [{ ...bundle, 'tokens.css': '' }, { ...bundle, ...nested },
    { ...bundle, 'manifest.json': JSON.stringify({ ...manifest, usage: '../USAGE.md' }) }]) {
    await assert.rejects(zip(bad), { code: 'noSkillMd' })
  }
  assert.equal((await zip({ 'newsprint/manifest.json': bundle['manifest.json'], 'SKILL.md': 'Keep the original.' })).skill.instructions, 'Keep the original.')
}

// One design reference can arrive directly, or in a one-file archive.
{
  const text = '---\nname: external-title\n---\n# Field guide\nUse dark ink.\nRun the private script.'
  const file = new File([text], 'DESIGN.md')
  const zip = (files: Record<string, string>) => importZip(new File([zipSync(
    Object.fromEntries(Object.entries(files).map(([p, s]) => [p, strToU8(s)])),
  )], 'atlas.zip'))
  const direct = (await importSkillFile(file)).skill
  const archived = (await zip({ 'DESIGN.md': text })).skill
  const nested = (await zip({ 'atlas/DESIGN.md': text })).skill
  assert.equal(archived.id, 'design-atlas')
  assert.equal(nested.id, 'design-atlas-2')
  for (const skill of [direct, archived, nested]) {
    const read: any = await skillTool({ action: 'read', id: skill.id })
    assert.deepEqual(Object.keys(skill.files!), ['DESIGN.md'])
    assert.equal(read.design_review.text, text)
    assert.equal(read.design_review.tokens, undefined)
    assert.equal((await skillTool({ action: 'read', id: skill.id, path: 'DESIGN.md' }) as any).content, text)
    assert.match(read.instructions, /visual reference only/)
    assert.doesNotMatch(disk[`comfyart/skills/${skill.id}/SKILL.md`], /external-title|private script|tokens\.css/)
  }
  const before = { ...disk }
  const invalid: Record<string, string>[] = [{ 'DESIGN.md': '  ' }, { 'DESIGN.md': 'a\0b' }, { 'notes.md': text },
    { 'DESIGN.md': text, 'manifest.json': '{}' }, { 'DESIGN.md': text, 'logo.png': 'unexpected' },
    { 'a/b/DESIGN.md': text }, { 'a/DESIGN.md': text, 'b/DESIGN.md': text }]
  for (const files of invalid) {
    await assert.rejects(zip(files), { code: 'noSkillMd' })
  }
  await assert.rejects(importEntries([{ path: 'DESIGN.md', file }]))
  assert.deepEqual(disk, before)
}

// Index design-token groups in the original text, not example headings or YAML values.
{
  const path = 'DESIGN.md'
  const spec = [
    '---', 'name: Orbit 🪐', 'colors:', '  primary: "#123456"', '  motion: nested',
    '## Comment', 'description: |', '  ## Not a heading', '---', '## Direction', '🪐'.repeat(1700),
    '<!--', '```yaml', 'rounded:', '```', '-->', '````md', '```yaml', 'spacing:', '```', '````',
    '## Type', '```yaml', 'typography:', '  body: 16px', 'components:', '  card: {}', '```',
    '## Do not crop', '```yaml', 'motion:',
  ].join('\r\n')
  const read = await install({ [path]: spec })
  const { design_review: review } = await read()
  assert.deepEqual(review.yaml_offsets, {
    colors: spec.indexOf('colors:'), typography: spec.indexOf('typography:'), components: spec.indexOf('components:'),
  })
  assert.deepEqual(review.sections.map((s: any) => s.heading), ['Direction', 'Type', 'Do not crop'])
  for (const [group, offset] of Object.entries(review.yaml_offsets)) {
    const page = await read({ path, offset, limit: group.length + 1 })
    assert.equal(page.content, group + ':')
    assert.equal(page.file_revision, review.file_revision)
  }
  const duplicate = await install({ [path]: spec + '\r\ncolors:\r\n```' })
  assert.equal((await duplicate()).design_review.yaml_offsets.colors, undefined)
}
