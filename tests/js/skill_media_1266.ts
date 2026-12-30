import { resolveObjectURL } from 'node:buffer'
import assert from 'node:assert/strict'
import { writeFile } from 'node:fs/promises'
import { strToU8, zipSync } from 'fflate'
import type { Editor } from 'tldraw'

import { CanvasInputError, LAYOUT_HANDLERS } from '../../src/botLayout'
import { BUILTIN_SKILLS, importZip, listedSkills, skillTool } from '../../src/skills'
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
  // A display name can also be an earlier package's folder id.
  const selected = { id: second, name: first }
  const page = await tool('resources', { action: 'resources', ...selected, limit: 1 })
  assert.equal(page.id, second)
  assert.deepEqual(page.resources, [{ path: textPath, kind: 'text' }])
  assert.equal(page.next_offset, 1)
  const next = await skillTool({ action: 'resources', id: second, limit: 1, offset: page.next_offset }) as any
  assert.deepEqual(next.resources, [{ path, kind: 'image' }])
  assert.equal(next.next_offset, null)
  const alias = await tool('alias', { action: 'read', name: 'identity KIT' })
  assert.equal(alias.id, first)
  const result = await tool('image', { action: 'read', ...selected, path })
  assert.deepEqual([result.source_width, result.source_height], [2, 2])
  assert.deepEqual(result.skill_image, { id: second, path })
  assert.equal((await tool('text', { action: 'read', ...selected, path: textPath })).content, 'Use warm white type.')

  const frame = { id: 'shape:fr', type: 'frame', props: { w: 200, h: 200 } }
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
    createShape: (shape: any) => shapes.set(shape.id, shape),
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
    alias: [...definitions, `${folder(first)}/images.json`],
    image: [definition, imageIndex],
    text: [definition, imageIndex, `${folder(second)}/files/${textPath}`],
    place: [imageIndex],
  })
  // The directory still lists the attachment when a concurrent removal yields 204.
  const key = `${folder(second)}/files/${textPath}`
  const original = skillFiles.get(key)!
  const readText = async () => LAYOUT_HANDLERS.skill({} as Editor,
    { action: 'read', id: second, path: textPath }, () => {}, '') as Promise<{ content: string }>
  const pageAt = (offset: number) => skillTool({
    action: 'read', id: second, path: textPath, offset, limit: 4,
  }) as Promise<{ text_revision: string }>
  const firstPage = await pageAt(0)
  assert.match(firstPage.text_revision, /^[0-9a-f]{64}$/)
  assert.equal((await pageAt(4)).text_revision, firstPage.text_revision)
  skillFiles.set(key, original.replace('warm', 'cool'))
  assert.notEqual((await pageAt(4)).text_revision, firstPage.text_revision)
  skillFiles.set(key, '')
  assert.equal((await readText()).content, '')
  const get = skillFiles.get
  skillFiles.get = (p) => p === key ? undefined : get.call(skillFiles, p)
  try {
    await assert.rejects(readText(), (error: Error) =>
      error instanceof CanvasInputError && error.message.includes('action="resources"') && !error.message.includes(textPath))
  } finally {
    skillFiles.get = get
    skillFiles.set(key, original)
  }
  assert.equal((await readText()).content, original)
  const unrelatedIndex = `${folder(first)}/images.json`
  skillFiles.set(unrelatedIndex, 'invalid JSON')
  assert.deepEqual(await skillTool({ action: 'resources', id: second, limit: 1 }), page)
  const canvasCopy = await place({ ...args, skill_image: undefined, id })
  assert.equal(shapes.get(canvasCopy.id).props.assetId, shape.props.assetId)
  assert.equal(assets.size, 1)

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

  const writes = shapes.size
  const assetCount = assets.size
  const reads = requests.length
  await assert.rejects(place({ ...args, id }), /either a canvas id or a skill_image/)
  await assert.rejects(place({ ...args, skill_image: { id: second, path: 'references/missing.png' } }), /installed local image/)
  const imageList = [...skillFiles.keys()].find((key) => key.endsWith(`/${second}/images.json`))!
  const originalFiles = skillFiles.get(imageList)!
  skillFiles.set(imageList, JSON.stringify({ [path]: 'https://example.invalid/private.png' }))
  await assert.rejects(skillTool({ action: 'read', id: second, path }), /installed local image/)
  const preview = async (input: object) => LAYOUT_HANDLERS.view_canvas(editor, input, () => {}, '')
  await assert.rejects(preview({ skill_image: result.skill_image, ids: [id] }), /without ids/)
  await assert.rejects(preview({ skill_image: result.skill_image }), /installed local image/)
  await assert.rejects(place(args), /installed local image/)
  assert.equal(requests.length, reads, 'an untrusted stored URL was never resolved')
  skillFiles.set(imageList, originalFiles)
  // Swap the bytes after a successful read, keeping the original path, filename and dimensions.
  const current = storedImages.get(filename)!
  const swapped = [...storedImages.values()][0]
  storedImages.set(filename, swapped)
  try {
    await assert.rejects(skillTool({ action: 'read', id: second, path }), /changed/)
    const changed = (e: Error) => e instanceof CanvasInputError && e.message.includes('changed') && !e.message.includes(filename)
    await assert.rejects(preview({ skill_image: result.skill_image }), changed)
    await assert.rejects(place(args), changed)
    assert.equal(shapes.size, writes)
    assert.equal(assets.size, assetCount)
  } finally {
    storedImages.set(filename, current)
  }
  // A legacy URL-only index still resolves. A broken revision must not silently downgrade.
  skillFiles.set(imageList, JSON.stringify({ [path]: asset.props.src }))
  assert.deepEqual((await skillTool({ action: 'read', id: second, path }) as any).skill_image, result.skill_image)
  skillFiles.set(imageList, JSON.stringify({ [path]: asset.props.src + '#ca-image-v1=bad' }))
  await assert.rejects(place(args), /changed/)
  skillFiles.set(imageList, originalFiles)
  const crop = { x: 1, y: 0, width: 1, height: 2 }
  const region = { skill_image: result.skill_image, crop }
  const before = Object.getOwnPropertyDescriptor(globalThis, 'Image')
  const dom = Object.getOwnPropertyDescriptor(globalThis, 'document')
  try {
    let decoded = ''
    Object.defineProperty(globalThis, 'Image', { configurable: true, value: class {
      src = ''
      naturalWidth = 2
      naturalHeight = 2
      async decode() { decoded = this.src }
    } })
    const draws: unknown[][] = []
    const ctx = {
      imageSmoothingEnabled: true,
      drawImage(_image: unknown, ...coords: number[]) { draws.push([this.imageSmoothingEnabled, ...coords]) },
    }
    Object.defineProperty(globalThis, 'document', { configurable: true, value: {
      createElement: () => ({ getContext: () => ctx, toBlob: (cb: (blob: Blob) => void) => cb(new Blob(['ok'])) }),
    } })
    assert.deepEqual(await preview(region), {
      skill_image: result.skill_image, crop, width: 1, height: 2, source_width: 2, source_height: 2, png: 'b2s=',
    })
    assert.deepEqual(draws, [[false, 1, 0, 1, 2, 0, 0, 1, 2]])
    await assert.rejects(preview({ ...region, crop: { ...crop, x: 2 } }), /inside the artboard or image/)
    assert.ok(decoded.startsWith('blob:'))
    assert.equal(resolveObjectURL(decoded), undefined, 'preview object URLs must be released')
    skillFiles.set(imageList, JSON.stringify({ [path]: '/api/view?type=input&subfolder=comfyart&filename=clip.gif' }))
    await assert.rejects(preview(region), /installed PNG or JPEG/)
  } finally {
    skillFiles.set(imageList, originalFiles)
    if (dom) Object.defineProperty(globalThis, 'document', dom)
    else Reflect.deleteProperty(globalThis, 'document')
    if (before) Object.defineProperty(globalThis, 'Image', before)
    else Reflect.deleteProperty(globalThis, 'Image')
  }
  await assert.rejects(place({ ...args, width: 100 }), /aspect ratio/)
  observeRead(() => { shapes.delete(frame.id) })
  await assert.rejects(place(args), /destination must be a frame/)
  assert.equal(shapes.size, writes - 1)
  assert.equal(assets.size, assetCount)
  return ids
}

async function checkLocalPaths() {
  const guide = 'sets/blue/guide.md'
  const text = '🌙 `a.md` [photo](./art.png#v) `../notes.md` `a.md` `missing.md` '
    + '`../../../a.md` [offsite](https://example.com/a.md) `/a.md`'
  const dense = ('`a.md` ' + '🙂'.repeat(70) + '\n').repeat(32)
  const zip = zipSync({
    'SKILL.md': strToU8('# Local guides'),
    'sets/blue/dense.md': strToU8(dense),
    [guide]: strToU8(text),
    'a.md': strToU8('root'),
    'sets/red/a.md': strToU8('red'),
    'sets/blue/a.md': strToU8('blue'),
    'sets/notes.md': strToU8('notes'),
    'missing.md': strToU8('wrong directory'),
    'sets/blue/art.png': Buffer.from(firstPng, 'base64'),
  })
  const { skill } = await importZip(new File([new Uint8Array(zip)], 'guides.zip'))
  const read = (path: string, offset?: number) =>
    skillTool({ action: 'read', id: skill.id, path, offset, limit: offset == null ? undefined : 5 }) as Promise<any>
  const whole = await read(guide)
  const expected = { 'a.md': 'sets/blue/a.md', './art.png#v': 'sets/blue/art.png', '../notes.md': 'sets/notes.md' }
  assert.deepEqual(whole.relative_resource_paths, expected)
  assert.equal((await read(expected['a.md'])).content, 'blue')
  assert.equal((await read('a.md')).content, 'root')
  assert.deepEqual((await read(expected['./art.png#v'])).skill_image, { id: skill.id, path: 'sets/blue/art.png' })
  let joined = ''
  const paths = {}
  while (joined.length < text.length) {
    const page = await read(guide, joined.length)
    assert.equal(page.text_revision, whole.text_revision)
    assert.ok(page.content.length && JSON.stringify(page, null, 1).length <= 3650)
    joined += page.content
    Object.assign(paths, page.relative_resource_paths)
  }
  assert.equal(joined, text)
  assert.deepEqual(paths, expected)

  const page = await read('sets/blue/dense.md')
  assert.ok(page.has_more && page.next_offset === page.content.length)
  assert.ok(JSON.stringify(page, null, 1).length <= 3650)
  const rest = await skillTool({ action: 'read', id: skill.id, path: page.path, offset: page.next_offset }) as any
  assert.equal(page.content + rest.content, dense)
  assert.deepEqual(rest.relative_resource_paths, { 'a.md': 'sets/blue/a.md' })
}

async function checkGuideUrls() {
  const guide = 'manual/pages.md'
  const ref = '../plates/Nine%20Pages.png#detail'
  const text = '[page](' + ref + ') [note](%E8%89%B2%E5%BD%A9.md) `a%20b.md` [literal](a%2520b.md)'
    + ' [bad](%2e%2e/other.md) [slash](a%2Fb.md) [broken](bad%.md) [backslash](a%5Cb.md)'
  const zip = zipSync({
    'SKILL.md': strToU8('# Encoded guide'),
    [guide]: strToU8(text),
    'plates/Nine Pages.png': Buffer.from(firstPng, 'base64'),
    'manual/色彩.md': strToU8('blue'),
    'manual/a%20b.md': strToU8('literal'),
    'manual/a b.md': strToU8('space'),
    'other.md': strToU8('not referenced'),
    'manual/a/b.md': strToU8('not referenced'),
    'manual/bad%.md': strToU8('not referenced'),
  })
  const { skill } = await importZip(new File([new Uint8Array(zip)], 'encoded.zip'))
  const read = (path: string) => skillTool({ action: 'read', id: skill.id, path }) as Promise<any>
  const page = await read(guide)
  assert.equal(page.content, text)
  assert.deepEqual(page.relative_resource_paths, {
    [ref]: 'plates/Nine Pages.png', '%E8%89%B2%E5%BD%A9.md': 'manual/色彩.md',
    'a%20b.md': 'manual/a%20b.md', 'a%2520b.md': 'manual/a%20b.md',
  })
  assert.deepEqual((await read(page.relative_resource_paths[ref])).skill_image,
    { id: skill.id, path: 'plates/Nine Pages.png' })
}

async function checkRootReferences() {
  const root = '先看🌿[版式](./DESIGN.md) 与 ![样图](images/Tea%20(02).png#hero)。'
  const guide = '[样式](<notes/Tea (02).md>) `notes/原稿.md` [误](../DESIGN.md) [误](https://example.org/guide.md)'
  const png = 'images/Tea (02).png'
  const note = 'notes/Tea (02).md'
  const zip = zipSync({
    'SKILL.md': strToU8(root), 'DESIGN.md': strToU8(guide),
    [png]: Buffer.from(firstPng, 'base64'), 'second/Tea (02).png': Buffer.from(secondPng, 'base64'),
    [note]: strToU8('Use ivory.'),
    'notes/原稿.md': strToU8('unmodified'), 'other.md': strToU8('hidden'),
  })
  const { skill } = await importZip(new File([new Uint8Array(zip)], 'garden.zip'))
  const read = (path?: string, offset?: number) =>
    skillTool({ action: 'read', id: skill.id, path, offset, limit: offset == null ? undefined : 4 }) as Promise<any>
  const brief = await read()
  assert.equal(brief.instructions, root)
  assert.equal(brief.images.length, 2)
  assert.equal(new Set(brief.images).size, 2)
  assert.equal(brief.content, undefined)
  assert.deepEqual(brief.relative_resource_paths, { './DESIGN.md': 'DESIGN.md', 'images/Tea%20(02).png#hero': png })
  const design = await read('DESIGN.md')
  assert.deepEqual(design.relative_resource_paths, { [note]: note, 'notes/原稿.md': 'notes/原稿.md' })
  assert.equal((await read(note)).content, 'Use ivory.')
  for (const [image, bytes] of [[png, firstPng], ['second/Tea (02).png', secondPng]]) {
    assert.equal((await read(image)).skill_image.path, image)
    const name = new URLSearchParams(requests.at(-1)!.split('?')[1]).get('filename')!
    assert.equal(Buffer.from(await storedImages.get(name)!.arrayBuffer()).toString('base64'), bytes)
  }
  for (const [path, full] of [[undefined, brief], ['DESIGN.md', design]] as const) {
    let text = ''
    const keys: string[] = []
    for (;;) {
      const page = await read(path, text.length)
      assert.equal(page.offset, text.length)
      assert.equal(page.text_revision, full.text_revision)
      assert.ok(JSON.stringify(page, null, 1).length <= 3650)
      text += page.content
      for (const ref of Object.keys(page.relative_resource_paths ?? {})) {
        assert.ok(text.includes('(' + ref + ')') || text.includes('(<'+ref+'>)') || text.includes('`'+ref+'`'))
        keys.push(ref)
      }
      if (!page.has_more) { assert.equal(page.next_offset, null); break }
      assert.ok(page.content && page.next_offset === text.length)
    }
    assert.equal(text, full.instructions ?? full.content)
    assert.deepEqual(keys, Object.keys(full.relative_resource_paths))
  }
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
}
// Check concurrent saves.
{
  const { skill } = await importZip(new File([new Uint8Array(zipSync({ 'SKILL.md': strToU8('Print in two inks') }))], 'spec.zip'))
  const id = skill.id
  const read = () => skillTool({ action: 'read', id }) as Promise<{ definition_revision: string }>
  const { definition_revision } = await read()
  assert.match(definition_revision, /^[a-f0-9]{64}$/)
  await skillTool({ action: 'save', id, description: 'New notes' })
  const before = [...skillFiles]
  const save = (revision: string) => LAYOUT_HANDLERS.skill({} as Editor,
    { action: 'save', id, instructions: 'Edited', expected_revision: revision }, () => {}, '')
  await assert.rejects(save(definition_revision), (e: Error) => e instanceof CanvasInputError && e.message.includes('offset=0'))
  assert.deepEqual([...skillFiles], before)
  await save((await read()).definition_revision)
}
// End concurrent saves.
await checkLocalPaths()
await checkGuideUrls()
await checkRootReferences()
process.exit(0)
