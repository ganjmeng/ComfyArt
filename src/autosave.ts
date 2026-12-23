import { atom, getSnapshot, type Editor } from 'tldraw'

import { maybeSaveVersion } from './history'
import { errorText } from './jobs'
import { t } from './i18n'
import { coversOf, duplicateProject, openProject, saveProject } from './projects'

export type SaveState = 'saved' | 'pending' | 'saving' | 'error'

const SAVE_DELAY = 800

export const saveStateAtom = atom<{ state: SaveState; error?: string; time?: number }>('save state', { state: 'pending' })  // #305: never green until a real persist

let current: { id: string; editor: Editor; save: () => Promise<void>; canSave: () => boolean } | null = null

export const saveNow = () => current?.save() ?? Promise.resolve()

export async function duplicateCurrentProject(id: string) {
  const session = current
  if (!session || session.id !== id || !session.canSave()) return
  const { editor } = session
  // Store listeners run on the next frame. Compare immutable document records
  // as well, so a last edit cannot slip through before the pending notification.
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
}

export function startAutosave(editor: Editor, id: string, canSave: () => boolean, onSaved: () => void) {
  let timer = 0
  let changed = 0
  let revision = 0
  let running: Promise<void> | null = null
  const save = async () => {
    clearTimeout(timer)
    timer = 0
    if (!canSave()) return
    while (running) await running
    if (current?.save !== save || !canSave()) return
    const savingRevision = revision
    const snapshot = getSnapshot(editor.store)
    const count = editor.store.query.records('shape').get().length
    saveStateAtom.set({ state: 'saving' })
    running = saveProject(id, snapshot, editor.getDocumentSettings().name, coversOf(editor.store.allRecords()))
      .then(() => {
        if (current?.save !== save) return
        // A later edit already marked the document pending. Its own save must
        // complete before it is safe to close, even for edits in the same ms.
        if (savingRevision === revision) saveStateAtom.set({ state: 'saved', time: Date.now() })
        onSaved()
        maybeSaveVersion(id, () => snapshot, count)
      })
      .catch((e) => {
        if (current?.save === save) saveStateAtom.set({ state: 'error', error: errorText(e) })
      })
      .finally(() => { running = null })
    await running
  }
  const due = () => {
    const wait = changed + SAVE_DELAY - Date.now()
    if (wait > 0) timer = window.setTimeout(due, wait)
    else void save()
  }
  const stop = editor.store.listen(() => {
    revision++
    changed = Date.now()
    if (saveStateAtom.get().state !== 'pending') saveStateAtom.set({ state: 'pending' })
    if (!timer) timer = window.setTimeout(due, SAVE_DELAY)
  }, { scope: 'document' })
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
