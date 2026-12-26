import { atom } from 'tldraw'

import { isViewUrl, readUserJson, writeUserJson } from './comfy'
import { t } from './i18n'

export type LibraryKind = 'brand' | 'character' | 'product' | 'custom'
export interface LibraryItem { id: string; kind: LibraryKind; name: string; description: string; images: string[]; colors: string[]; fonts: string[]; roles?: string[]; logos?: string[]; isDefault?: boolean; fontFiles?: FontFile[]; cover?: string }
export interface FontFile { family: string; src: string }

export const COLOR_ROLES: Record<string, string> = { primary: t('library.primary'), secondary: t('library.secondary'), accent: t('library.accent'), background: t('library.background'), text: t('library.text') }

/** display name shared by the list card and the Assets detail title (#539 P1) */
/** #497: short default「未命名」/「Untitled」 (Assets list + embedded title); canvas KitEditor keeps kitEditor.untitled+kind */
export const kitDisplayName = (item: { name: string; kind: LibraryKind }) => item.name || t('projectHeader.untitled')
export const KIND_LABELS: Record<LibraryKind, string> = { brand: t('library.brandKit'), character: t('library.character'), product: t('library.product'), custom: t('common.custom') }

const FILE = 'comfyart/library.json'

export const libraryAtom = atom<LibraryItem[]>('library', [])

const loadedFonts = new Set<string>()

// SVG export discovers CSS faces used by the exported shapes. A JS-only
// FontFace is visible on canvas but missing from the standalone SVG and PNG.
function registerUpload({ family, src }: FontFile) {
  const style = document.createElement('style')
  const name = `"${CSS.escape(family)}"`
  style.textContent = `@font-face { font-family: ${name}; src: url("${CSS.escape(src)}"); }`
  document.head.appendChild(style)
  void document.fonts.load(`16px ${name}`).catch(() => {
    style.remove()
    loadedFonts.delete(src)
  })
}

export function registerFonts(list: LibraryItem[]) {
  for (const f of list.flatMap((x) => x.fontFiles ?? [])) {
    if (loadedFonts.has(f.src)) continue
    loadedFonts.add(f.src)
    if (isViewUrl(f.src) && /\.(ttf|otf|woff2?)$/i.test(new URL(f.src, location.origin).searchParams.get('filename') ?? '')) {
      registerUpload(f)
    } else {
      void new FontFace(f.family, `url("${f.src}")`).load().then((face) => document.fonts.add(face))
    }
  }
}

export function brandFonts(): string[] {
  return [...new Set(libraryAtom.get().filter((x) => x.kind === 'brand').flatMap((x) => [...(x.fontFiles ?? []).map((f) => f.family), ...x.fonts]))]
}

const channel = typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel('comfyart-library')
let draft: LibraryItem | null = null

function show(list: LibraryItem[]) {
  const item = draft
  const next = item ? list.map((x) => (x.id === item.id ? item : x)) : list
  libraryAtom.set(next)
  registerFonts(next)
  return next
}

export async function loadLibrary(): Promise<LibraryItem[]> {
  return show(await readUserJson<LibraryItem[]>(FILE, []))
}

/** Read the saved library, then apply `fn`, so one tab cannot write a stale list over another tab's save. */
export async function updateLibrary(fn: (list: LibraryItem[]) => LibraryItem[]) {
  const list = fn(await readUserJson<LibraryItem[]>(FILE, []))
  show(list)
  await writeUserJson(FILE, list)
  channel?.postMessage('changed')
  return list
}

if (channel) channel.onmessage = () => void loadLibrary()

export function draftItem(item: LibraryItem | null) {
  draft = item
  show(libraryAtom.get())
}

export function saveDraft() {
  const item = draft
  draft = null
  return item ? updateLibrary((list) => list.map((x) => (x.id === item.id ? item : x))) : Promise.resolve()
}

export function itemImages(item: LibraryItem): string[] {
  return [...(item.logos ?? []), ...item.images]
}

export function linkedKit(brandKit: unknown): LibraryItem | null {
  return libraryAtom.get().find((x) => x.id === brandKit) ?? null
}

export function defaultKitId(): string | null {
  return libraryAtom.get().find((x) => x.kind === 'brand' && x.isDefault)?.id ?? null
}

export function describeItem(item: LibraryItem): string {
  const parts = [`${KIND_LABELS[item.kind]} "${item.name}"`]
  if (item.description) parts.push(item.description)
  if (item.colors.length) parts.push(`colors: ${item.colors.map((c, i) => (item.roles?.[i] ? `${item.roles[i]} ${c}` : c)).join(', ')}`)
  if (item.logos?.length) parts.push(`${item.logos.length} logo image(s) attached first`)
  if (item.fonts.length) parts.push(`fonts: ${item.fonts.join(', ')}`)
  if (item.images.length) parts.push(`${item.images.length} reference image(s) attached`)
  return parts.join('; ')
}
