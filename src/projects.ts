import type { TLEditorSnapshot, TLRecord } from 'tldraw'

import { api } from './comfy'
import { t } from './i18n'
import { uuid } from './id'
import { wsBodyError } from './wsErrors'

export const UNTITLED = t('projectHeader.untitled')
const COVERS = 2

export interface ProjectEntry { id: string; name: string; updated: number; covers?: string[] | null; pinned?: boolean }

const url = (id: string, rest = '') => `/comfyart/projects/${encodeURIComponent(id)}${rest}`
const send = (method: string, body: unknown): RequestInit => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

async function readBody<T>(res: Response): Promise<T> {
  const body = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(wsBodyError(body, t('err.requestFailed', res.status)))
  return body as T
}

export async function call<T>(path: string, init?: RequestInit): Promise<T | null> {
  const res = await api(path, init)
  return res.status === 404 ? null : readBody<T>(res)
}

export async function loadProject(id: string, editor?: { creating: boolean }): Promise<TLEditorSnapshot | null> {
  const res = await api(url(id))
  if (res.status === 404) {
    if (editor && !editor.creating) throw new Error(t('home.projectNotFound'))
    return null
  }
  const snapshot = await readBody<TLEditorSnapshot & Partial<TLEditorSnapshot['document']>>(res)
  if (editor) checkProjectSnapshot(snapshot)
  return snapshot
}

export function checkProjectSnapshot(snapshot: TLEditorSnapshot & Partial<TLEditorSnapshot['document']>) {
  // loadSnapshot accepts partial state, even {}. Don't replace the canvas
  // with a missing document. A blank project still has a document and a page.
  if (!snapshot || typeof snapshot !== 'object' || 'error' in snapshot ||
    ('ok' in snapshot && snapshot.ok === false) || ('success' in snapshot && snapshot.success === false)) {
    throw new Error(t('err.requestFailed', t('referencePanel.canvas')))
  }
  // Older projects store the StoreSnapshot directly, without session state.
  const document = 'store' in snapshot ? snapshot : snapshot.document
  const records = document?.store
  if (!document?.schema || !records || typeof records !== 'object' || Array.isArray(records)) {
    throw new Error(t('err.requestFailed', t('referencePanel.canvas')))
  }
  const entries = Object.values(records)
  if (!entries.some(r => r?.typeName === 'document' && records[r.id] === r)
    || !entries.some(r => r?.typeName === 'page' && records[r.id] === r)) {
    throw new Error(t('err.requestFailed', t('referencePanel.canvas')))
  }
}

// A 2xx alone can also be an empty response or an error envelope.
function confirmsProject(entry: ProjectEntry | null, id: string): boolean {
  return entry?.id === id && !('error' in entry)
    && !('ok' in entry && entry.ok === false)
    && !('success' in entry && entry.success === false)
}

export async function saveProject(id: string, snapshot: TLEditorSnapshot, name: string, covers: string[]): Promise<ProjectEntry> {
  const entry = await call<ProjectEntry>(url(id), send('PUT', { snapshot, name, covers }))
  // #305: call() treats HTTP 404 as null; that must not look like a successful save
  if (!entry) throw new Error(t('err.requestFailed', 404))
  if (!confirmsProject(entry, id)) throw new Error(t('projectHeader.saveFailed'))
  return entry
}

export async function listProjects(): Promise<ProjectEntry[]> {
  return (await call<{ projects: ProjectEntry[] }>('/comfyart/projects'))?.projects ?? []
}

export function coversOf(records: TLRecord[]): string[] {
  const srcs = new Map<string, string>()
  for (const r of records) if (r.typeName === 'asset' && r.type === 'image' && r.props.src?.startsWith('/')) srcs.set(r.id, r.props.src)
  const used = records.flatMap((r) => (r.typeName === 'shape' && r.type === 'image' && r.props.assetId && srcs.has(r.props.assetId) ? [srcs.get(r.props.assetId)!] : []))
  return [...new Set(used)].slice(-COVERS).reverse()
}

export async function fillCovers(entries: ProjectEntry[]): Promise<ProjectEntry[]> {
  return Promise.all(entries.map(async (e) => {
    if (e.covers) return e
    const covers = coversOf(Object.values((await loadProject(e.id))?.document.store ?? {}))
    await call(url(e.id), send('PATCH', { covers }))
    return { ...e, covers }
  }))
}

export const renameProject = (id: string, name: string) => call(url(id), send('PATCH', { name }))

export const setPinned = (id: string, pinned: boolean) => call(url(id), send('PATCH', { pinned }))

export async function deleteProjects(ids: string[]) {
  await Promise.all(ids.map((id) => call(url(id), { method: 'DELETE' })))
}

export async function duplicateProject(id: string, name?: string): Promise<string | null> {
  if (name === undefined) {
    const entry = (await listProjects()).find((e) => e.id === id)
    if (!entry) throw new Error(t('home.projectNotFound'))
    name = entry.name
  }
  const copy = uuid().slice(0, 8)
  const created = await call<ProjectEntry>(url(id, '/duplicate'), send('POST', { id: copy, name: t('projects.copyName', name || UNTITLED) }))
  return confirmsProject(created, copy) ? copy : null
}

export function projectUrl(id: string, params: Record<string, string | string[]> = {}) {
  const url = new URL(location.pathname, location.origin)
  url.searchParams.set('project', id)
  for (const [k, v] of Object.entries(params)) for (const x of [v].flat()) url.searchParams.append(k, x)
  return url.toString()
}

export function openProject(id: string) {
  location.assign(projectUrl(id))
}

export const NEW_PARAM = 'new'

export function newProject(params: Record<string, string | string[]> = {}) {
  location.assign(projectUrl(uuid().slice(0, 8), { [NEW_PARAM]: '1', ...params }))
}

/** #278: home send waits until the project service answers before leaving, so a failure keeps the draft on the home page. */
export async function startProject(params: Record<string, string | string[]> = {}) {
  await call<{ projects: ProjectEntry[] }>('/comfyart/projects')
  newProject(params)
}

export async function projectExists(id: string) {
  return (await loadProject(id)) !== null
}

export type HomeView = 'home' | 'projects' | 'skills' | 'assets' | 'schedules' | 'arti'

/** #367/#460: account-level views — skills Explore shell beside home/projects. */
export function openView(view: HomeView) {
  const url = new URL(location.pathname, location.origin)
  if (view !== 'home') url.searchParams.set('view', view)
  location.assign(url)
}
