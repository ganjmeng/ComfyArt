import assert from 'node:assert/strict'
import type { Editor } from 'tldraw'

import { attachProjectReference, availableDraftReferences, looseRefsAtom, sendToAgent, type RefShape } from '../../src/agent'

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

function editorWith(media: RefShape[], references = prepared) {
  return {
    linkedReferenceFrame: frame,
    linkedReferenceMedia: media,
    linkedReferenceNotes: ['Keep the amber accents.'],
    getDocumentSettings: () => ({ meta: { references, projectId: 'project-a' } }),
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

const oldLink = { src: portrait, name: 'Link filename' }
const withPurpose = editorWith([image('prepared-portrait-copy', portrait)])
await sendToAgent(withPurpose, 'Use the prepared reference', [], null, [], [], '', { loose: [oldLink] })
assert.deepEqual(sent[3].refs, [{
  id: 'loose:0', src: portrait, kind: 'image', name: 'Portrait original', notes: 'Use the original composition.',
}], 'the old link should resolve the one matching project purpose without placing or duplicating the original')
assert.match(sent[3].context, /Already attached reference items from it: 1./)
assert.equal(availableDraftReferences([oldLink], prepared)[0].referenceKey, 'prepared-portrait')

const alternative = { src: portrait, key: 'prepared-style', name: 'Reference for style', notes: 'Keep only the pencil texture.' }
const withTwoPurposes = editorWith([], [...prepared, alternative])
assert.deepEqual(availableDraftReferences([oldLink], [...prepared, alternative]), [oldLink])
await sendToAgent(withTwoPurposes, 'An old link with two possible purposes', [], null, [], [], '', { loose: [oldLink] })
assert.equal(sent[4].refs[0].notes, undefined, 'a URL alone must not choose between two user purposes')
looseRefsAtom.set([oldLink, { src: tones, name: 'Tones' }])
attachProjectReference(alternative)
await sendToAgent(withTwoPurposes, 'Use staff-selected style', [], null, [], [], '', { loose: looseRefsAtom.get() })
assert.deepEqual(sent[5].refs.map(({ id, src, notes }) => [id, src, notes]), [
  ['loose:0', portrait, 'Keep only the pencil texture.'], ['loose:1', tones, undefined],
])
attachProjectReference(prepared[0], { keepExistingPurposeFrom: [...prepared, alternative] })
await sendToAgent(withTwoPurposes, 'Reselect the same asset from the library', [], null, [], [], '', {
  loose: looseRefsAtom.get(),
})
assert.deepEqual(sent[6].refs, sent[5].refs, 'the library original must keep the explicitly selected purpose')
attachProjectReference(prepared[0], { keepExistingPurposeFrom: prepared })
assert.equal(looseRefsAtom.get()[0].referenceKey, 'prepared-portrait', 'a removed purpose must not block reattaching')
attachProjectReference(alternative)
assert.equal(looseRefsAtom.get()[0].referenceKey, 'prepared-style', 'a reference card can explicitly switch purpose')

// Regenerate reads the message, even if the board, a shape's source or its purpose changed.
const replayEditor = Object.assign(editorWith([image('new', contrast)]), {
  getShape: (id: string) => [image('replaced', contrast), listed].find((shape) => shape.id === id),
})
const replay = { chat_id: 'saved', blocks: [
  { type: 'image', shape: 'shape:removed', url: palette },
  { type: 'image', shape: 'loose:0', url: portrait, notes: 'Match the fabric only.' },
  { type: 'image', shape: 'shape:replaced', url: portrait, notes: 'Match the buttons.' },
  { type: 'image', shape: listed.id, url: tones },
] }
await sendToAgent(replayEditor, 'Original references', [], null, [], [], '', { replay })
const restored = sent.at(-1)!
assert.deepEqual(restored.refs.map(({ id, src, notes }) => [id, src, notes]), [
  ['loose:1', palette, undefined], ['loose:0', portrait, 'Match the fabric only.'],
  ['loose:2', portrait, 'Match the buttons.'], [listed.id, tones, undefined],
])
assert.doesNotMatch(restored.context ?? '', /Linked reference frame/)
await sendToAgent(replayEditor, 'Original text only', [], null, [], [], '', { replay: { ...replay, blocks: [] } })
assert.deepEqual(sent.at(-1)!.refs, [])
await assert.rejects(sendToAgent(replayEditor, 'Missing source', [], null, [], [], '', {
  replay: { ...replay, blocks: [{ type: 'image', shape: listed.id }] },
}), /referenceUnavailable/)

process.stdout.write('Linked frame reference order and exact original count verified\n', () => process.exit(0))
