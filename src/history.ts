import { getSnapshot, loadSnapshot, type Editor, type TLEditorSnapshot } from 'tldraw'

import { t } from './i18n'
import { call, checkProjectSnapshot } from './projects'

const INTERVAL = 5 * 60 * 1000

export interface Version { time: number; count: number }

const versions = (id: string, rest = '') => `/comfyart/projects/${encodeURIComponent(id)}/versions${rest}`
let last = 0

export async function listVersions(id: string): Promise<Version[]> {
  return (await call<{ versions: Version[] }>(versions(id)))?.versions ?? []
}

export async function saveVersion(id: string, snapshot: TLEditorSnapshot, count: number) {
  last = Date.now()
  return call<{ time: number; ok?: boolean; success?: boolean }>(versions(id), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ snapshot, count }) })
}

export function maybeSaveVersion(id: string, snapshot: () => TLEditorSnapshot, count: number) {
  if (Date.now() - last < INTERVAL) return
  void saveVersion(id, snapshot(), count).catch(() => { /* Automatic history is best effort. */ })
}

export async function loadVersion(id: string, time: number): Promise<TLEditorSnapshot> {
  const snapshot = await call<TLEditorSnapshot>(versions(id, `/${time}`))
  if (!snapshot) throw new Error(`version ${time} not found`)
  checkProjectSnapshot(snapshot)
  return snapshot
}

const restoring = new WeakSet<Editor>()

export async function restoreVersion(editor: Editor, id: string, time: number, active: () => boolean) {
  if (!active() || restoring.has(editor)) return false
  // Reading the document counters avoids waiting a frame for store.listen.
  const unchanged = Array.from(editor.store.scopedTypes.document, type => {
    const history = editor.store.query.filterHistory(type)
    const start = history.get()
    return () => history.get() === start
  })
  const current = () => {
    if (!active()) return false
    if (!unchanged.every(check => check())) throw new Error(t('historyDialog.changedDuringRestore'))
    return true
  }
  restoring.add(editor)
  try {
    // Saving first evicts the requested version when it is the oldest of 30.
    const target = await loadVersion(id, time)
    if (!current()) return false
    const backup = await saveVersion(id, getSnapshot(editor.store), editor.store.query.records('shape').get().length)
    if (!current()) return false
    if (!backup || !Number.isSafeInteger(backup.time) || backup.time <= 0 ||
        'error' in backup || backup.ok === false || backup.success === false) {
      throw new Error(t('projectHeader.saveFailed'))
    }
    loadSnapshot(editor.store, target)
    return true
  } finally {
    restoring.delete(editor)
  }
}
