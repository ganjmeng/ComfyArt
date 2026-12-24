import assert from 'node:assert/strict'
import { createTLStore, defaultShapeUtils, getSnapshot } from 'tldraw'
import { restoreVersion } from './history'
import { loadEditorProject } from './autosave'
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

// A load failure must stop before the editor can save a blank replacement.
const open = (creating = false) => loadEditorProject('original', () => true, assert.fail, creating)
for (const invalid of [
  new Response('{'), new Response(null, { status: 204 }), Response.json({}),
  Response.json(null), Response.json({ error: 'offline' }), Response.json({ session: {} }),
  Response.json({ document: { schema: {}, store: {} } }),
]) {
  response = invalid
  await assert.rejects(open(), /requestFailed/)
}
response = new Response(null, { status: 404 })
await assert.rejects(open(), /projectNotFound/)
assert.equal(await open(true), null)
response = Response.json(null)
await assert.rejects(open(true), /requestFailed/)
const store = createTLStore({ shapeUtils: defaultShapeUtils })
store.ensureStoreIsUsable()
const snapshot = getSnapshot(store)
for (const data of [snapshot.document, snapshot]) {
  response = Response.json(data)
  assert.deepEqual(await open(), JSON.parse(JSON.stringify(data)))
}
response = Response.json({ ...snapshot, ok: false })
await assert.rejects(open(), /requestFailed/)

// On a full history, a successful backup immediately evicts the oldest entry.
const editor = { store }
const restore = () => restoreVersion(editor, 'original', 1, () => true)
const setName = (name: string) => store.update('document:document', doc => ({ ...doc, name }))
const currentName = () => store.get('document:document').name
setName('Current draft')
let calls: string[] = []
let backup = Response.json({ time: 31 })
let selected = () => Response.json(snapshot)
Object.assign(globalThis, { request: async (path: string, init?: RequestInit) => {
  if (!init) {
    calls.push('read')
    return selected()
  }
  calls.push('backup')
  assert.equal(JSON.parse(String(init.body)).snapshot.document.store['document:document'].name, 'Current draft')
  selected = () => new Response(null, { status: 404 })
  return backup
} })
assert.equal(await restore(), true)
assert.deepEqual(calls, ['read', 'backup'])
assert.equal(currentName(), snapshot.document.store['document:document'].name)
setName('Current draft')
calls = []
selected = () => Response.json({})
await assert.rejects(restore(), /requestFailed/)
assert.deepEqual(calls, ['read'])
selected = () => Response.json(snapshot)
backup = new Response(null, { status: 404 })
await assert.rejects(restore(), /saveFailed/)
assert.equal(currentName(), 'Current draft')
selected = () => { setName('New edit'); return Response.json(snapshot) }
await assert.rejects(restore(), /changedDuringRestore/)
assert.equal(currentName(), 'New edit')
process.exit(0)
