import assert from 'node:assert/strict'
import { strToU8, zipSync } from 'fflate'
import type { Editor } from 'tldraw'

import { LAYOUT_HANDLERS } from '../../src/botLayout'
import { importZip, skillTool } from '../../src/skills'
import { observeRead, requests, skillFiles, storedImages } from './skill_media_1266_store'

const firstPng = 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGMMtl3MwMDAxMDAwMDAAAAOPgE3qD3vhwAAAABJRU5ErkJggg=='
const secondPng = 'iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGN8sjaZgYGBiYGBgYGBAQAYGwH47ToGdAAAAABJRU5ErkJggg=='
const path = 'references/product.png'

async function kit(png: string) {
  const zip = zipSync({
    'identity-kit/SKILL.md': strToU8('---\nname: Identity kit\n---\n\nUse the packaged product image.'),
    'identity-kit/references/instructions.md': strToU8('Use warm white type.'),
    [`identity-kit/${path}`]: Buffer.from(png, 'base64'),
  })
  const { skill } = await importZip(new File([new Uint8Array(zip)], 'identity-kit.zip'))
  return skill.id
}

async function main() {
  const first = await kit(firstPng)
  const second = await kit(secondPng)
  assert.notEqual(first, second)

  const page = await skillTool({ action: 'resources', id: second, limit: 1 }) as any
  assert.deepEqual(page.resources, [{ path: 'references/instructions.md', kind: 'text' }])
  assert.equal(page.next_offset, 1)
  const next = await skillTool({ action: 'resources', id: second, limit: 1, offset: page.next_offset }) as any
  assert.deepEqual(next.resources, [{ path, kind: 'image' }])
  assert.equal(next.next_offset, null)
  const result = await skillTool({ action: 'read', id: second, path }) as any
  assert.deepEqual(result.skill_image, { id: second, path })
  assert.equal((await skillTool({ action: 'read', id: second, path: 'references/instructions.md' }) as any).content, 'Use warm white type.')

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
  const { id } = await place(args)
  assert.equal(shapes.size, 2)
  assert.equal(assets.size, 1)
  const shape = shapes.get(id)
  const asset = assets.get(shape.props.assetId)
  assert.equal(shape.parentId, frame.id)
  assert.deepEqual([shape.x, shape.y, shape.props.w, shape.props.h], [4, 6, 50, 100])
  assert.deepEqual(shape.props.crop, { topLeft: { x: 0, y: 0 }, bottomRight: { x: .5, y: 1 } })
  const filename = new URL(asset.props.src, location.origin).searchParams.get('filename')!
  assert.equal(Buffer.from(await storedImages.get(filename)!.arrayBuffer()).toString('base64'), secondPng)
  assert.equal(storedImages.size, 2, 'placement reuses imported bytes without a new upload')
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
process.exit(0)
