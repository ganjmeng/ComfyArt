import assert from 'node:assert/strict'
import { createTLStore, defaultShapeUtils } from 'tldraw'
import { duplicateCurrentProject, saveStateAtom, startAutosave } from './autosave'

const store = createTLStore({ shapeUtils: defaultShapeUtils })
store.ensureStoreIsUsable()
const doc = store.allRecords().find(r => r.typeName === 'document')
const editor = { store, getDocumentSettings: () => store.get(doc.id) }
const opened: string[] = []
let saveStatus = 503
let copies = 0
let reply = (): Response | Promise<Response> => new Response(null, { status: 404 })
Object.assign(globalThis, {
  window: Object.assign(new EventTarget(), { setTimeout, devicePixelRatio: 1 }),
  requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
  location: { pathname: '/', origin: 'https://test.invalid', assign: url => opened.push(new URL(url).searchParams.get('project')) },
  request: async (path, init) => {
    if (init.method === 'PUT') return Response.json({ id: 'map' }, { status: saveStatus })
    if (path.endsWith('/versions')) return Response.json({})
    assert.equal(path, '/comfyart/projects/map/duplicate')
    copies++
    return reply()
  },
})
const saver = startAutosave(editor, 'map', () => true, () => {})
const duplicate = () => duplicateCurrentProject('map')
await duplicate()
assert.equal(saveStateAtom.get().state, 'error')
assert.equal(copies, 0)
saveStatus = 200
await assert.rejects(duplicate(), /projectNotFound/)
reply = () => Response.json({ id: 'other' })
await assert.rejects(duplicate(), /projectNotFound/)
reply = () => {
  // No animation frame yet. This edit is in the store but not the save-state atom.
  store.put([{ ...doc, name: 'Revised map' }])
  return Response.json({ id: 'copy1234' })
}
await duplicate()
assert.equal(copies, 3)
assert.deepEqual(opened, [])
store._flushHistory()
// Opening the menu again while the server makes a copy must not write twice.
const sent = Promise.withResolvers<void>()
const release = Promise.withResolvers<Response>()
reply = () => {
  sent.resolve()
  return release.promise
}
const first = duplicate()
await sent.promise
const repeated = duplicate()
release.resolve(Response.json({ id: 'copy1234' }))
await Promise.all([first, repeated])
assert.equal(copies, 4)
assert.deepEqual(opened, ['copy1234'])
reply = () => Response.json({ id: 'copy1234' })
await duplicate()
assert.equal(copies, 5)
assert.deepEqual(opened, ['copy1234', 'copy1234'])
saver.stop()
process.exit(0)
