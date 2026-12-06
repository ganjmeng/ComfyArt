import assert from 'node:assert/strict'

import { startJob, whenSubmitted } from '../../../src/jobs'
import { wsBuilt } from '../../../src/wavespeed'
import type { UsageCommand } from '../../../src/comfy'

const editor = { getShape: () => undefined } as never
const model = 'fixture/model'
const failures: string[] = []
const requests: Record<string, any>[] = []

// Drive the real job, queue, and confirmation path with a local response fixture.
globalThis.fetch = async (url, init) => {
  assert.equal(url, '/api/comfyart/wavespeed/run')
  const body = JSON.parse(String(init?.body))
  requests.push(body)
  if (body.inputs.feature === 'image_to_video' && !body.inputs.confirmed) {
    return Response.json({ error: { confirm_usd: 0.6, confirm_token: 'fixture-confirmation' } }, { status: 409 })
  }
  return Response.json({ prompt_id: 'ws:fixture' })
}

async function submit(feature: string, usageCommand?: UsageCommand, imageCommandId?: string) {
  const holder = `shape:holder-${requests.length}` as const
  const first = requests.length
  const job = startJob(editor, holder, Promise.resolve(wsBuilt({ feature, model })), {
    name: 'Usage wire fixture', usageCommand, imageCommandId,
    approvedModel: imageCommandId ? model : undefined,
  }, (error) => failures.push(error))
  assert.deepEqual(await whenSubmitted(holder), { taskId: 'ws:fixture' })
  await job
  const posted = requests.slice(first)
  for (const body of posted) {
    assert.equal(body.inputs.feature, feature)
    assert.equal(body.inputs.usage_command_id, undefined)
    assert.equal(body.inputs.usage_holder_id, undefined)
    assert.equal(body.inputs.usage_event_id, undefined)
  }
  return { holder, posted }
}

for (const feature of ['text_to_image', 'image_edit', 'image_to_video']) {
  const action = feature === 'image_to_video' ? 'animate_image' : 'generate_image'
  const { holder, posted } = await submit(feature, { id: `command-${feature}`, action })
  for (const body of posted) {
    assert.equal(body.usage_command_id, `command-${feature}`)
    assert.equal(body.usage_holder_id, holder)
    assert.equal(body.image_command_id, undefined)
    assert.equal(body.image_holder_id, undefined)
  }
  if (action === 'animate_image') {
    assert.equal(posted.length, 2)
    assert.equal(posted[0].inputs.confirmed, undefined)
    assert.equal(posted[1].inputs.confirm_token, 'fixture-confirmation')
    assert.equal(posted[1].inputs.confirmed, true)
  }
}

for (const [feature, usage] of [
  ['image_edit', undefined],
  ['text_to_video', { id: 'wrong-feature', action: 'generate_image' }],
  ['image_to_video', { id: 'wrong-action', action: 'generate_image' }],
  ['image_edit', { id: 'wrong-action', action: 'animate_image' }],
] as const) {
  const { posted } = await submit(feature, usage)
  for (const body of posted) {
    assert.equal(body.usage_command_id, undefined)
    assert.equal(body.usage_holder_id, undefined)
  }
}

const { holder, posted } = await submit('image_edit', undefined, 'acp-command')
assert.equal(posted[0].image_command_id, 'acp-command')
assert.equal(posted[0].image_holder_id, holder)
assert.equal(posted[0].usage_command_id, undefined)
assert.equal(posted[0].usage_holder_id, undefined)
assert.deepEqual(failures, [])
