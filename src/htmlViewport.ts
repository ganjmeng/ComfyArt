import { html, parse, type DefaultTreeAdapterTypes } from 'parse5'

// Serialize only layout content. Never mount the source, read an existing
// iframe, or navigate to the result. SVG image mode disables script and
// external resource loading, including references inside inline CSS.
const elements = new Set((
  'html head style body main article aside nav header footer section address div span p a strong b em i u s small ' +
  'h1 h2 h3 h4 h5 h6 hgroup figure figcaption img picture button label input textarea select option form fieldset legend ' +
  'table caption thead tbody tfoot tr td th colgroup col ol ul li dl dt dd br hr wbr pre code kbd samp blockquote ' +
  'cite q details summary time abbr sub sup mark del ins bdi bdo ruby rt rp progress meter output'
).split(' '))
const graphics = new Set('svg g path rect circle ellipse line polyline polygon title desc text tspan'.split(' '))
const inlineRaster = /^data:image\/(?:png|jpeg|webp);base64,[a-zA-Z0-9+/]+=*$/i
const escape = (s: string) => s.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')

export async function htmlViewport(source: string, width: number, height: number) {
  if (source.length > 4 * 1024 * 1024) throw new Error('HTML too large for a static preview')
  let budget = 20000
  let omitted = 0
  // SVG image decoders may select picture sources before their viewport is set.
  // Evaluate media conditions against an empty sandbox of the requested size,
  // never against the editor window. No page content enters this frame.
  let probe: HTMLIFrameElement | undefined
  function matches(media: string) {
    if (!probe) {
      probe = document.createElement('iframe')
      probe.sandbox.add('allow-same-origin')
      probe.style.cssText = `position:fixed;visibility:hidden;inset:0;border:0;width:${width}px;height:${height}px`
      document.body.append(probe)
    }
    return probe.contentWindow?.matchMedia(media).matches
  }

  function render(node: DefaultTreeAdapterTypes.Node, depth = 0): string {
    if (--budget < 0 || depth > 100) throw new Error('HTML too complex for a static preview')
    if ('value' in node) return escape(node.value)
    if (!('childNodes' in node)) return ''
    const children = () => node.childNodes.map(child => render(child, depth + 1)).join('')
    if (!('tagName' in node)) return children()
    const tag = node.tagName
    // Accept one embedded candidate only. A comma can also separate external URLs.
    if (tag === 'source' && node.namespaceURI === html.NS.HTML) {
      const parent = node.parentNode
      const candidate = node.attrs.find(a => a.name === 'srcset')?.value.trim()
      if (!parent || !('tagName' in parent) || parent.tagName !== 'picture' || !candidate || !inlineRaster.test(candidate)) {
        omitted++
        return ''
      }
      const media = node.attrs.find(a => a.name === 'media')?.value
      // Keep the element for grid placement and sibling selectors.
      if (media && !matches(media)) return '<source/>'
      const type = node.attrs.find(a => a.name === 'type')?.value
      return '<source srcset="' + candidate + '"' + (type ? ' type="' + escape(type) + '"' : '') + '/>'
    }
    const svg = node.namespaceURI === html.NS.SVG
    if (!(svg ? graphics.has(tag) : node.namespaceURI === html.NS.HTML && elements.has(tag))) {
      if (tag !== 'meta' && tag !== 'title') omitted++
      return ''
    }
    let attrs = tag === 'html' || tag === 'svg' ? ' xmlns="' + node.namespaceURI + '"' : ''
    for (const { name, value, namespace } of node.attrs) {
      if (namespace || !/^[a-zA-Z][\w.-]*$/.test(name) || /^(on|xmlns)/i.test(name)) continue
      if (name === 'src') {
        if (tag !== 'img' || !inlineRaster.test(value)) {
          omitted++
          continue
        }
      } else if (/^(?:srcset|href|action|formaction|poster|background|srcdoc)$/i.test(name)) continue
      attrs += ' ' + name + '="' + escape(value) + '"'
    }
    return '<' + tag + attrs + '>' + children() + '</' + tag + '>'
  }

  let content: string
  try {
    content = render(parse(source))
  } finally {
    probe?.remove()
  }
  // Keep the *intrinsic* viewport intact for media queries and viewport
  // units. The caller caps the raster only after layout.
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">
    <foreignObject width="100%" height="100%">${content}</foreignObject>
    <style>:where(body){min-height:100vh}*{animation:none!important;transition:none!important}</style>
  </svg>`
  const image = new Image()
  image.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg)
  await image.decode()
  return { image, omitted }
}
