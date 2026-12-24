/** #725: sessionStorage glue for skill-link composer restore. Test-only hide fixture lives in this file, not src/skills.ts. */
import { draftAtom, looseRefsAtom } from '../agent'
import { refFromUrl, refKind } from '../comfy'
import { currentProject } from '../notices'
import { referenceKey, referenceName, type ProjectReference } from '../projectReferences'
import { t } from '../i18n'
import { attachSkill, hiddenSkillNotice, loadSkills, skillAtom, skillNoticeAtom, withPreset, type Skill } from '../skills'
import {
  clearAllSkillLinkRestores,
  clearSkillLinkRestore,
  dedupeLooseRefs,
  isSkillLinkRestoreActive,
  markSkillLinkRestoreActive,
  readSkillLinkRestore,
  writeSkillLinkRestore,
  type SkillLinkRestore,
} from './skillLinkRestore'

function store(): Storage | null {
  try { return sessionStorage } catch { return null }
}

// Retain only the unavailable selector while its notice is visible.
let unavailable: { id: string; presetId?: string } | null = null
/** False until a skill-link handoff or a persisted restore has populated atoms.
 *  Stops the composer’s first empty paint from overwriting sessionStorage on refresh. */
let persistReady = false

export function rememberHiddenSkillId(id: string | null, presetId?: string | null) {
  unavailable = id ? { id, presetId: presetId ?? undefined } : null
}

/** #725 test-only: with localStorage comfyart.e2e=1, comfyart.e2e.hideSkills (comma ids)
 *  is treated as hidden for old-link attach/notice. Does not change HIDDEN_BUILTIN_SKILL_IDS. */
export function e2eHiddenSkillIds(): Set<string> {
  try {
    if (globalThis.localStorage?.getItem('comfyart.e2e') !== '1') return new Set()
    const raw = globalThis.localStorage.getItem('comfyart.e2e.hideSkills') ?? ''
    return new Set(raw.split(',').map((s) => s.trim()).filter(Boolean))
  } catch {
    return new Set()
  }
}

/** Never substitute the base skill when the requested design preset is gone. */
export function attachDraftSkill(skill: Skill, presetId?: string | null): boolean {
  const selected = withPreset(skill, presetId)
  if (presetId && selected.activePreset !== presetId && !hiddenSkillNotice(skill)) {
    skillAtom.set(null)
    skillNoticeAtom.set(t('agentPanel.presetUnavailable'))
    return false
  }
  return attachSkill(selected)
}

/** Attach a skill for a skill-link, honoring the e2e hide fixture. Returns false when no chip is shown. */
export function attachSkillForLink(skill: Skill, presetId?: string | null): boolean {
  if (!skill.custom && e2eHiddenSkillIds().has(skill.id)) {
    skillAtom.set(null)
    skillNoticeAtom.set(hiddenSkillNotice(skill) ?? t('skills.hiddenUnavailable'))
    rememberHiddenSkillId(skill.id, presetId)
    return false
  }
  const ok = attachDraftSkill(skill, presetId)
  rememberHiddenSkillId(ok ? null : skill.id, presetId)
  return ok
}


export function looseRefsFromHandoff(urls: string[]) {
  return dedupeLooseRefs(
    urls.filter((src) => refKind(src) !== 'audio').map((src) => ({ src, name: refFromUrl(src).filename })),
  )
}

function capture(): SkillLinkRestore {
  const skill = skillAtom.get()
  if (skill || !skillNoticeAtom.get()) unavailable = null
  return {
    draft: draftAtom.get(),
    refs: dedupeLooseRefs(looseRefsAtom.get()),
    skillId: skill?.id ?? unavailable?.id ?? null,
    presetId: skill?.activePreset ?? unavailable?.presetId,
  }
}

/** Write the current composer restore if this project has an active skill-link session. */
export function persistSkillLinkRestore() {
  if (!persistReady) return
  const s = store()
  const project = currentProject()
  if (!s || !project || !isSkillLinkRestoreActive(s, project)) return
  writeSkillLinkRestore(s, project, capture())
}

/** #725 last-opened-link-wins: a newer link (or home) drops the previous skill-link restore. */
export function endSkillLinkRestore() {
  persistReady = false
  unavailable = null
  looseRefsAtom.set([])
  draftAtom.set('')
  skillAtom.set(null)
  skillNoticeAtom.set(null)
  const s = store()
  if (!s) return
  clearAllSkillLinkRestores(s)
}

export function applyLooseRefsFromHandoff(urls: string[]) {
  looseRefsAtom.set(looseRefsFromHandoff(urls))
}

/** Apply a fresh skill handoff after attaching the skill; prepared items keep their project identity. */
export function applySkillLinkHandoff(text: string, refs: string[], prepared: ProjectReference[] = []) {
  const s = store()
  // last-opened-link-wins: drop any earlier link's restore (including other projects) first
  if (s) clearAllSkillLinkRestores(s)
  draftAtom.set(text)
  const bySrc = new Map(prepared.map((ref) => [ref.src, ref]))
  looseRefsAtom.set(looseRefsFromHandoff(refs).map((ref) => {
    const item = bySrc.get(ref.src)
    return item ? { src: ref.src, name: referenceName(item), referenceKey: referenceKey(item) } : ref
  }))
  const project = currentProject()
  persistReady = true
  if (s && project) {
    markSkillLinkRestoreActive(s, project)
    writeSkillLinkRestore(s, project, capture())
  }
}

/** After a refresh the URL params are gone — rehydrate draft, composer refs, and skill/notice. */
export async function applyPersistedSkillLinkRestore() {
  const s = store()
  const project = currentProject()
  if (!s || !project) return
  const state = readSkillLinkRestore(s, project)
  if (!state) {
    clearSkillLinkRestore(s, project)
    return
  }
  // Do not expose a sendable draft or persist an empty selector during catalog loading.
  persistReady = false
  const initial = { draft: draftAtom.get(), refs: looseRefsAtom.get(), skill: skillAtom.get() }
  const current = () => currentProject() === project && !persistReady && readSkillLinkRestore(s, project)
  const unchanged = () => initial.skill === skillAtom.get() && initial.draft === draftAtom.get()
    && initial.refs === looseRefsAtom.get()
  const restoreDraft = () => {
    if (state.draft) draftAtom.set(state.draft)
    looseRefsAtom.set(dedupeLooseRefs(state.refs))
  }
  let found: Skill | undefined
  try {
    if (state.skillId) found = (await loadSkills()).find((x) => x.id === state.skillId)
  } catch (error) {
    // Keep the saved selection for a later refresh if the catalog is unavailable.
    if (current() && unchanged()) restoreDraft()
    throw error
  }
  if (!current()) return
  markSkillLinkRestoreActive(s, project)
  if (unchanged()) {
    if (found) attachSkillForLink(found, state.presetId)
    restoreDraft()
  }
  persistReady = true
}
