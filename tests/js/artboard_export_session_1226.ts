import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { atom, type Editor, type TLFrameShape } from 'tldraw'

import * as production from '../../src/artboardRevision'
import { deliveryView } from '../../src/fitDelivery'

const initialRecords = [
  { id: 'shape:export', parentId: 'page:main', type: 'frame', props: { w: 1280, h: 720 }, meta: {} },
  { id: 'shape:picture', parentId: 'shape:export', type: 'image', props: { assetId: 'asset:picture' }, meta: {} },
  { id: 'shape:gradient', parentId: 'shape:export', type: 'ca-shape',
    props: { fillType: 'radial', stops: [{ offset: 0, color: '#000000' }, { offset: 1, color: '#FFFFFF' }] }, meta: {} },
  { id: 'shape:editable', parentId: 'shape:export', type: 'ca-text',
    props: { text: 'SONA Mini 2', h: 18, w: 96, autoSize: true }, meta: {} },
]
const records = process.argv[2] ? JSON.parse(readFileSync(process.argv[2], 'utf8')).frame_and_children :
  Object.fromEntries(initialRecords.map((shape) => [shape.id, shape]))
const shapes = atom('persisted canvas records', records)
const mode = atom('canvas theme', 'light')
const assets = atom('image identity', { props: { src: '/api/view?filename=locked.png' } })
const asset = Object.values(records).find((shape: any) => shape.type === 'image') as any
const frame = Object.values(records).find((shape: any) => shape.type === 'frame') as TLFrameShape
const vector = Object.values(records).find((shape: any) => shape.type === 'ca-shape' && shape.props.fillType !== 'solid') as any
const autoText = Object.values(records).find((shape: any) => shape.type === 'ca-text' && shape.props.autoSize) as any
assert.ok(frame && vector && autoText && asset)

const editor = {
  getShape: (id: string) => shapes.get()[id],
  getAsset: (id: string) => id === asset.props.assetId ? assets.get() : undefined,
  getColorMode: () => mode.get(),
  getBindingsFromShape: () => [],
  getShapeAndDescendantIds: (roots: string[]) => {
    const drawn = new Set(roots)
    for (const id of drawn) {
      for (const shape of Object.values(shapes.get()) as any[]) {
        if (shape.parentId === id) drawn.add(shape.id)
      }
    }
    return drawn
  },
  getShapeAncestors: (id: string) => {
    const parents = []
    for (let parent = shapes.get()[shapes.get()[id]?.parentId]; parent; parent = shapes.get()[parent.parentId]) {
      parents.push(parent)
    }
    return parents
  },
} as unknown as Editor

function setShape(id: string, props: object) {
  const current = shapes.get()
  shapes.set({ ...current, [id]: { ...current[id], props: { ...current[id].props, ...props } } })
}

const fingerprint = () => production.artboardContentRevision(editor, editor.getShape(frame.id) as TLFrameShape)
const original = fingerprint()
// The baseline compares the starting revision against later point-in-time reads only.
const watch = Reflect.get(production, 'watchArtboardExport')
const startExport = () => watch?.(editor, frame) ?? {
  revision: fingerprint(),
  hasChanged: () => fingerprint() !== original,
  dispose: () => {},
}

const pending = startExport()
await Promise.resolve() // Native SVG capture yields before reading the editor's state.
setShape(vector.id, { stops: [{ offset: 0, color: '#FFFFFF' }, { offset: 1, color: '#000000' }] })
const captured = fingerprint()
await Promise.resolve() // Rasterization and upload continue asynchronously after capture.
shapes.set(structuredClone(records))
assert.notEqual(captured, original)
assert.equal(fingerprint(), original)
assert.equal(pending.hasChanged(), true, 'edit then undo must invalidate a snapshot of the intervening artwork')
pending.dispose()

const stable = startExport()
const parent = frame.parentId
shapes.set({ ...shapes.get(), 'shape:review-other': { id: 'shape:review-other', type: 'image', parentId: parent } })
setShape(autoText.id, { h: autoText.props.h + 2, w: autoText.props.w + 3 })
shapes.set({ ...JSON.parse(JSON.stringify(shapes.get())), [frame.id]: {
  ...shapes.get()[frame.id], meta: { ...frame.meta, exported: { url: '/api/view?filename=old.png' } },
} })
assert.equal(fingerprint(), stable.revision, 'reloaded records and text measurement caches keep the same revision')
assert.equal(stable.hasChanged(), false, 'siblings and receipt metadata do not make the export stale')
stable.dispose()
setShape(vector.id, { angle: 17 })
assert.equal(stable.hasChanged(), false, 'finishing an export detaches its watcher')

shapes.set(structuredClone(records))
const afterUpload = startExport()
assets.set({ props: { src: '/api/view?filename=replacement.png' } })
assets.set({ props: { src: '/api/view?filename=locked.png' } })
assert.equal(fingerprint(), afterUpload.revision)
assert.equal(afterUpload.hasChanged(), true, 'a linked asset replacement must invalidate an in-progress export')
afterUpload.dispose()

// The bottom-right controls sit 108px above the viewport edge. Leave 12px of air.
const cover = { x: -200, y: 120, w: 840, h: 1000 }
const { target, zoom } = deliveryView(cover, 920, 840, 108)
const bottomEdge = (840 + cover.h * zoom) / 2 - (target.y - cover.y) * zoom
assert.ok(Math.abs(bottomEdge - 720) < 1e-6)
const panorama = { ...cover, w: 2300, h: 400 }
assert.deepEqual(deliveryView(panorama, 920, 840, 108).target, panorama)

process.stdout.write('Persisted artboard protects in-flight gradient and asset revisions\n', () => process.exit(0))
