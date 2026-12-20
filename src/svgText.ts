import type { Editor } from 'tldraw'

const SVG = 'http://www.w3.org/2000/svg'

function displayText(word: string, transform: string) {
  switch (transform) {
    case 'uppercase': return word.toUpperCase()
    case 'lowercase': return word.toLowerCase()
    case 'capitalize': return word.replace(/\p{L}/u, (letter) => letter.toUpperCase())
    default: return word
  }
}

// Work on the finished download so tldraw still handles trimming, embedded fonts
// and bitmap rendering. Inkscape does not render HTML in a foreignObject.
export async function portableSvgText(editor: Editor, blob: Blob): Promise<Blob> {
  const source = await blob.text()
  if (!source.includes('ca-text__box')) return blob
  const doc = new DOMParser().parseFromString(source, 'image/svg+xml')
  const metrics = document.createElement('canvas').getContext('2d')
  if (!metrics) return blob
  let count = 0
  for (const foreign of doc.querySelectorAll<SVGForeignObjectElement>('foreignObject.tl-shape-foreign-object')) {
    const layer = foreign.querySelector<HTMLElement>(':scope > [data-shape-type="ca-text"]')
    const box = layer?.querySelector<HTMLElement>('.ca-text__box')
    // RichView has child elements and inline marks. Never flatten those to plain text.
    if (!layer || !box || box.childElementCount || !box.textContent) continue
    const css = box.style
    const size = parseFloat(css.fontSize)
    const width = parseFloat(layer.style.width)
    if (!(size > 0 && width > 0) || !layer.style.transform.startsWith('matrix(')) continue
    const clip = layer.style.clipPath
    if (clip && clip !== 'none' && !clip.startsWith('polygon(')) continue
    const spans = editor.textMeasure.measureTextSpans(box.textContent, {
      fontSize: size, fontFamily: css.fontFamily, fontWeight: css.fontWeight, fontStyle: 'normal',
      width, height: 0, padding: 0, overflow: 'wrap', lineHeight: parseFloat(css.lineHeight),
      textAlign: css.textAlign === 'center' ? 'middle' : css.textAlign === 'right' ? 'end' : 'start',
      otherStyles: { 'letter-spacing': css.letterSpacing, 'white-space': css.whiteSpace,
        'line-height': css.lineHeight, 'text-transform': css.textTransform, width: css.width },
    })
    if (!spans.length) continue
    const group = doc.createElementNS(SVG, 'g')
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
    metrics.font = `${css.fontWeight} ${css.fontSize} ${css.fontFamily}`
    // tldraw gives us the top of each browser range. SVG expects the baseline.
    const ascent = metrics.measureText('Mg').fontBoundingBoxAscent ?? size
    let line: SVGTSpanElement | undefined
    let top = -Infinity
    for (const span of spans) {
      if (!line || span.box.y !== top) {
        line = doc.createElementNS(SVG, 'tspan')
        top = span.box.y
        line.setAttribute('x', String(span.box.x))
        line.setAttribute('y', String(top + ascent))
        text.append(line)
      }
      const value = span.text.replaceAll('\n', '')
      line.append(displayText(value, css.textTransform))
    }
    group.append(text)
    foreign.replaceWith(group)
    count++
  }
  return count ? new Blob([new XMLSerializer().serializeToString(doc)], { type: blob.type }) : blob
}
