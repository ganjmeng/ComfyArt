import { react, transact, type Editor } from 'tldraw'

import { availableDraftReferences, draftAtom, looseRefsAtom, type LooseRef } from './agent'
import { saveNow } from './autosave'
import { chatIdAtom } from './bot'
import { dedupeLooseRefs, isSkillLinkRestoreActive } from './home/skillLinkRestore'
import { readLocal } from './localPrefs'
import { currentProject } from './notices'
import { projectReferences, referenceKey, referenceName, type ProjectReference } from './projectReferences'

interface SavedReferenceDraft {
  text: string
  refs: SavedReference[]
}

type SavedReference = { key: string; src: string }
const pendingUnbound = new WeakMap<Editor, SavedReferenceDraft>()

const draftKey = (project: string, chat: string | null) =>
  `comfyart.projectReferenceDraft.${JSON.stringify([readLocal('Comfy.userId'), project, chat])}`

function storage(): Storage | null {
  try { return sessionStorage } catch { return null }
}

function preparedDraftRefs(loose: LooseRef[], prepared: ProjectReference[]) {
  return availableDraftReferences(loose, prepared).flatMap((ref) =>
    ref.referenceKey ? [{ key: ref.referenceKey, src: ref.src }] : [])
}

function resolveDraftRefs(entries: SavedReference[], prepared: ProjectReference[]) {
  const byKey = new Map(prepared.map((ref) => [referenceKey(ref), ref]))
  return dedupeLooseRefs(entries.flatMap((entry): LooseRef[] => {
    const ref = byKey.get(entry?.key)
    if (!ref || ref.src !== entry.src) return []
    return [{ src: ref.src, name: referenceName(ref), referenceKey: referenceKey(ref) }]
  }))
}

function loadDraft(store: Storage, key: string, prepared: ProjectReference[]) {
  try {
    const saved = JSON.parse(store.getItem(key) ?? 'null') as SavedReferenceDraft | null
    if (!saved || !Array.isArray(saved.refs) || typeof saved.text !== 'string') return null
    const refs = resolveDraftRefs(saved.refs, prepared)
    if (!refs.length) {
      store.removeItem(key)
      return null
    }
    return { text: saved.text, refs }
  } catch { return null }
}

function unboundRefs(editor: Editor): SavedReference[] {
  const stored = editor.getDocumentSettings().meta.referenceDraft
  if (!Array.isArray(stored)) return []
  return stored.flatMap((entry) => entry && typeof entry === 'object' && !Array.isArray(entry)
    && typeof entry.key === 'string' && typeof entry.src === 'string' ? [{ key: entry.key, src: entry.src }] : [])
}

function writeUnbound(editor: Editor, refs: SavedReference[]) {
  if (sameRefs(unboundRefs(editor), refs)) return false
  const doc = editor.getDocumentSettings()
  editor.run(() => editor.updateDocumentSettings({ meta: { ...doc.meta, referenceDraft: refs } }), { history: 'ignore' })
  return true
}

function sameRefs(left: SavedReference[], right: SavedReference[]) {
  return left.length === right.length && left.every((ref, index) => ref.key === right[index].key && ref.src === right[index].src)
}

/** Track ordinary prepared-reference drafts after the project and its handoff have loaded. */
export function startProjectReferenceDraft(editor: Editor, project: string, restoreOnEntry: boolean) {
  const store = storage()
  if (!store) return () => {}
  let activeKey: string | undefined
  let hasSavedDraft = false

  return react('project reference draft', () => {
    const chat = chatIdAtom.get()
    const key = draftKey(project, chat)
    const text = draftAtom.get()
    const loose = looseRefsAtom.get()
    const prepared = projectReferences(editor)
    if (isSkillLinkRestoreActive(store, project)) {
      activeKey = key
      hasSavedDraft = false
      return
    }

    if (activeKey !== key) {
      const replacingHandoff = !activeKey && !restoreOnEntry
      const restore = (activeKey || restoreOnEntry) && (chat !== null || !pendingUnbound.has(editor))
      const local = restore ? loadDraft(store, key, prepared) : null
      const fallback = restore && chat === null && !local ? resolveDraftRefs(unboundRefs(editor), prepared) : []
      const saved = local ?? (fallback.length ? { text: '', refs: fallback } : null)
      const replace = saved !== null || hasSavedDraft
      activeKey = key
      hasSavedDraft = saved !== null || replacingHandoff
      if (replace) {
        transact(() => {
          draftAtom.set(saved?.text ?? '')
          looseRefsAtom.set([...loose.filter((ref) => !ref.referenceKey), ...(saved?.refs ?? [])])
        })
        return
      }
    }

    const refs = preparedDraftRefs(loose, prepared)
    if (chat === null) {
      if (refs.length) pendingUnbound.delete(editor)
      if (!pendingUnbound.has(editor)) writeUnbound(editor, refs)
    }
    try {
      if (refs.length) store.setItem(key, JSON.stringify({ text, refs } satisfies SavedReferenceDraft))
      else if (hasSavedDraft) store.removeItem(key)
    } catch { /* Storage can be unavailable or full. */ }
    hasSavedDraft = refs.length > 0
  })
}

/** Keep a failed send in the draft scope it came from, even after chat navigation. */
export function captureReferenceDraftRecovery(editor: Editor, text: string, loose: LooseRef[]) {
  const refs = preparedDraftRefs(loose, projectReferences(editor))
  if (!refs.length) return null
  const project = currentProject()
  const chat = chatIdAtom.get()
  const key = draftKey(project, chat)
  const sameProject = () => project === currentProject() && key === draftKey(project, chat)
  const isCurrent = () => sameProject() && chatIdAtom.get() === chat
  const captured = { text, refs }
  const store = storage()
  const unbound = chat === null && (!store || !isSkillLinkRestoreActive(store, project))
  const releaseUnbound = () => {
    if (pendingUnbound.get(editor) !== captured) return false
    pendingUnbound.delete(editor)
    return sameProject()
  }
  return {
    isCurrent,
    start() {
      if (unbound) pendingUnbound.set(editor, captured)
    },
    sent() {
      if (releaseUnbound() && sameRefs(unboundRefs(editor), refs) && writeUnbound(editor, [])) void saveNow()
    },
    restore() {
      releaseUnbound()
      if (!sameProject()) return
      if (isCurrent()) {
        if (!draftAtom.get() && !looseRefsAtom.get().length) {
          transact(() => {
            draftAtom.set(text)
            looseRefsAtom.set(loose)
          })
        }
        return
      }
      try {
        if (store && !store.getItem(key)) store.setItem(key, JSON.stringify(captured))
      } catch { /* Storage can be unavailable or full. */ }
    },
  }
}

/** An explicit New Chat starts a clean unbound reference draft. */
export function discardUnboundReferenceDraft(editor: Editor, project: string) {
  const store = storage()
  if (!store || isSkillLinkRestoreActive(store, project)) return
  try { store.removeItem(draftKey(project, null)) } catch { /* Storage unavailable. */ }
  pendingUnbound.delete(editor)
  if (writeUnbound(editor, [])) void saveNow()
  const loose = looseRefsAtom.get()
  if (chatIdAtom.get() !== null || !loose.some((ref) => ref.referenceKey)) return
  transact(() => {
    draftAtom.set('')
    looseRefsAtom.set(loose.filter((ref) => !ref.referenceKey))
  })
}
