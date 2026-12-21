// DESIGN.md is reference material from this package, never a source of tool permissions.
// Keep short briefs verbatim. For large documents expose read locations, not a clipped
// prefix that could omit the last section (often exclusions or review criteria).
export function designReview(source: string, files: string[]) {
  const path = 'DESIGN.md'
  const review = {
    path,
    ...(files.includes('design-contract.md') ? { checklist: 'design-contract.md' } : {}),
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

// Inline Markdown images only. Resolve against this installed bundle, never a URL or a basename.
export function linkedDesignImages(source: string, images: Record<string, string>, documentPath = '') {
  const directory = documentPath.slice(0, documentPath.lastIndexOf('/') + 1)
  const paths = new Set<string>()
  const inline = /!\[[^\]\r\n]{0,256}\]\([ \t]*(?:<([^<>\r\n]{1,768})>|([^\s<>()]{1,768}))[ \t]*\)/g
  for (const match of source.matchAll(inline)) {
    let path: string
    try {
      path = decodeURIComponent(match[1] ?? match[2]).replace(/^\.\//, '')
    } catch {
      continue
    }
    path = directory + path
    if (path.length > 192 || /[:\\?#\x00-\x1f]/.test(path)) continue
    if (path.split('/').some(part => !part || part === '.' || part === '..')) continue
    if (Object.hasOwn(images, path)) paths.add(path)
    if (paths.size === 6) break
  }
  return [...paths]
}
