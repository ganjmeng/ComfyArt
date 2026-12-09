import assert from 'node:assert/strict'
import type { Editor } from 'tldraw'

import { sendToAgent, type RefShape } from '../../src/agent'

const portrait = '/api/view?filename=portrait.png&type=input'
const tones = '/api/view?filename=tones.png&type=input'
const palette = '/api/view?filename=palette.png&type=input'
const contrast = '/api/view?filename=contrast.png&type=input'
const frame = { id: 'shape:ref-frame', type: 'frame', props: { name: 'Composition and palette' } }

function image(id: string, src: string | null) {
  return { id: `shape:${id}`, type: 'image', props: { assetId: src } } as unknown as RefShape
}

const draft = [{ src: portrait, name: 'Old name', referenceKey: 'prepared-portrait' }]
const prepared = [{ src: portrait, name: 'Portrait original', notes: 'Use the original composition.', key: 'prepared-portrait' }]
const sent: Array<{ context: string; refs: Array<{ id: string; src: string; notes?: string; name: string }> }> = []
Object.assign(globalThis, { collectLinkedReferenceSend: (request: typeof sent[number]) => sent.push(request) })

function editorWith(media: RefShape[]) {
  return {
    linkedReferenceFrame: frame,
    linkedReferenceMedia: media,
    linkedReferenceNotes: ['Keep the amber accents.'],
    getDocumentSettings: () => ({ meta: { references: prepared, projectId: 'project-a' } }),
    getAsset: (id: string) => id ? { type: 'image', props: { src: id, name: id.split('=')[1] } } : undefined,
    getCurrentPageShapeIds: () => [],
    getSelectedShapeIds: () => [],
  } as unknown as Editor
}

const listed = image('selected-tones', tones)
const duplicateFrame = [
  image('portrait-copy', portrait), image('selected-copy', tones),
  image('palette-first', palette), image('palette-copy', palette), image('contrast-first', contrast),
]
await sendToAgent(editorWith(duplicateFrame), 'Check the colors', [image('missing-source', null), listed], null,
  [], [], '', { loose: draft })
const [request] = sent
assert.deepEqual(request.refs.map(({ id, src }) => [id, src]), [
  ['loose:0', portrait], ['shape:selected-tones', tones], ['shape:palette-first', palette], ['shape:contrast-first', contrast],
])
assert.equal(request.refs[0].name, 'Portrait original')
assert.equal(request.refs[0].notes, 'Use the original composition.')
assert.match(request.context, /Attached items 3-4 come from it./)
assert.match(request.context, /Already attached reference items from it: 1, 2./)
assert.match(request.context, /Keep the amber accents./)

await sendToAgent(editorWith([image('matching-copy', tones)]), 'Check the chosen images',
  [listed, image('another-explicit-selection', tones)], null)
assert.deepEqual(sent[1].refs.map(({ id }) => id), ['shape:selected-tones', 'shape:another-explicit-selection'])

await sendToAgent(editorWith([]), 'Continue with the active references', [], null, [], [], '', {
  loose: [...draft, { referenceKey: 'deleted', src: palette, name: 'Removed reference' }],
})
assert.deepEqual(sent[2].refs.map(({ src }) => src), [portrait])
process.stdout.write('Linked frame reference order and exact original count verified\n', () => process.exit(0))
