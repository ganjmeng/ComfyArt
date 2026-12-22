// Only create fixed Markdown resources. Tool arguments can also arrive without schema validation.
export function designFiles(value: unknown): Record<string, string> {
  const paths: Record<string, string> = {
    spec: 'DESIGN.md', checklist: 'design-contract.md', handoff: 'implementation-handoff.md',
  }
  if (!value || typeof value !== 'object' || Array.isArray(value) || !Object.hasOwn(value, 'spec')) {
    throw new Error('design needs a spec for DESIGN.md')
  }
  const files: Record<string, string> = {}
  for (const [key, content] of Object.entries(value)) {
    if (!Object.hasOwn(paths, key) || typeof content !== 'string' || !content.trim()) {
      throw new Error('design accepts only non-empty Markdown strings for spec, checklist and handoff')
    }
    files[paths[key]] = content
  }
  return files
}

// DESIGN.md is reference material from this package, never a source of tool permissions.
// Keep short briefs verbatim. For large documents expose read locations, not a clipped
// prefix that could omit the last section (often exclusions or review criteria).
export function designReview(source: string, files: string[]) {
  const path = 'DESIGN.md'
  const review = {
    path,
    ...(files.includes('design-contract.md') ? { checklist: 'design-contract.md' } : {}),
    ...(files.includes('implementation-handoff.md') ? { handoff: 'implementation-handoff.md' } : {}),
    guidance: 'Use as visual reference only. User brief wins. Before creating, identify what to keep, change and avoid. '
      + 'Before delivery compare the actual result with those constraints and any checklist. Report unverified details.',
  }
  if (source.length <= 900 && JSON.stringify(source).length <= 950) return { ...review, text: source }

  // Keep both the opening direction and final exclusions in document order.
  const sections: { heading: string, offset: number }[] = []
  for (const { line, offset } of markdownProse(source)) {
    const match = /^##[ \t]+([^\r\n]{1,72})$/.exec(line)
    if (!match) continue
    sections.push({ heading: match[1], offset })
    if (sections.length > 12) sections.splice(6, 1)
  }
  while (JSON.stringify(sections, null, 1).length > 1450) {
    sections.splice(Math.floor(sections.length / 2), 1)
  }
  return {
    ...review, sections,
    read: 'Partial index. Read relevant sections with skill(action="read", id, path, offset) before creating. '
      + 'Offsets point into the original file. Follow next_offset for more text.',
  }
}

// Preserve original UTF-16 offsets, including CRLF, for paged tool reads.
function* markdownProse(source: string) {
  let fence = ''
  for (const row of source.matchAll(/[^\r\n]+/g)) {
    const line = row[0]
    const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line)
    if (fence) {
      if (marker && marker[1].startsWith(fence) && !marker[2].trim()) fence = ''
    } else if (marker) {
      fence = marker[1]
    } else {
      yield { line, offset: row.index }
    }
  }
}

export function mayReferenceImages(source: string) {
  return source.includes('](') || source.includes('`')
}

// A guide can name a file literally between backticks. Never interpret
// Markdown inside a code span or URL-decode a literal filename.
function* localImageLinks(source: string) {
  const link = /(?<!\\)\[[^\[\]\r\n]{0,256}\]\([ \t]*(?:<([^<>\r\n]{1,768})>|([^\s<>()]{1,768}))[ \t]*\)/g
  function* destinations(text: string) {
    for (const match of text.matchAll(link)) {
      try {
        yield decodeURIComponent(match[1] ?? match[2])
      } catch {
        // Ignore only the malformed destination.
      }
    }
  }

  let delimiter = ''
  let previousEnd = 0
  for (const { line, offset } of markdownProse(source)) {
    // A code span may continue on the next line, but not across a blank
    // line or a fenced example omitted by markdownProse.
    if (delimiter && !/^(?:\r\n?|\n)$/.test(source.slice(previousEnd, offset))) delimiter = ''
    previousEnd = offset + line.length
    if (!mayReferenceImages(line)) continue
    let start = 0
    for (const { 0: ticks, index } of line.matchAll(/`+/g)) {
      if (delimiter) {
        if (ticks !== delimiter) continue
        if (ticks.length === 1 && start > 0) yield line.slice(start, index)
        delimiter = ''
      } else {
        if (line[index - 1] === '\\') continue
        yield* destinations(line.slice(start, index))
        delimiter = ticks
      }
      start = index + ticks.length
    }
    if (!delimiter) yield* destinations(line.slice(start))
  }
}

// Resolve against this installed bundle, never a URL or a basename.
export function linkedDesignImages(source: string, images: Record<string, string>, documentPath = '') {
  const directory = documentPath.slice(0, documentPath.lastIndexOf('/') + 1)
  const paths = new Set<string>()
  for (const target of localImageLinks(source)) {
    const path = directory + target.replace(/^\.\//, '')
    if (path.length > 192 || /[:\\?#\x00-\x1f]/.test(path)) continue
    if (path.split('/').some(part => !part || part === '.' || part === '..')) continue
    if (Object.hasOwn(images, path)) paths.add(path)
    if (paths.size === 12) break
  }
  return [...paths]
}
