import assert from 'node:assert/strict'
import { duplicateProject, saveProject } from './projects'

let response: Response
Object.assign(globalThis, { request: async () => response })
const save = () => saveProject('original', {}, 'Guide', [])
const copy = () => duplicateProject('original', 'Guide')

for (const invalid of [
  new Response(null, { status: 204 }), new Response('{'), Response.json({}),
  Response.json({ id: 'other' }), Response.json({ id: 'original', error: 'failed' }),
  Response.json({ id: 'original', ok: false }),
]) {
  response = invalid
  await assert.rejects(save(), /saveFailed/)
}
response = Response.json({ id: 'original' })
assert.equal((await save()).id, 'original')

response = Response.json({ id: 'copy1234', success: false })
assert.equal(await copy(), null)
response = Response.json({ id: 'copy1234' })
assert.equal(await copy(), 'copy1234')
