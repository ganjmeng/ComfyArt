// #960: real src/skills.ts skillTool against an in-memory store (no browser, no backend).
// Prints one JSON report: paging a long built-in skill, a long bundled file, a short read, and
// the 4000-char tool-result cap. No WaveSpeed, no LLM.
import { setLang } from '../i18n_stub'
import { strToU8, zipSync } from 'fflate'
import * as S from '../../../src/skills'

const YT = 'youtube-channel-banner'
const FULL = S.BUILTIN_SKILLS.find((s) => s.id === YT)!.instructions
const LONG_FILE = Array.from({ length: 220 }, (_, i) => `line ${i} reference detail card ${i} ✓`).join('\n')

async function safe<T>(fn: () => Promise<T>): Promise<T | { error: string }> {
  try { return await fn() } catch (e) { return { error: String((e as Error)?.message ?? e) } }
}

async function main() {
  setLang('zh')
  const out: Record<string, unknown> = { total: FULL.length }
  const page1 = await S.skillTool({ action: 'read', id: YT }) as any
  out.page1 = page1
  out.page1Len = JSON.stringify(page1).length
  out.page1IsWhole = page1.content === FULL
  out.page1HasCard1 = ['yt_delivery', 'yt_banner_text', 'yt_brand_assets', '3) Direction board'].every((k) => String(page1.content).includes(k))

  const pages: any[] = [page1]
  while (pages[pages.length - 1].has_more) {
    const next: number = pages[pages.length - 1].next_offset
    pages.push(await S.skillTool({ action: 'read', id: YT, offset: next }))
  }
  out.pageCount = pages.length
  out.offsets = pages.map((p) => p.offset)
  out.contentsMatch = pages.every((p) => p.content === FULL.slice(p.offset, p.offset + p.content.length))
  out.joinedIsWhole = pages.map((p) => p.content).join('') === FULL
  out.lastHasMore = pages[pages.length - 1].has_more
  out.lastNext = pages[pages.length - 1].next_offset
  out.notes = pages.every((p) => typeof p.note === 'string' && p.note.includes('next_offset'))
  out.metas = pages.map((p) => p.total_chars)
  out.hasMoreFlags = pages.map((p) => p.has_more)

  // limit + offset are honored and clamped to one cap-safe page.
  const small = await S.skillTool({ action: 'read', id: YT, offset: 10, limit: 100 }) as any
  out.small = { content: small.content, offset: small.offset, next: small.next_offset, match: small.content === FULL.slice(10, 110) }
  const clamped = await S.skillTool({ action: 'read', id: YT, offset: 0, limit: 99999 }) as any
  out.clampedLen = clamped.content.length
  out.clampedCap = S.SKILL_READ_MAX_PAGE

  // a long bundled file is paged the same way; a short read keeps the old shape.
  await S.saveSkill({ id: 'paged960', name: 'Paged 960', instructions: 'short body', files: { 'reference.md': LONG_FILE }, custom: true } as any)
  const file1 = await S.skillTool({ action: 'read', id: 'paged960', path: 'reference.md' }) as any
  const filePages: any[] = [file1]
  while (filePages[filePages.length - 1].has_more) {
    const at: number = filePages[filePages.length - 1].next_offset
    filePages.push(await S.skillTool({ action: 'read', id: 'paged960', path: 'reference.md', offset: at }))
  }
  out.file = {
    total: file1.total_chars,
    pages: filePages.length,
    hasMore: file1.has_more,
    joined: filePages.length > 1 && filePages.map((p) => p.content).join('') === LONG_FILE,
    isWhole: file1.content === LONG_FILE,
    len: JSON.stringify(file1).length,
    lastHasMore: filePages[filePages.length - 1].has_more,
  }
  const shortRead = await S.skillTool({ action: 'read', id: 'paged960' }) as any
  out.shortRead = {
    instructions: shortRead.instructions,
    hasMore: shortRead.has_more,
    hasContent: 'content' in shortRead,
    jsonLen: JSON.stringify(shortRead).length,
  }
  const past = await S.skillTool({ action: 'read', id: YT, offset: 999999 }) as any
  out.past = { content: past.content, hasMore: past.has_more, note: past.note }

  // a missing path still names the real files (no silent empty read)
  await S.saveSkill({ id: 'paged960b', name: 'Paged B', instructions: 'body', files: { 'notes.md': 'n' }, custom: true } as any)
  out.missingPath = await safe(() => S.skillTool({ action: 'read', id: 'paged960b', path: 'reference.md' }))

  // Two independently imported packages may have the same name and the same relative path.
  const name = 'Print proof'
  const relativePath = 'references/ink.txt'
  const imported = []
  for (const color of ['Cobalt', 'Vermilion']) {
    const zip = zipSync({
      'print-proof/SKILL.md': strToU8(`---\nname: ${name}\n---\n\nRead ${relativePath} first.`),
      [`print-proof/${relativePath}`]: strToU8(`${color} ink`),
    })
    const { skill } = await S.importZip(new File([zip], 'print-proof.zip'))
    const args = { action: 'read', id: skill.id, name, path: relativePath }
    imported.push({ args, result: await S.skillTool(args) })
  }
  out.imported = imported

  const caseDistinctPacks = []
  for (const [name, body] of [['Case Study', 'Uppercase package reference'], ['case study', 'Lowercase package reference']]) {
    const zip = zipSync({
      'case-960/SKILL.md': strToU8(`---\nname: ${name}\n---\nSkill instructions`),
      'case-960/reference.md': strToU8(body),
    })
    const { skill } = await S.importZip(new File([zip], 'case-960.zip'))
    const page = { action: 'read', path: 'reference.md', offset: 0, limit: 9 }
    const byName = await S.skillTool({ ...page, name })
    const byId = await S.skillTool({ ...page, id: skill.id })
    caseDistinctPacks.push({ byName, byId })
  }
  out.caseDistinctPacks = caseDistinctPacks

  // Root review documents are discoverable without links or a complete resource listing.
  const reviewDocs = {
    'DESIGN.md': '  # Marsh Observatory\r\n' + 'Keep the field notes readable 🌾.\r\n'.repeat(130)
      + '## Field proof\r\nKeep the tide legend visible.\r\n',
    'design-contract.md': '# Marsh Observatory checklist\r\n' + 'Check the type scale on the map 🗺️.\r\n'.repeat(130)
      + '## Final proof\r\nCheck the west pier label.\r\n',
  }
  const reviewId = 'marsh-observatory'
  const reviewFiles = Object.fromEntries(Array.from({ length: 40 }, (_, index) =>
    [`notes/observation-${index}-${'background-'.repeat(7)}.md`, 'Field notes']))
  await S.saveSkill({
    id: reviewId, name: 'Marsh Observatory', instructions: 'Prepare the observatory field map.',
    files: { ...reviewFiles, ...reviewDocs }, custom: true,
  })
  const readReview = (path?: string, offset?: number) =>
    S.skillTool({ action: 'read', id: reviewId, path, offset }) as Promise<any>
  const reviewRoot = await readReview()
  const directory = await S.skillTool({ action: 'resources', id: reviewId }) as any
  const wireLength = (page: unknown) => JSON.stringify(page, null, 1).length
  const documents = []
  for (const [path, body] of Object.entries(reviewDocs)) {
    const first = await readReview(path)
    const offset = first.design_review?.tail_offset
    const tail = Number.isInteger(offset) ? await readReview(path, offset) : null
    documents.push({
      path, hint: first.design_review, offset: tail?.offset, total: first.total_chars,
      expectedTotal: body.length, hasMore: first.has_more, tailHasMore: tail?.has_more,
      tailMatches: tail !== null && tail.content === body.slice(offset),
      sameRevision: typeof first.text_revision === 'string' && first.text_revision.length > 0
        && first.text_revision === tail?.text_revision,
      wire: [wireLength(first), wireLength(tail)],
    })
  }
  await S.saveSkill({
    id: 'marsh-observatory-examples', name: 'Marsh Observatory examples', instructions: 'Read the field notes.',
    files: { 'examples/DESIGN.md': reviewDocs['DESIGN.md'], 'examples/design-contract.md': 'Example proof.' },
    custom: true,
  })
  const nestedRoot = await S.skillTool({ action: 'read', id: 'marsh-observatory-examples' }) as any
  const nestedFile = await S.skillTool({
    action: 'read', id: 'marsh-observatory-examples', path: 'examples/DESIGN.md',
  }) as any
  out.designReview = {
    root: reviewRoot.design_review, rootWire: wireLength(reviewRoot), directoryPaged: directory.has_more,
    documents, nestedRootPromoted: 'design_review' in nestedRoot, nestedFilePromoted: 'design_review' in nestedFile,
  }

  // Text and resource hints share a wire budget. A page boundary can bisect a URL.
  const hintId = 'foldout'
  const image = 'plates/版式 01.png'
  const link = '[layout](./plates/版式%2001.png#proof)'
  const ref = './plates/版式%2001.png#proof'
  const spec = '📄 ' + link + '\r\n' + '留白 / copy / body\r\n'.repeat(320)
  const css = '/* --fake: blue; */\r\n:root{content:"🌳;--sample:red";\n'
    + '--paper: ivory;\n' + '--ink: navy;\r\n'.repeat(290) + '--space-gutter: 3rem;\n}'
  const plates = Array.from({ length: 10 }, (_, i) => 'card-' + i + '.md')
  const index = plates.map(p => '[card](' + p + ')').join(' ')
  const { skill: foldout } = await S.importZip(new File([zipSync({
    'index.md': strToU8(index), ...Object.fromEntries(plates.map(p => [p, strToU8('Card')])),
    'SKILL.md': strToU8(spec), 'DESIGN.md': strToU8(spec), [image]: strToU8('plate'),
    'tokens.css': strToU8(css), 'examples/tokens.css': strToU8(css),
  })], hintId + '.zip'))
  const fetchPage = (path?: string, offset?: number, limit?: number) =>
    S.skillTool({ action: 'read', id: foldout.id, path, offset, limit }) as Promise<any>
  const source = await fetchPage()
  const guide = await fetchPage('DESIGN.md')
  const sheet = await fetchPage('tokens.css')
  const locations = sheet.design_review?.token_offsets ?? {}
  const jump = await fetchPage('tokens.css', locations['--space-gutter'])
  const sliced = await fetchPage('DESIGN.md', 0, spec.indexOf(')'))
  const continued = await fetchPage('DESIGN.md', sliced.next_offset)
  const replay = []
  let original = ''
  for (let part = guide; ; part = await fetchPage('DESIGN.md', part.next_offset)) {
    original += part.content
    replay.push(part)
    if (!part.has_more) break
    if (!part.content || original.length !== part.next_offset) throw new Error('Broken design cursor')
  }
  const cards = await fetchPage('index.md')
  const rest = cards.has_more ? await fetchPage('index.md', cards.next_offset) : null
  out.designHints = {
    allCards: cards.content + rest?.content === index && Object.keys(cards.relative_resource_paths).length === 8
      && plates.every(p => (cards.relative_resource_paths[p] ?? rest?.relative_resource_paths?.[p]) === p),
    paths: [source, guide, sliced, continued].map(p => p.relative_resource_paths?.[ref] ?? null),
    complete: original === spec && replay.every(p => p.text_revision === guide.text_revision),
    bounded: [source, sliced, continued, sheet, jump, ...replay].every(p => wireLength(p) <= 3650),
    roles: Object.keys(locations),
    jump: jump.content.startsWith('--space-gutter: 3rem;') && jump.text_revision === sheet.text_revision,
    nested: !!(await fetchPage('examples/tokens.css')).design_review,
  }

  console.log(JSON.stringify(out))
}
main()
