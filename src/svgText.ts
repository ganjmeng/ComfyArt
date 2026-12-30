import type { Editor } from 'tldraw'
import { labelSvgObject } from './svgName'

const SVG = 'http://www.w3.org/2000/svg'

function appendRun(
  text: SVGTextElement, metrics: CanvasRenderingContext2D, css: CSSStyleDeclaration,
  spans: ReturnType<Editor['textMeasure']['measureTextSpans']>, dx = 0, dy = 0,
  marks?: CSSStyleDeclaration,
) {
  metrics.font = `${css.fontStyle || 'normal'} ${css.fontWeight} ${css.fontSize} ${css.fontFamily}`
  // tldraw gives us the top of each browser range. SVG expects the baseline.
  const ascent = metrics.measureText('Mg').fontBoundingBoxAscent ?? parseFloat(css.fontSize)
  let line: SVGTSpanElement | undefined
  let top = -Infinity
  for (const span of spans) {
    if (!line || span.box.y !== top) {
      line = text.ownerDocument.createElementNS(SVG, 'tspan')
      top = span.box.y
      line.setAttribute('x', String(dx + span.box.x))
      line.setAttribute('y', String(dy + top + ascent))
      if (marks) {
        line.setAttribute('fill', css.color)
        line.style.fontFamily = css.fontFamily
        line.style.fontSize = css.fontSize
        line.style.fontWeight = css.fontWeight
        line.style.fontStyle = css.fontStyle
        line.style.textDecoration = marks.textDecoration
      }
      text.append(line)
    }
    line.append(span.text.replaceAll('\n', ''))
  }
}

// Lay out all RichView runs together so mixed sizes share a baseline and wrap
// at the same place as on canvas. Never mount markup from the downloaded SVG.
function appendLayoutText(editor: Editor, box: HTMLElement, text: SVGTextElement, metrics: CanvasRenderingContext2D) {
  const layout = document.createElement('div')
  layout.style.cssText = 'position:fixed;top:0;left:0;opacity:0;pointer-events:none'
  layout.setAttribute('aria-hidden', 'true')
  for (const key of ['width', 'font-family', 'font-size', 'font-weight', 'color', 'text-align',
    'line-height', 'letter-spacing', 'text-transform', 'white-space', 'word-break']) {
    layout.style.setProperty(key, box.style.getPropertyValue(key))
  }
  if (!box.childElementCount) {
    const run = document.createElement('span')
    run.textContent = box.textContent
    layout.append(run)
  } else for (const block of box.childNodes) {
    if (!(block instanceof HTMLDivElement)) return false
    const paragraph = document.createElement('div')
    layout.append(paragraph)
    for (const child of block.childNodes) {
      if (child instanceof HTMLBRElement) paragraph.append(document.createElement('br'))
      else if (child.textContent === '\u200b' && child.nodeType === Node.TEXT_NODE) paragraph.append(child.textContent)
      else if (child instanceof HTMLSpanElement && !child.childElementCount) {
        const run = document.createElement('span')
        for (const key of ['font-family', 'font-size', 'font-weight', 'font-style', 'color', 'text-decoration']) {
          run.style.setProperty(key, child.style.getPropertyValue(key))
        }
        run.textContent = child.textContent
        paragraph.append(run)
      } else return false
    }
  }

  document.body.append(layout)
  try {
    const runs = Array.from(layout.querySelectorAll('span'))
    if (layout.style.textTransform && layout.style.textTransform !== 'none') {
      // Resolve casing in context, before measuring wraps or splitting on marks.
      // Read all runs before any edit. Casing may even change the character count.
      const displayed = runs.map(run => run.innerText)
      layout.style.textTransform = 'none'
      runs.forEach((run, i) => { run.textContent = displayed[i] })
    }
    const origin = layout.getBoundingClientRect()
    for (const run of runs) {
      const rect = run.getBoundingClientRect()
      const { spans } = editor.textMeasure.measureElementTextNodeSpans(run)
      appendRun(text, metrics, getComputedStyle(run), spans, rect.left - origin.left, rect.top - origin.top, run.style)
    }
    return text.childElementCount > 0
  } finally {
    layout.remove()
  }
}

// Some renderers only show italics when the font ships an italic face.
// Use an explicit shear only if it reproduces the browser's glyphs exactly.
// Keep native italics on other engines, genuine faces and ambiguous matches.
const shear = 0.25
function syntheticItalic(ctx: CanvasRenderingContext2D, line: SVGTSpanElement) {
  const value = line.textContent?.trim() || ''
  if (!value || line.style.fontStyle !== 'italic') return false
  const font = `${line.style.fontWeight} 48px ${line.style.fontFamily}`
  ctx.font = font
  const width = Math.ceil(ctx.measureText(value).width) + 48
  if (width > 4096) return false
  if (ctx.canvas.width < width) ctx.canvas.width = width
  function mask(italic: boolean) {
    ctx.clearRect(0, 0, width, 96)
    ctx.save()
    ctx.font = italic ? 'italic ' + font : font
    ctx.translate(24, 64)
    if (!italic) ctx.transform(1, 0, -shear, 1, 0, 0)
    try {
      ctx.fillText(value, 0, 0)
    } finally {
      ctx.restore()
    }
    return ctx.getImageData(0, 0, width, 96).data
  }
  try {
    const italic = mask(true)
    const tilted = mask(false)
    return italic.some(Boolean) && italic.every((v, i) => v === tilted[i])
  } catch {
    // Browsers can disable canvas readback. Leave the font style intact.
    return false
  }
}

// Inkscape needs the transform on <text>, not on <tspan>. Keep each
// affected line anchored at its own baseline and preserve reading order.
function appendEditableText(group: SVGGElement, text: SVGTextElement, ctx: CanvasRenderingContext2D) {
  let block = text.cloneNode(false) as SVGTextElement
  for (const line of Array.from(text.children) as SVGTSpanElement[]) {
    if (!syntheticItalic(ctx, line)) {
      block.append(line)
      continue
    }
    if (block.childElementCount) group.append(block)
    const slanted = text.cloneNode(false) as SVGTextElement
    const baseline = Number(line.getAttribute('y'))
    slanted.setAttribute('transform', `matrix(1 0 ${-shear} 1 ${baseline * shear} 0)`)
    line.style.fontStyle = 'normal'
    slanted.append(line)
    group.append(slanted)
    block = text.cloneNode(false) as SVGTextElement
  }
  if (block.childElementCount) group.append(block)
}

// Work on the finished download so tldraw still handles trimming, embedded fonts
// and bitmap rendering. Inkscape does not render HTML in a foreignObject.
export async function portableSvgText(editor: Editor, blob: Blob): Promise<Blob> {
  const source = await blob.text()
  if (!source.includes('ca-text__box')) return blob
  const doc = new DOMParser().parseFromString(source, 'image/svg+xml')
  const metrics = document.createElement('canvas').getContext('2d', { willReadFrequently: true })
  if (!metrics) return blob
  let count = 0
  for (const foreign of doc.querySelectorAll<SVGForeignObjectElement>('foreignObject.tl-shape-foreign-object')) {
    const layer = foreign.querySelector<HTMLElement>(':scope > [data-shape-type="ca-text"]')
    const box = layer?.querySelector<HTMLElement>('.ca-text__box')
    if (!layer || !box?.textContent) continue
    const css = box.style
    const size = parseFloat(css.fontSize)
    const width = parseFloat(layer.style.width)
    if (!(size > 0 && width > 0) || !layer.style.transform.startsWith('matrix(')) continue
    const clip = layer.style.clipPath
    if (clip && clip !== 'none' && !clip.startsWith('polygon(')) continue
    const needsLayout = box.childElementCount || (css.textTransform && css.textTransform !== 'none')
    const spans = needsLayout ? null : editor.textMeasure.measureTextSpans(box.textContent, {
      fontSize: size, fontFamily: css.fontFamily, fontWeight: css.fontWeight, fontStyle: 'normal',
      width, height: 0, padding: 0, overflow: 'wrap', lineHeight: parseFloat(css.lineHeight),
      textAlign: css.textAlign === 'center' ? 'middle' : css.textAlign === 'right' ? 'end' : 'start',
      otherStyles: { 'letter-spacing': css.letterSpacing, 'white-space': css.whiteSpace,
        'line-height': css.lineHeight, 'text-transform': css.textTransform, width: css.width },
    })
    if (spans && !spans.length) continue
    const group = doc.createElementNS(SVG, 'g')
    // Keep the name on the selectable object, even when rich runs split into multiple text nodes.
    const name = box.getAttribute('data-ca-svg-name')
    if (name) {
      labelSvgObject(group, name)
      const title = doc.createElementNS(SVG, 'title')
      title.textContent = name
      group.append(title)
    }
    const origin = `translate(${foreign.getAttribute('x') || 0} ${foreign.getAttribute('y') || 0})`
    group.setAttribute('transform', `${origin} ${layer.style.transform}`)
    group.setAttribute('opacity', layer.style.opacity || '1')
    if (clip.startsWith('polygon(')) {
      const mask = doc.createElementNS(SVG, 'clipPath')
      mask.id = 'ca-label-' + count
      while (doc.getElementById(mask.id)) mask.id += '-'
      const polygon = doc.createElementNS(SVG, 'polygon')
      polygon.setAttribute('points', clip.slice(8, -1).replaceAll('px', ''))
      mask.append(polygon)
      group.append(mask)
      group.setAttribute('clip-path', `url(#${mask.id})`)
    }
    const text = doc.createElementNS(SVG, 'text')
    text.setAttributeNS('http://www.w3.org/XML/1998/namespace', 'xml:space', 'preserve')
    text.setAttribute('fill', css.color)
    text.style.fontFamily = css.fontFamily
    text.style.fontWeight = css.fontWeight
    text.style.fontSize = css.fontSize
    text.style.letterSpacing = css.letterSpacing
    text.style.textDecoration = css.textDecoration
    if (parseFloat(css.webkitTextStrokeWidth)) {
      text.style.stroke = css.webkitTextStrokeColor
      text.style.strokeWidth = css.webkitTextStrokeWidth
      text.style.paintOrder = 'stroke fill'
    }
    if (spans) appendRun(text, metrics, css, spans)
    else if (!appendLayoutText(editor, box, text, metrics)) continue
    if (spans) group.append(text)
    else appendEditableText(group, text, metrics)
    foreign.replaceWith(group)
    count++
  }
  return count ? new Blob([new XMLSerializer().serializeToString(doc)], { type: blob.type }) : blob
}
