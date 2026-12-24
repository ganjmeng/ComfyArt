import assert from 'node:assert/strict'
import { createTLStore, defaultShapeUtils, FrameShapeUtil } from 'tldraw'
import { loadEditorProject, saveStateAtom, startAutosave } from './autosave'

const events = Object.assign(new EventTarget(), { setTimeout, devicePixelRatio: 1 })
const first = Promise.withResolvers<void>()
const snapshots = []
Object.assign(globalThis, {
  window: events, requestAnimationFrame: () => 1, cancelAnimationFrame: () => {},
  write: async (_, snapshot) => {
    snapshots.push(snapshot)
    if (snapshots.length === 1) await first.promise
  },
})

const store = createTLStore({ shapeUtils: defaultShapeUtils })
store.ensureStoreIsUsable()
const page = store.allRecords().find(r => r.typeName === 'page')
const put = (name, index) => store.put([store.schema.types.shape.create({
  type: 'frame', parentId: page.id, id: 'shape:' + name, index,
  props: { ...FrameShapeUtil.prototype.getDefaultProps(), name },
})])
put('cover', 'a1')
const editor = { store, getDocumentSettings: () => ({ name: 'Spring' }) }
const saver = startAutosave(editor, 'spring', () => true, () => {})
const saving = saver.save()
put('credits', 'a2')
store._flushHistory()
first.resolve()
await saving

const mayClose = () => events.dispatchEvent(new Event('beforeunload', { cancelable: true }))
assert.equal(saveStateAtom.get().state, 'pending')
assert.equal(mayClose(), false)
assert.deepEqual(globalThis.version.snapshot, JSON.parse(JSON.stringify(snapshots[0])))
assert.equal(globalThis.version.count, 1)
await saver.save()
assert.equal(snapshots[1].document.store['shape:credits'].props.name, 'credits')
assert.equal(saveStateAtom.get().state, 'saved')
assert.equal(mayClose(), true)
saver.stop()

// A write already sent by a previous mount can finish after the editor reopens.
const slow = Promise.withResolvers<void>()
const writes: string[] = []
globalThis.write = async (_, snapshot) => {
  const name = snapshot.document.store['shape:cover'].props.name
  if (name === 'cover') await slow.promise
  writes.push(name)
}
const previous = startAutosave(editor, 'spring', () => true, () => {})
const oldWrite = previous.save()
previous.stop()
const reopened = startAutosave(editor, 'spring', () => true, () => {})
const cover = store.get('shape:cover')
store.put([{ ...cover, props: { ...cover.props, name: 'Final cover' } }])
const latest = reopened.save()
slow.resolve()
await Promise.all([oldWrite, latest])
assert.deepEqual(writes, ['cover', 'Final cover'])
reopened.stop()

// A read racing an old mount's final PUT must see the committed snapshot.
const pending = Promise.withResolvers<void>()
let saved = snapshots[0]
const reads: string[] = []
globalThis.readSavedProject = async id => { reads.push(id); return saved }
globalThis.write = async (_, snapshot) => { await pending.promise; saved = snapshot }
const closing = startAutosave(editor, 'spring', () => true, () => {})
const closingWrite = closing.save()
closing.stop()
const loading = loadEditorProject('spring', () => true, assert.fail)
let active = true
const abandoned = loadEditorProject('spring', () => active, assert.fail)
active = false
await loadEditorProject('autumn', () => true, assert.fail)
assert.deepEqual(reads, ['autumn'])
pending.resolve()
await closingWrite
assert.equal((await loading)?.document.store['shape:cover'].props.name, 'Final cover')
assert.equal(await abandoned, null)
assert.deepEqual(reads, ['autumn', 'spring'])
process.exit(0)
