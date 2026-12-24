import { atom, getSnapshot, react, type Editor } from 'tldraw'

import { maybeSaveVersion } from './history'
import { errorText } from './jobs'
import { t } from './i18n'
import { coversOf, duplicateProject, loadProject, openProject, saveProject } from './projects'

export type SaveState = 'saved' | 'pending' | 'saving' | 'error'

const SAVE_DELAY = 800

export const saveStateAtom = atom<{ state: SaveState; error?: string; time?: number }>('save state', { state: 'pending' })  // #305: never green until a real persist

// An unmounted editor may still have a PUT in flight. Serialize writes for
// the same project across mounts, without delaying unrelated projects.
const writes = new Map<string, Promise<void | string>>()

// Waiting only at save time is too late: a remounted editor could already
// have read an older document and overwrite the last edit on its next save.
export async function loadEditorProject(id: string, active: () => boolean, onError: (message: string) => void, creating = false) {
  let failure: string | void = undefined
  while (writes.has(id)) {
    failure = await writes.get(id)
    if (!active()) return null
  }
  if (failure) onError(failure)
  return loadProject(id, { creating })
}

let current: {
  id: string; editor: Editor; save: () => Promise<void>; canSave: () => boolean; copying?: boolean
} | null = null

export const saveNow = () => current?.save() ?? Promise.resolve()

export async function duplicateCurrentProject(id: string) {
  const session = current
  if (!session || session.id !== id || session.copying || !session.canSave()) return
  // A second menu action can arrive during either write. Only this editor
  // session owns the guard, even if the same project is reopened meanwhile.
  session.copying = true
  try {
    const { editor } = session
    // Compare immutable records too: the document may have changed and saved
    // again while the duplicate request was in flight.
    const records = Object.values(editor.store.serialize('document'))
    const unchanged = () => {
      if (current !== session || !session.canSave() || saveStateAtom.get().state !== 'saved') return false
      const now = editor.store.serialize('document')
      return records.length === Object.keys(now).length && records.every(r => now[r.id] === r)
    }
    await session.save()
    if (!unchanged()) return
    const copy = await duplicateProject(id, editor.getDocumentSettings().name)
    if (!unchanged()) return
    if (!copy) throw new Error(t('home.projectNotFound'))
    openProject(copy)
  } finally {
    session.copying = false
  }
}

export function startAutosave(editor: Editor, id: string, canSave: () => boolean, onSaved: () => void) {
  let timer = 0
  let changed = 0
  let revision = 0
  const save = async () => {
    clearTimeout(timer)
    timer = 0
    if (!canSave()) return
    while (writes.has(id)) await writes.get(id)
    if (current?.save !== save || !canSave()) return
    const savingRevision = revision
    const snapshot = getSnapshot(editor.store)
    const count = editor.store.query.records('shape').get().length
    saveStateAtom.set({ state: 'saving' })
    const running = saveProject(id, snapshot, editor.getDocumentSettings().name, coversOf(editor.store.allRecords()))
      .then(() => {
        if (current?.save !== save) return
        // A later edit already marked the document pending. Its own save must
        // complete before it is safe to close, even for edits in the same ms.
        if (savingRevision === revision) saveStateAtom.set({ state: 'saved', time: Date.now() })
        onSaved()
        maybeSaveVersion(id, () => snapshot, count)
      })
      .catch((e) => {
        const error = errorText(e)
        if (current?.save === save) saveStateAtom.set({ state: 'error', error })
        return error
      })
      .finally(() => { writes.delete(id) })
    writes.set(id, running)
    await running
  }
  const due = () => {
    const wait = changed + SAVE_DELAY - Date.now()
    if (wait > 0) timer = window.setTimeout(due, wait)
    else void save()
  }
  // store.listen batches until the next frame. A save response or navigation
  // can arrive first. Observe document changes at transaction commit instead,
  // leaving session updates (selection, zoom) out of the save queue.
  const histories = Array.from(editor.store.scopedTypes.document, type => editor.store.query.filterHistory(type))
  const pending = { state: 'pending' } as const
  const stop = react('ComfyArt document autosave', () => {
    for (const history of histories) history.get()
    revision++
    if (revision === 1) return // Initial subscription, no edit.
    changed = Date.now()
    saveStateAtom.set(pending)
    if (!timer) timer = window.setTimeout(due, SAVE_DELAY)
  })
  const warn = (e: BeforeUnloadEvent) => {
    if (saveStateAtom.get().state !== 'saved' && canSave()) e.preventDefault()
  }
  window.addEventListener('beforeunload', warn)
  current = { id, editor, save, canSave }
  return {
    save,
    stop: () => {
      stop()
      clearTimeout(timer)
      window.removeEventListener('beforeunload', warn)
      if (current?.save === save) current = null
    },
  }
}
