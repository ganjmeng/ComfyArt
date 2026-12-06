import assert from 'node:assert/strict'

import { startJob, whenSubmitted } from '../../../src/jobs'
import { wsBuilt, type WsInputs } from '../../../src/wavespeed'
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

async function submit(feature: string, usageCommand?: UsageCommand, approvedImageMaxUsd?: number, options?: Partial<WsInputs>) {
  const holder = `shape:holder-${requests.length}` as const
  const first = requests.length
  const job = startJob(editor, holder, Promise.resolve(wsBuilt({ feature, model, ...options })), {
    name: 'Usage wire fixture', usageCommand, approvedImageMaxUsd,
    approvedModel: approvedImageMaxUsd === undefined ? undefined : model,
  }, (error) => failures.push(error))
  assert.equal(await whenSubmitted(holder), 'ok')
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

const old = await submit('image_edit', undefined, 0.12)
assert.equal(old.posted[0].inputs.approved_model, model)
assert.equal(old.posted[0].inputs.approved_image_max_usd, 0.12)
assert.equal(old.posted[0].inputs.confirmed, true)
assert.equal(old.posted[0].usage_command_id, undefined)
assert.equal(old.posted[0].usage_holder_id, undefined)

const constraints = { model, max_usd: 0.5 }
const managed = await submit('image_to_video', { id: 'managed-animation', action: 'animate_image' }, undefined, {
  duration: 8, ratio: '3:4', animation_constraints: constraints,
})
assert.equal(managed.posted.length, 1)
assert.equal(managed.posted[0].usage_command_id, 'managed-animation')
assert.equal(managed.posted[0].usage_holder_id, managed.holder)
assert.equal(managed.posted[0].inputs.confirmed, true)
assert.equal(managed.posted[0].inputs.duration, 8)
assert.equal(managed.posted[0].inputs.ratio, '3:4')
assert.deepEqual(managed.posted[0].inputs.animation_constraints, constraints)
assert.deepEqual(failures, [])
