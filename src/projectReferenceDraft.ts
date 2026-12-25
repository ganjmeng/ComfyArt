import { react, transact, type Editor } from 'tldraw'

import { availableDraftReferences, docsAtom, draftAtom, extraRefsAtom, kitsAtom, looseRefsAtom, type LooseRef } from './agent'
import { chatIdAtom, newChatVersion } from './bot'
import { dedupeLooseRefs, isSkillLinkRestoreActive } from './home/skillLinkRestore'
import { attachDraftSkill, loadDraftSelection } from './home/skillLinkSession'
import { readLocal } from './localPrefs'
import { currentProject } from './notices'
import { projectReferences, referenceKey, referenceName, type ProjectReference } from './projectReferences'
import { attachSkill, skillAtom, skillNoticeAtom } from './skills'

interface SavedReferenceDraft {
  skillId?: string
  presetId?: string
  text: string
  refs: { key: string; src: string }[]
}

const draftKey = (project: string, chat: string | null) =>
  `comfyart.projectReferenceDraft.${JSON.stringify([readLocal('Comfy.userId'), project, chat])}`

function storage(): Storage | null {
  try { return sessionStorage } catch { return null }
}

function preparedDraftRefs(loose: LooseRef[], prepared: ProjectReference[]) {
  return availableDraftReferences(loose, prepared).flatMap((ref) =>
    ref.referenceKey ? [{ key: ref.referenceKey, src: ref.src }] : [])
}

function loadDraft(store: Storage, key: string, prepared: ProjectReference[]) {
  try {
    const saved = JSON.parse(store.getItem(key) ?? 'null') as SavedReferenceDraft | null
    if (!saved || !Array.isArray(saved.refs) || typeof saved.text !== 'string') return null
    const byKey = new Map(prepared.map((ref) => [referenceKey(ref), ref]))
    const refs = dedupeLooseRefs(saved.refs.flatMap((entry): LooseRef[] => {
      const ref = byKey.get(entry?.key)
      if (!ref || ref.src !== entry.src) return []
      return [{ src: ref.src, name: referenceName(ref), referenceKey: referenceKey(ref) }]
    }))
    if (!refs.length) {
      store.removeItem(key)
      return null
    }
    return { text: saved.text, refs, skillId: saved.skillId, presetId: saved.presetId }
  } catch { return null }
}

/** Track ordinary prepared-reference drafts after the project and its handoff have loaded. */
export function startProjectReferenceDraft(editor: Editor, project: string, restoreOnEntry: boolean) {
  const store = storage()
  if (!store) return () => {}
  let activeKey: string | undefined
  let hasSavedDraft = false

  let unavailable: Pick<SavedReferenceDraft, 'skillId' | 'presetId'> | null = null
  let pending: object | null = null
  const stop = react('project reference draft', () => {
    const key = draftKey(project, chatIdAtom.get())
    const text = draftAtom.get()
    const loose = looseRefsAtom.get()
    const skill = skillAtom.get()
    const prepared = projectReferences(editor)
    if (isSkillLinkRestoreActive(store, project)) {
      pending = null
      unavailable = null
      activeKey = key
      hasSavedDraft = false
      return
    }

    if (activeKey !== key) {
      unavailable = null
      pending = null
      const replacingHandoff = !activeKey && !restoreOnEntry
      const saved = activeKey || restoreOnEntry ? loadDraft(store, key, prepared) : null
      const replace = saved !== null || hasSavedDraft
      activeKey = key
      hasSavedDraft = saved !== null || replacingHandoff
      if (replace) {
        const other = loose.filter((ref) => !ref.referenceKey)
        const apply = (draft: typeof saved, selected: typeof skill, notice?: string | null) => transact(() => {
          draftAtom.set(draft?.text ?? '')
          looseRefsAtom.set([...other, ...(draft?.refs ?? [])])
          if (notice && draft?.skillId) {
            unavailable = { skillId: draft.skillId, presetId: draft.presetId }
            skillAtom.set(null)
            skillNoticeAtom.set(notice)
          } else if (!selected) attachSkill(null)
          else if (!attachDraftSkill(selected, draft?.presetId)) {
            unavailable = { skillId: selected.id, presetId: draft?.presetId }
          }
        })
        if (!saved?.skillId) return apply(saved, null)
        // Restore the whole selection together. Never send the text while the exact
        // installed Skill is still loading, or replace a newer selection after a switch.
        const request = pending = {}
        apply(null, null)
        const initialRefs = looseRefsAtom.get()
        void loadDraftSelection(saved.skillId).then(({ skill: found, notice }) => {
          if (pending !== request || currentProject() !== project || key !== draftKey(project, chatIdAtom.get())) return
          pending = null
          const fresh = loadDraft(store, key, projectReferences(editor))
          if (fresh && fresh.skillId === saved.skillId && looseRefsAtom.get() === initialRefs) {
            apply(fresh, found ?? null, notice)
          }
        })
        return
      }
    }

    if (pending && !text && !skill && !loose.some((ref) => ref.referenceKey)) return
    pending = null
    if (skill || !skillNoticeAtom.get()) unavailable = null
    const refs = preparedDraftRefs(loose, prepared)
    try {
      if (refs.length) store.setItem(key, JSON.stringify({
        text, refs, skillId: skill?.id ?? unavailable?.skillId,
        presetId: skill?.activePreset ?? unavailable?.presetId,
      } satisfies SavedReferenceDraft))
      else if (hasSavedDraft) store.removeItem(key)
    } catch { /* Storage can be unavailable or full. */ }
    hasSavedDraft = refs.length > 0
  })
  return () => { pending = null; stop() }
}

/** Keep a failed send in the draft scope it came from, even after chat navigation. */
export function captureReferenceDraftRecovery(editor: Editor, text: string, loose: LooseRef[]) {
  const refs = preparedDraftRefs(loose, projectReferences(editor))
  const skill = skillAtom.get()
  const project = currentProject()
  const fresh = newChatVersion.get()
  let chat = chatIdAtom.get()
  let key = draftKey(project, chat)
  const sameProject = () => !editor.isDisposed && project === currentProject() && key === draftKey(project, chat)
    && (chat !== null || fresh === newChatVersion.get())
  const isCurrent = () => sameProject() && chatIdAtom.get() === chat
  return {
    isCurrent,
    onCreated(id: string) {
      if (chat !== null || !sameProject()) return
      chat = id
      key = draftKey(project, chat)
    },
    restore() {
      if (!sameProject()) return
      if (isCurrent()) {
        if (!draftAtom.get() && !looseRefsAtom.get().length && !skillAtom.get()
          && !extraRefsAtom.get().length && !kitsAtom.get().length && !docsAtom.get().length) {
          transact(() => {
            draftAtom.set(text)
            looseRefsAtom.set(loose)
            attachSkill(skill)
          })
        }
        return
      }
      if (!refs.length) return
      const store = storage()
      try {
        if (store && !store.getItem(key)) store.setItem(key, JSON.stringify({ text, refs, skillId: skill?.id, presetId: skill?.activePreset } satisfies SavedReferenceDraft))
      } catch { /* Storage can be unavailable or full. */ }
    },
  }
}

/** An explicit New Chat starts a clean unbound reference draft. */
export function discardUnboundReferenceDraft(project: string) {
  const store = storage()
  if (!store || isSkillLinkRestoreActive(store, project)) return
  try { store.removeItem(draftKey(project, null)) } catch { /* Storage unavailable. */ }
  const loose = looseRefsAtom.get()
  if (chatIdAtom.get() !== null || !loose.some((ref) => ref.referenceKey)) return
  transact(() => {
    draftAtom.set('')
    attachSkill(null)
    looseRefsAtom.set(loose.filter((ref) => !ref.referenceKey))
  })
}
