import type { Editor } from 'tldraw'

import { t } from './i18n'
import { uuid } from './id'

export type ReferenceSource = 'upload' | 'canvas' | 'assets'

export interface ProjectReference {
  src: string
  name?: string
  notes?: string
  source?: ReferenceSource
  time?: number
  key?: string
  layerKey?: string
}

export const referenceKey = (ref: ProjectReference) => ref.key ?? ref.src

export function referenceName(ref: ProjectReference) {
  if (ref.name) return ref.name
  try { return new URL(ref.src, location.origin).searchParams.get('filename') || t('common.reference') }
  catch { return t('common.reference') }
}

export function projectReferences(editor: Editor): ProjectReference[] {
  return (editor.getDocumentSettings().meta.references as ProjectReference[] | undefined) ?? []
}

export function setProjectReferences(editor: Editor, refs: ProjectReference[]) {
  const doc = editor.getDocumentSettings()
  editor.updateDocumentSettings({ meta: { ...doc.meta, references: refs as any } })
}

export function addProjectReferences(editor: Editor, refs: ProjectReference[]) {
  const next = [...projectReferences(editor)]
  const bySrc = new Map(next.map((ref) => [ref.src, ref]))
  const previousCount = next.length
  const prepared = refs.map((ref) => {
    const existing = bySrc.get(ref.src)
    if (existing) return existing
    const entry = { ...ref, key: ref.key ?? uuid(), time: Date.now() }
    bySrc.set(ref.src, entry)
    next.push(entry)
    return entry
  })
  if (next.length !== previousCount) setProjectReferences(editor, next)
  return prepared
}
