// Exercise the real editor-to-host boundary without a model or a live queue.
import assert from 'node:assert/strict'
import { NeedKeyError, queuePrompt, UncertainResultError } from '../../../src/comfy'
import { WS_NODE } from '../../../src/wavespeed'
import { freshEdit } from '../../../src/videoEdit'
import { renderEdit, timelineGraph } from '../../../src/videoRender'
import { CLIENT_ID, keyStatusAtom } from './stubs'

const calls: string[] = []
const clip = { filename: 'cut.mp4', type: 'output', subfolder: 'comfyart' }
Object.assign(globalThis, { location: { origin: 'http://127.0.0.1:8188' } })
const edit = freshEdit('/view?filename=take.mp4&type=input', 3)
const { graph } = await timelineGraph(edit, 960, 960)
let result: unknown = { prompt_id: 'edit-1' }
globalThis.fetch = async (url, options) => {
  calls.push(String(url))
  if (url === '/api/prompt') {
    assert.equal(options?.method, 'POST')
    assert.deepEqual(JSON.parse(String(options?.body)), { client_id: CLIENT_ID, prompt: graph })
    return Response.json(result)
  }
  assert.equal(url, '/api/history/edit-1')
  return Response.json({ 'edit-1': { outputs: { r: { images: [clip] } } } })
}

keyStatusAtom.set({ configured: false })
assert.deepEqual(await renderEdit(edit, 960, 960, () => {}), clip)
assert.deepEqual(calls, ['/api/prompt', '/api/history/edit-1'])
const model = { class_type: 'KSampler', inputs: {} }
await assert.rejects(queuePrompt(graph))
await assert.rejects(queuePrompt({ r: model }, 'local'))
await assert.rejects(queuePrompt({ ...graph, other: model }, 'local'))
await assert.rejects(queuePrompt({ r: { ...graph.r, inputs: {} } }, 'local'))
for (const patch of [{ filename_prefix: 'other' }, { extra: true }]) {
  await assert.rejects(queuePrompt({ r: { ...graph.r, inputs: { ...graph.r.inputs, ...patch } } }, 'local'))
}
await assert.rejects(queuePrompt({ ws: { class_type: WS_NODE, inputs: {} } }, 'local'), NeedKeyError)
assert.equal(calls.length, 2)
for (result of [{}, { prompt_id: 'ws:foreign' }]) {
  await assert.rejects(queuePrompt(graph, 'local'), UncertainResultError)
}
assert.equal(calls.length, 4)
globalThis.fetch = async () => { throw new Error('connection lost') }
await assert.rejects(queuePrompt(graph, 'local'), UncertainResultError)
