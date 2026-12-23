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

function anchorLink(node: DefaultTreeAdapterTypes.Element) {
  if (node.attrs.some(({ name, value }) => name === 'download' || name === 'onclick'
    || (name === 'target' && value.toLowerCase() !== '_self'))) return
  // SVG 2 href wins over the legacy xlink:href regardless of attribute order.
  return node.attrs.find(attr => attr.name === 'href' && !attr.namespace)
    ?? (node.namespaceURI === html.NS.SVG
      ? node.attrs.find(attr => attr.name === 'href' && attr.namespace === html.NS.XLINK) : undefined)
}

// Check the authored fallback, without executing scripts or treating template contents as live.
export function checkPageNavigation(source: string): number {
  const pending: DefaultTreeAdapterTypes.Node[] = [parse(source)]
  const ids = new Map<string, number>()
  const targets: string[] = []
  const viewports: string[] = []
  for (let node = pending.pop(); node; node = pending.pop()) {
    if ('childNodes' in node) {
      for (let i = node.childNodes.length - 1; i >= 0; i--) pending.push(node.childNodes[i])
    }
    if (!('tagName' in node)) continue
    const { attrs } = node
    const attr = (key: string) => attrs.find(a => !a.namespace && a.name === key)?.value
    const id = attr('id')
    if (id) ids.set(id, (ids.get(id) ?? 0) + 1)
    if (node.namespaceURI === html.NS.HTML) {
      if (node.tagName === 'base') throw new Error('Remove base for same-page preview navigation')
      if (node.tagName === 'meta' && node.parentNode?.nodeName === 'head' && attr('name')?.toLowerCase() === 'viewport') {
        viewports.push(attr('content') ?? '')
      }
    }
    if (node.tagName !== 'a' || attr('data-nav') === undefined
      || (node.namespaceURI !== html.NS.HTML && node.namespaceURI !== html.NS.SVG)) continue
    const href = anchorLink(node)?.value.trim()
    const index = targets.length + 1
    if (!href?.startsWith('#') || href.length === 1) {
      throw new Error(`Use a local href="#id" on a[data-nav] link ${index} without onclick, download or other targets`)
    }
    try {
      targets.push(decodeURIComponent(href.slice(1)))
    } catch {
      throw new Error(`Invalid fragment encoding on a[data-nav] link ${index}`)
    }
  }
  const widths = viewports[0]?.split(',').filter(field => /^\s*width\s*=/i.test(field))
  if (viewports.length !== 1 || widths?.length !== 1 || !/^\s*width\s*=\s*device-width\s*$/i.test(widths[0])) {
    throw new Error('Use one viewport meta in head with width=device-width')
  }
  if (!targets.length) throw new Error('Mark same-page links with a[data-nav] and href="#id"')
  for (const [i, target] of targets.entries()) {
    if (ids.get(target) !== 1) throw new Error(`Expected exactly one target id for a[data-nav] link ${i + 1}`)
  }
  return targets.length
}

function embeddedHtml(source: string) {
  const pending: { node: DefaultTreeAdapterTypes.Node; inTemplate: boolean }[] = [
    { node: parse(source, { sourceCodeLocationInfo: true }), inTemplate: false },
  ]
  const replacements: { start: number; end: number; attribute: string }[] = []

  for (let item = pending.pop(); item; item = pending.pop()) {
    const { node, inTemplate } = item
    if ('childNodes' in node) for (const child of node.childNodes) pending.push({ node: child, inTemplate })
    // Template links become live when cloned into the page. The fragment is
    // separate from childNodes, and its inert <base> cannot set the page URL.
    if ('content' in node) pending.push({ node: node.content, inTemplate: true })
    if (!('tagName' in node)) continue
    const isHtml = node.namespaceURI === html.NS.HTML
    const isSvg = node.namespaceURI === html.NS.SVG
    if (!inTemplate && isHtml && node.tagName === 'base') return source
    const anchor = (isHtml || isSvg) && node.tagName === 'a'
    if (!anchor && !(isHtml && node.tagName === 'area')) continue
    const link = anchorLink(node)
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
