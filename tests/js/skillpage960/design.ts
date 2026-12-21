import assert from 'node:assert/strict'
import { strToU8, zipSync } from 'fflate'
import { importZip, skillTool } from '../../../src/skills'
import { setLang } from '../i18n_stub'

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

const path = 'DESIGN.md'
const short = 'Use one spot ink. No gradient.'
const read = await install({ [path]: short, 'examples/DESIGN.md': 'irrelevant' })
const first = await read()
assert.equal(first.design_review?.text, short)
assert.equal(first.content + (await read({ offset: first.next_offset })).content, 'Create a print. ' + '𠮷'.repeat(1900))
assert.equal((await read({ path })).content, short)

const end = '## 9. Anti-patterns\r\nNever tint photographs.'
const long = '## Tone\n' + '🎨'.repeat(3200) + '\r\n' + end
const other = await install({ [path]: long, ...Object.fromEntries(Array.from({ length: 230 }, (_, i) => [`references/${i}.md`, 'x'])) })
const page = await other()
assert(page.resources_note)
assert.equal(page.design_review.text, undefined)
const last = page.design_review.sections.at(-1)
assert.equal(last.offset, long.indexOf(end))
assert.equal((await other({ path, offset: last.offset })).content, end)
assert.equal((await read()).design_review.text, short)
assert.equal((await (await install({ 'example/DESIGN.md': short }))()).design_review, undefined)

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
  'accents/blue ink.png': 'root accent',
  'styles/night/remote.png': 'remote decoy',
  'styles/outside.png': 'parent decoy',
  'missing.png': 'root fallback decoy',
})
const guideResult = await readGuide({ path: guidePath })
assert.equal(guideResult.content, guide)
assert.deepEqual(guideResult.image_paths, ['styles/night/mark.png', 'styles/night/accents/blue ink.png'])
