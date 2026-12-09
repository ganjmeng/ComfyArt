import assert from 'node:assert/strict'
import { writeFile } from 'node:fs/promises'
import { strToU8, zipSync } from 'fflate'
import type { Editor } from 'tldraw'

import { LAYOUT_HANDLERS } from '../../src/botLayout'
import { importZip, skillTool } from '../../src/skills'
import { observeRead, requests, skillFiles, storedImages, textReads } from './skill_media_1266_store'

const firstPng = 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGMMtl3MwMDAxMDAwMDAAAAOPgE3qD3vhwAAAABJRU5ErkJggg=='
const secondPng = 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGN8sjaZgYGBiYGBgYGBAQAYGwH47ToGdAAAAABJRU5ErkJggg=='
const path = 'references/product.png'
const textPath = 'references/instructions.md'
const folder = (id: string) => `comfyart/skills/${id}`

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
  assert.deepEqual(listed.skills.filter((s: any) => s.custom).map((s: any) => [s.id, s.name]),
    ids.map((id) => [id, 'Identity kit']))
  const page = await tool('resources', { action: 'resources', id: second, limit: 1 })
  assert.deepEqual(page.resources, [{ path: textPath, kind: 'text' }])
  assert.equal(page.next_offset, 1)
  const next = await skillTool({ action: 'resources', id: second, limit: 1, offset: page.next_offset }) as any
  assert.deepEqual(next.resources, [{ path, kind: 'image' }])
  assert.equal(next.next_offset, null)
  const alias = await tool('alias', { action: 'read', name: 'identity KIT' })
  assert.equal(alias.id, first)
  const result = await tool('image', { action: 'read', id: second, path })
  assert.deepEqual(result.skill_image, { id: second, path })
  assert.equal((await tool('text', { action: 'read', id: second, path: textPath })).content, 'Use warm white type.')

  const frame = { id: 'shape:fr', type: 'frame', props: { w: 200, h: 200 } }
  const shapes = new Map<string, any>([[frame.id, frame]])
  const assets = new Map<string, any>()
  const editor = {
    getShape: (id: string) => shapes.get(id),
    getAsset: (id: string) => assets.get(id),
    createAssets: (entries: any[]) => entries.forEach((entry) => assets.set(entry.id, entry)),
    createShape: (shape: any) => shapes.set(shape.id, shape),
    updateShape: (update: any) => Object.assign(shapes.get(update.id).props, update.props),
    run: (operation: () => void) => operation(),
  } as unknown as Editor
  const args = { skill_image: result.skill_image, frame: frame.id, x: 4, y: 6, width: 50, height: 100,
    crop: { left: 0, top: 0, right: .5, bottom: 1 } }
  const place = async (input: object) => LAYOUT_HANDLERS.place_image(editor, input, () => {}, '') as { id: string }
  const { id } = await measure('place', () => place(args))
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
  assert.equal(requests.length, 1, 'placement resolves only the selected image')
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
  const unrelatedIndex = `${folder(first)}/images.json`
  skillFiles.set(unrelatedIndex, 'invalid JSON')
  assert.deepEqual(await skillTool({ action: 'resources', id: second, limit: 1 }), page)
  const canvasCopy = await place({ ...args, skill_image: undefined, id })
  assert.equal(shapes.get(canvasCopy.id).props.assetId, shape.props.assetId)
  assert.equal(assets.size, 1)

  const writes = shapes.size
  const reads = requests.length
  await assert.rejects(place({ ...args, id }), /either a canvas id or a skill_image/)
  await assert.rejects(place({ ...args, skill_image: { id: second, path: 'references/missing.png' } }), /installed local image/)
  const imageList = [...skillFiles.keys()].find((key) => key.endsWith(`/${second}/images.json`))!
  const originalFiles = skillFiles.get(imageList)!
  skillFiles.set(imageList, JSON.stringify({ [path]: 'https://example.invalid/private.png' }))
  await assert.rejects(place(args), /installed local image/)
  assert.equal(requests.length, reads, 'an untrusted stored URL was never resolved')
  skillFiles.set(imageList, originalFiles)
  await assert.rejects(place({ ...args, width: 100 }), /aspect ratio/)
  observeRead(() => { shapes.delete(frame.id) })
  await assert.rejects(place(args), /destination must be a frame/)
  assert.equal(shapes.size, writes - 1)
  assert.equal(assets.size, 1)
}

await main()
console.log('Bundled image discovery, placement, and refusal paths passed.')

if (process.env.SKILL_PAGE_REPORT) {
  const escaped = JSON.stringify({ path: '\\"'.repeat(560), label: '亮部 🖌️' })
  const unicode = 'a'.repeat(2999) + '🖌️打开原件。'
  const instructions = '按确认的参考图配色。保留原件和可编辑文字。'.repeat(200)
  const files = Object.fromEntries(Array.from({ length: 160 }, (_, i) => [
    `wire-proof/notes/asset-review-${i}.md`,
    strToU8('Use the confirmed reference.'),
  ]))
  const zipped = zipSync({
    ...files,
    'wire-proof/SKILL.md': strToU8(`---\nname: Wire proof\ndescription: Page the external recipe.\n---\n\n${instructions}`),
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
    escaped: { original: escaped, pages: await readAll('recipe.json') },
    unicode: { original: unicode, pages: await readAll('reference.md') },
    instructions: { original: instructions, pages: await readAll() },
    one: await skillTool({ ...query, path: 'reference.md', offset: 2999, limit: 1 }),
  }))
}
process.exit(0)
