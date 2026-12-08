import { html, parse, type DefaultTreeAdapterTypes } from 'parse5'
import { useMemo } from 'react'

function embeddedHtml(source: string) {
  const pending: DefaultTreeAdapterTypes.Node[] = [parse(source, { sourceCodeLocationInfo: true })]
  const replacements: { start: number; end: number; attribute: string }[] = []

  for (let node = pending.pop(); node; node = pending.pop()) {
    if ('childNodes' in node) for (const child of node.childNodes) pending.push(child)
    if (!('tagName' in node) || node.namespaceURI !== html.NS.HTML) continue
    if (node.tagName === 'base') return source
    if (node.tagName !== 'a' && node.tagName !== 'area') continue
    if (node.attrs.some(({ name, value }) => name === 'download' || name === 'onclick'
      || (name === 'target' && value.toLowerCase() !== '_self'))) continue
    const href = node.attrs.find(({ name }) => name === 'href')?.value.replace(/^[ \t\r\n\f]+/, '')
    const location = node.sourceCodeLocation?.attrs?.href
    if (!href?.startsWith('#') || !location) continue

    // A srcdoc frame resolves bare fragments against the embedding page. Keep the
    // iframe on its own document and preserve all other bytes of the authored HTML.
    const fragment = href.replaceAll('&', '&amp;').replaceAll('"', '&quot;')
    replacements.push({ start: location.startOffset, end: location.endOffset,
      attribute: `href="about:srcdoc${fragment}"` })
  }

  if (!replacements.length) return source
  const parts: string[] = []
  let offset = 0
  for (const { start, end, attribute } of replacements.sort((a, b) => a.start - b.start)) {
    if (start < offset) continue
    parts.push(source.slice(offset, start), attribute)
    offset = end
  }
  parts.push(source.slice(offset))
  return parts.join('')
}

export function HtmlEmbedFrame({ source, title, className }: { source: string; title: string; className?: string }) {
  const srcDoc = useMemo(() => embeddedHtml(source), [source])
  return <iframe className={className} title={title} sandbox="allow-scripts" srcDoc={srcDoc} />
}
