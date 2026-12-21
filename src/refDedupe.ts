/** #389: one composer chip per canvas shape, even when it is both selected and @-mentioned. Dedupe by id, never by name. */
export function mergeRefIds<T extends string>(selected: readonly T[], hidden: readonly T[], extra: readonly T[]): T[] {
  const out: T[] = []
  for (const id of [...selected.filter((x) => !hidden.includes(x)), ...extra]) if (!out.includes(id)) out.push(id)
  return out
}

/** #389: removing the single chip drops the id from every source (@ list and selection), so nothing reappears. */
export function removeRefId<T extends string>(id: T, selected: readonly T[], hidden: readonly T[], extra: readonly T[]): { hidden: T[]; extra: T[] } {
  return {
    extra: extra.filter((x) => x !== id),
    hidden: selected.includes(id) && !hidden.includes(id) ? [...hidden, id] : [...hidden],
  }
}

/** Identify aliases of the same original without collapsing previews or external URLs. */
export function referenceSourceKey(src: string, origin = globalThis.location?.origin ?? ''): string {
  const path = origin && src.startsWith(`${origin}/`) ? src.slice(origin.length) : src
  if (!/^\/(?:api\/)?view\?[^#]*$/.test(path) || /%(?![\da-f]{2})/i.test(path)) return src

  const query = new URLSearchParams(path.slice(path.indexOf('?') + 1))
  const filename = query.get('filename')
  const type = query.get('type')
  const subfolder = query.get('subfolder') ?? ''
  if (!filename || /[\\/]/.test(filename) || filename.includes('..') ||
      filename.startsWith('blake3:') || /\[(input|output|temp)\]$/.test(filename)) return src
  if (type !== 'input' && type !== 'output' && type !== 'temp') return src
  if (filename.includes('\uFFFD') || subfolder.includes('\uFFFD')) return src
  for (const key of query.keys()) {
    if (!['filename', 'subfolder', 'type'].includes(key) || query.getAll(key).length > 1) return src
  }
  return `/api/view?${new URLSearchParams({ filename, subfolder, type })}`
}
