import { html, parse, type DefaultTreeAdapterTypes } from 'parse5'
import { useMemo } from 'react'

// A saved Blob loses its MIME headers. Keep an early UTF-8 declaration
// byte-identical, otherwise mark the download only, never the canvas source.
export function htmlDownload(source: string) {
  const type = 'text/html;charset=utf-8'
  if (source.startsWith('\uFEFF') || !/[^\x00-\x7f]/.test(source)) return new Blob([source], { type })

  const prefix = new TextEncoder().encode(source.slice(0, 1024)).subarray(0, 1024)
  const root = parse(new TextDecoder().decode(prefix)).childNodes.find(node => node.nodeName === 'html')
  const head = root && 'childNodes' in root && root.childNodes.find(node => node.nodeName === 'head')
  if (head && 'childNodes' in head) {
    for (const node of head.childNodes) {
      if (!('tagName' in node) || node.tagName !== 'meta') continue
      const charset = node.attrs.find(attr => attr.name === 'charset')
      if (charset) {
        if (/^utf-?8$/i.test(charset.value.trim())) return new Blob([source], { type })
        break
      }
      if (node.attrs.some(attr => attr.name === 'http-equiv' && attr.value.toLowerCase() === 'content-type')) break
    }
  }
  return new Blob(['\uFEFF', source], { type })
}

function embeddedHtml(source: string) {
  const pending: DefaultTreeAdapterTypes.Node[] = [parse(source, { sourceCodeLocationInfo: true })]
  const replacements: { start: number; end: number; attribute: string }[] = []

  for (let node = pending.pop(); node; node = pending.pop()) {
    if ('childNodes' in node) for (const child of node.childNodes) pending.push(child)
    if (!('tagName' in node)) continue
    const isHtml = node.namespaceURI === html.NS.HTML
    const isSvg = node.namespaceURI === html.NS.SVG
    if (isHtml && node.tagName === 'base') return source
    const anchor = (isHtml || isSvg) && node.tagName === 'a'
    if (!anchor && !(isHtml && node.tagName === 'area')) continue
    if (node.attrs.some(({ name, value }) => name === 'download' || name === 'onclick'
      || (name === 'target' && value.toLowerCase() !== '_self'))) continue
    // SVG 2 href wins over the legacy xlink:href regardless of attribute order.
    const link = node.attrs.find(attr => attr.name === 'href' && !attr.namespace)
      ?? (isSvg ? node.attrs.find(attr => attr.name === 'href' && attr.namespace === html.NS.XLINK) : undefined)
    const key = link?.namespace === html.NS.XLINK ? 'xlink:href' : 'href'
    const href = link?.value.replace(/^[ \t\r\n\f]+/, '')
    const location = node.sourceCodeLocation?.attrs?.[key]
    if (!href?.startsWith('#') || !location) continue

    // A srcdoc frame resolves bare fragments against the embedding page. Keep the
    // iframe on its own document and preserve all other bytes of the authored HTML.
    const fragment = href.replaceAll('&', '&amp;').replaceAll('"', '&quot;')
    replacements.push({ start: location.startOffset, end: location.endOffset,
      attribute: `${key}="about:srcdoc${fragment}"` })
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
