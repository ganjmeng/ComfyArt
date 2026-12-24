import assert from 'node:assert/strict'
import { createTLStore, defaultShapeUtils } from 'tldraw'
import { saveStateAtom, startAutosave } from './autosave'

const events = Object.assign(new EventTarget(), { setTimeout, devicePixelRatio: 1 })
const close = () => events.dispatchEvent(new Event('beforeunload', { cancelable: true }))
const writes = []
const slow = Promise.withResolvers<void>()
Object.assign(globalThis, {
  window: events, requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
  write: async (_, snapshot) => {
    writes.push(snapshot)
    if (writes.length === 2) await slow.promise
  },
})

const store = createTLStore({ shapeUtils: defaultShapeUtils })
store.ensureStoreIsUsable()
const doc = store.allRecords().find(r => r.typeName === 'document')
const editor = { store, getDocumentSettings: () => store.get(doc.id) }
const saver = startAutosave(editor, 'leaflet', () => true, () => {})
await saver.save()
assert.equal(close(), true)

// Both edits happen before a single animation frame can run.
store.put([{ ...doc, name: 'English edition' }])
assert.equal(close(), false)
const saving = saver.save()
store.put([{ ...doc, name: 'Bilingual edition' }])
slow.resolve()
await saving
assert.equal(saveStateAtom.get().state, 'pending')
assert.equal(close(), false)
await saver.save()
assert.equal(writes.at(-1).document.store[doc.id].name, 'Bilingual edition')
assert.equal(close(), true)
saver.stop()
process.exit(0)
