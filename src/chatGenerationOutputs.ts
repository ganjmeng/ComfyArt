interface GenerationRow {
  index: number
  result?: { text?: string }
  canOwn: boolean
}

type WaitRow = { id?: string; job_id?: string; status?: string; urls?: unknown }

export function waitOutputUrls(text?: string): string[] {
  return text?.match(/\/api\/view\?[^"\s\\]*type=\w+/g) ?? []
}

function parse<T>(text?: string): T | undefined {
  if (!text) return undefined
  try { return JSON.parse(text) as T } catch { return undefined }
}

/** Canvas jobs return holder IDs; each wait result describes that holder, even in a different order. */
export function chatGenerationOutputs(rows: GenerationRow[], waits: { text?: string }[]) {
  const owners = new Map<string, GenerationRow | null>()
  const knownRows = new Set<number>()
  for (const row of rows) {
    const ids = parse<{ ids?: unknown }>(row.result?.text)?.ids
    if (!Array.isArray(ids)) continue
    for (const id of new Set(ids)) {
      if (typeof id !== 'string' || !id) continue
      knownRows.add(row.index)
      owners.set(id, owners.has(id) ? null : row)
    }
  }

  const failed = new Set<number>()
  const delivered = new Set<number>()
  type PreviewTarget = number | 'legacy' | undefined
  const targets = new Map<string, PreviewTarget>()
  for (const wait of waits) {
    const results = parse<{ results?: WaitRow[] }>(wait.text)?.results
    const byUrl = new Map<string, PreviewTarget>()
    if (Array.isArray(results)) {
      for (const item of results) {
        const id = item?.id || item?.job_id
        const row = id ? owners.get(id) : undefined
        if (row && item.status === 'error') failed.add(row.index)
        if (row && item.status === 'done') delivered.add(row.index)
        if (!Array.isArray(item?.urls)) continue
        const target = item.status == null || item.status === 'done'
          ? row?.canOwn ? row.index : !id || !knownRows.size ? 'legacy' : undefined
          : undefined
        for (const url of item.urls) {
          if (typeof url !== 'string') continue
          for (const src of waitOutputUrls(url)) {
            if (typeof byUrl.get(src) !== 'number') byUrl.set(src, target)
          }
        }
      }
    }
    // Preserve the extraction/order of stored textual waits. A structured result for an
    // unrecognized holder stays at the end of the turn, without borrowing another model's label.
    for (const src of waitOutputUrls(wait.text)) {
      const target = byUrl.has(src) ? byUrl.get(src) : 'legacy'
      if (!targets.has(src) || (typeof targets.get(src) !== 'number' && typeof target === 'number')) {
        targets.set(src, target)
      }
    }
  }

  // A wait can contain several jobs for a single generation call. Keep a partly delivered row visible.
  for (const index of delivered) failed.delete(index)
  const firstViable = rows.find((row) => row.canOwn && !failed.has(row.index))?.index
  const previews = new Map<number | undefined, string[]>()
  for (const [src, target] of targets) {
    const key = target === 'legacy' ? firstViable : target
    const group = previews.get(key) ?? []
    group.push(src)
    previews.set(key, group)
  }
  return { previews, failed, knownRows }
}
