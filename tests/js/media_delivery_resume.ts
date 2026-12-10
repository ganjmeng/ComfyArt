import assert from 'node:assert/strict'
import type { Editor } from 'tldraw'
import { registerCommandBus } from '../../src/botCommands'
import { registerPlacer, resultsAtom, resumeJobs } from '../../src/jobs'

type ShapeSnapshot = { id: string; type: string; props: { prompt: string }; meta: Record<string, any> }
const id = 'shape:paid-historical-image'
const task = 'paid-fixture-526d'
const promptId = `ws:${task}`
let shape: ShapeSnapshot = {
  id, type: 'ca-generator', props: { prompt: 'KAIRO still' },
  meta: { temp: true, quiet: true, job: { id: promptId, node: 'ws', name: 'KAIRO', kind: 'image', placer: 'receipt-test' } },
}
const calls: string[] = []
let restored = false
let placed = 0
globalThis.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
  const path = String(input)
  calls.push(`${init?.method ?? 'GET'} ${path}`)
  if (path.includes('/mcp_page') || path.includes('/key')) return Response.json({})
  assert.equal(path, `/api/comfyart/wavespeed/history/${task}`)
  return Response.json({ [promptId]: restored ? {
    status: { completed: true, status_str: 'completed', messages: [] },
    generation_succeeded: true,
    outputs: { ws: { images: [{ filename: 'real-fixture.png', subfolder: 'wavespeed', type: 'output',
      metadata: { width: 1664, height: 2224 } }] } },
  } : {
    status: { completed: true, status_str: 'error',
      messages: [['execution_error', { ws_kind: 'localDeliveryUnavailable' }]] },
    generation_succeeded: true,
    outputs: {},
  } })
}

const editor = {
  getShape: (key: string) => key === id && shape ? shape : undefined,
  updateShape: (patch: Partial<ShapeSnapshot>) => { shape = { ...shape, ...patch } },
  deleteShape: () => { throw new Error('the paid holder must remain traceable') },
  store: { query: { records: () => ({ get: () => [shape] }) } },
  sideEffects: { registerAfterDeleteHandler: () => () => undefined },
} as unknown as Editor

registerPlacer('receipt-test', async (_editor, _holder, media, job) => {
  assert.equal(job.id, promptId)
  assert.equal(media.length, 1)
  assert.match(media[0].src, /real-fixture\.png/)
  placed++
})
const unregister = registerCommandBus(editor, 'kairo-fixture', () => false, (error) => assert.fail(error))
const hook = (globalThis as any).__comfyartE2E
assert.ok(hook)
async function wait() {
  const response = await hook.command('wait_generation', { ids: [id], timeout_s: 1 })
  assert.equal(response.ok, true)
  return response.result
}

resumeJobs(editor, (error) => assert.fail(error))
const first = await wait()
assert.equal(first.status, 'done')
assert.equal(first.results[0].status, 'delivery_unavailable')
assert.equal(first.results[0].provider_task_id, task)
assert.equal(first.results[0].generation_succeeded, true)
assert.equal(first.results[0].submitted, true)
assert.equal(first.results[0].placed, false)
assert.equal(first.results[0].delivered, 0)
assert.equal(first.results[0].fallback_blocked, true)
assert.equal(first.results[0].charged, undefined)
assert.equal(shape.meta.job.id, promptId)
assert.equal(shape.meta.job.deliveryUnavailable, true)
assert.deepEqual(shape.meta.job, JSON.parse(JSON.stringify(shape.meta.job)))
assert.equal(placed, 0)

shape = JSON.parse(JSON.stringify(shape))
resultsAtom.set({})
resumeJobs(editor, (error) => assert.fail(error))
assert.deepEqual(await wait(), first)
assert.equal(shape.meta.job.id, promptId)

restored = true
resultsAtom.set({})
resumeJobs(editor, (error) => assert.fail(error))
const successful = await wait()
assert.equal(successful.results[0].status, 'done')
assert.equal(successful.results[0].placed, true)
assert.equal(placed, 1)
assert.equal(calls.filter((call) => call.startsWith('GET /api/comfyart/wavespeed/history/')).length, 3)
assert.equal(calls.filter((call) => call.startsWith('POST ') && !call.endsWith('/mcp_page')).length, 0)
unregister()
console.log(JSON.stringify({ waitState: first.results[0].status, originalTask: task, retainedAfterReload: true,
  placedAfterOriginalRestoration: placed, extraProviderSubmissions: 0 }))
process.exit(0)
