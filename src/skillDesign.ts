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

  const sections = []
  for (const match of source.matchAll(/^##[ \t]+([^\r\n]{1,72})\r?$/gm)) {
    sections.push({ heading: match[1], offset: match.index })
    if (sections.length === 12) break
  }
  const locations = JSON.stringify(sections, null, 1).length <= 1450 ? sections : []
  return {
    ...review, sections: locations,
    read: 'Index only. Read relevant sections with skill(action="read", id, path, offset) before creating. '
      + 'Offsets point into the original file. Follow next_offset for more text.',
  }
}

// Ignore examples in fenced blocks and inline code. Match both image embeds
// and ordinary links to images, in document order, without rendering Markdown.
function* localImageLinks(source: string) {
  const link = /(?<!\\)\[[^\[\]\r\n]{0,256}\]\([ \t]*(?:<([^<>\r\n]{1,768})>|([^\s<>()]{1,768}))[ \t]*\)/g
  let fence = ''
  for (const line of source.split(/\r?\n/)) {
    const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line)
    if (fence) {
      if (marker && marker[1].startsWith(fence) && !marker[2].trim()) fence = ''
    } else if (marker) {
      fence = marker[1]
    } else if (line.includes('](')) {
      const prose = line.replace(/`+[^`]*`+/g, '\n')
      for (const match of prose.matchAll(link)) yield match[1] ?? match[2]
    }
  }
}

// Resolve against this installed bundle, never a URL or a basename.
export function linkedDesignImages(source: string, images: Record<string, string>, documentPath = '') {
  const directory = documentPath.slice(0, documentPath.lastIndexOf('/') + 1)
  const paths = new Set<string>()
  for (const target of localImageLinks(source)) {
    let path: string
    try {
      path = decodeURIComponent(target).replace(/^\.\//, '')
    } catch {
      continue
    }
    path = directory + path
    if (path.length > 192 || /[:\\?#\x00-\x1f]/.test(path)) continue
    if (path.split('/').some(part => !part || part === '.' || part === '..')) continue
    if (Object.hasOwn(images, path)) paths.add(path)
    if (paths.size === 12) break
  }
  return [...paths]
}
