import { strFromU8, strToU8, unzipSync, zipSync } from 'fflate'
import PptxGenJS from 'pptxgenjs'
import { getColorValue, renderPlaintextFromRichText, type Box, type Editor, type TLFrameShape, type TLImageShape, type TLNoteShape, type TLShape, type TLShapeId } from 'tldraw'

import { artboardContentRevision, watchArtboardExport } from './artboardRevision'
import { canvasBlob } from './canvasBlob'
import { cssFamily, pptxFontFace, withFontFallback } from './fontName'
import { t } from './i18n'
import { inlinePixels } from './inlineFontSize'
import { alphaOf } from './palette'
import { download } from './psd'
import type { RichDoc } from './richText'
import { artboardStyle, exportImage } from './shapes/ArtboardShape'
import { TEXT, type TextShape } from './shapes/TextShape'
import { VECTOR, type VectorShape } from './shapes/VectorShape'

const SLIDE_W = 13.333
const PT_PER_IN = 72
const CONTAINERS = ['frame', 'group']

type Slide = ReturnType<PptxGenJS['addSlide']>
interface Place { x: number; y: number; w: number; h: number }

function slidesOf(editor: Editor, ids: TLShapeId[]): TLShapeId[][] {
  const frames = ids.filter((id) => editor.getShape(id)?.type === 'frame')
  if (!frames.length) return [ids]
  return frames.sort((a, b) => {
    const [p, q] = [pageBounds(editor, a), pageBounds(editor, b)]
    return p.y - q.y || p.x - q.x
  }).map((id) => [id])
}

function leaves(editor: Editor, ids: TLShapeId[]): TLShape[] {
  const out: TLShape[] = []
  const walk = (id: TLShapeId) => {
    const s = editor.getShape(id)
    if (!s || s.meta.hidden || s.opacity === 0) return
    if (CONTAINERS.includes(s.type)) editor.getSortedChildIdsForParent(id).forEach(walk)
    else out.push(s)
  }
  ids.forEach(walk)
  return out
}

const changedArtboard = () => new Error(`${t('common.artboard')} · ${t('compose.changes')} · ${t('chatMessage.retry')}`)

function pageBounds(editor: Editor, id: TLShapeId) {
  const bounds = editor.getShapePageBounds(id)
  if (!bounds) throw changedArtboard()
  return bounds
}

function boundsOf(editor: Editor, ids: TLShapeId[]) {
  const b = ids.map((id) => pageBounds(editor, id))
  const [x, y] = [Math.min(...b.map((r) => r.x)), Math.min(...b.map((r) => r.y))]
  return { x, y, w: Math.max(...b.map((r) => r.maxX)) - x, h: Math.max(...b.map((r) => r.maxY)) - y }
}

const unreadableImage = () => new Error(`${t('common.image')} · ${t('skillsImport.error.unreadable')}`)

const dataUrl = (blob: Blob) => new Promise<string>((resolve, reject) => {
  const r = new FileReader()
  r.onerror = r.onabort = () => reject(unreadableImage())
  r.onload = () => resolve(String(r.result))
  r.readAsDataURL(blob)
})

// The response MIME may be missing or belong to a different format. It
// also determines the package media extension, so correct it before decode.
async function slideImageType(blob: Blob) {
  const bytes = await blob.slice(0, 64).arrayBuffer()
  const header = String.fromCharCode(...new Uint8Array(bytes))
  if (header.startsWith('\x89PNG\r\n\x1a\n')) return 'image/png'
  if (header.startsWith('\xff\xd8\xff')) return 'image/jpeg'
  if (/^GIF8[79]a/.test(header)) return 'image/gif'
  if (header.startsWith('RIFF') && header.slice(8, 12) === 'WEBP') return 'image/webp'
  if (header.slice(4, 8) === 'ftyp') {
    const end = new DataView(bytes).getUint32(0)
    for (let i = 8; i + 4 <= Math.min(header.length, end); i += 4) {
      if (i !== 12 && ['avif', 'avis'].includes(header.slice(i, i + 4))) return 'image/avif'
    }
  }
  return blob.type
}

// Only IFD0 describes the full photo. Skip unrelated segments (including
// XMP) and never interpret a thumbnail or compressed scan as orientation.
async function needsJpegOrientation(blob: Blob) {
  let start = 0
  const read = (from: number) => blob.slice(from, from + 128 * 1024).arrayBuffer().then(b => new DataView(b))
  let view = await read(0)
  if (view.byteLength < 4 || view.getUint16(0) !== 0xffd8) return false
  let pos = 2
  while (pos < blob.size) {
    // A segment is at most 65535 bytes plus its marker.
    if (pos + 65537 > start + view.byteLength && start + view.byteLength < blob.size) {
      start = pos
      view = await read(start)
    }
    const at = pos - start
    if (at + 4 > view.byteLength || view.getUint8(at) !== 0xff) break
    const marker = view.getUint8(at + 1)
    if (marker === 0xff) { pos++; continue }
    if (marker === 0xda || marker === 0xd9) break
    const length = view.getUint16(at + 2)
    const end = at + 2 + length
    if (length < 2 || end > view.byteLength) break
    pos = start + end
    if (marker !== 0xe1 || length < 18 || view.getUint32(at + 4) !== 0x45786966 || view.getUint16(at + 8)) continue
    const tiff = at + 10
    const order = view.getUint16(tiff)
    const little = order === 0x4949
    if ((!little && order !== 0x4d4d) || view.getUint16(tiff + 2, little) !== 42) continue
    const dir = tiff + view.getUint32(tiff + 4, little)
    if (dir < tiff + 8 || dir + 2 > end) continue
    const count = view.getUint16(dir, little)
    if (dir + 2 + count * 12 > end) continue
    for (let i = 0; i < count; i++) {
      const entry = dir + 2 + i * 12
      if (view.getUint16(entry, little) !== 0x0112 || view.getUint16(entry + 2, little) !== 3
          || view.getUint32(entry + 4, little) !== 1) continue
      const orientation = view.getUint16(entry + 8, little)
      return orientation >= 2 && orientation <= 8
    }
  }
  return false
}

// A login page or an expired asset can return 200. Verify the exact data
// that will be embedded, without fetching the URL a second time.
async function originalImage(src: string) {
  try {
    const response = await fetch(src)
    if (!response.ok) throw new Error()
    const blob = await response.blob()
    if (!blob.size) throw new Error()
    const type = await slideImageType(blob)
    const data = await dataUrl(type === blob.type ? blob : blob.slice(0, blob.size, type))
    const image = new Image()
    image.src = data
    await image.decode()
    // Impress can drop AVIF or ignore EXIF. The browser already applies
    // orientation, so capture its pixels once, keeping a separate picture.
    if (type === 'image/avif' || (type === 'image/jpeg' && await needsJpegOrientation(blob))) {
      const canvas = document.createElement('canvas')
      canvas.width = image.naturalWidth
      canvas.height = image.naturalHeight
      const ctx = canvas.getContext('2d')
      if (!ctx || !canvas.width || !canvas.height) throw new Error()
      ctx.drawImage(image, 0, 0)
      return await dataUrl(await canvasBlob(canvas))
    }
    return data
  } catch {
    throw unreadableImage()
  }
}

const hex = (color: string) => color.replace('#', '').slice(0, 6).toUpperCase()
const expandHex = (color: string) => /^#[\da-f]{3,4}$/i.test(color) ? '#' + color.slice(1).replace(/./g, '$&$&') : color

// CSS Color 4 HSL to sRGB. OOXML requires six hex digits even when the
// browser can paint the original functional color directly.
function hslInk(value: string) {
  const match = /^hsla?\(([^()]+)\)$/i.exec(value)
  if (!match) return
  const body = match[1].trim()
  const [channels, alpha, extra] = body.split('/')
  const legacy = channels.includes(',')
  const parts = legacy ? channels.split(',').map(v => v.trim()) : channels.trim().split(/\s+/)
  if (alpha !== undefined) {
    if (extra !== undefined || legacy || parts.length !== 3) return
    parts.push(alpha.trim())
  } else if (!legacy && parts.length !== 3) return
  const hue = /^([+-]?\d*\.?\d+)(deg|grad|rad|turn)?$/i.exec(parts[0])
  if (!hue || parts.length < 3 || parts.length > 4 ||
    !parts.slice(1, 3).every(v => /^[+-]?\d*\.?\d+%$/.test(v)) ||
    (parts.length === 4 && !/^[+-]?\d*\.?\d+%?$/.test(parts[3]))) return
  const unit = hue[2]?.toLowerCase()
  const degrees = Number(hue[1]) * (unit === 'turn' ? 360 : unit === 'grad' ? 0.9 : unit === 'rad' ? 180 / Math.PI : 1)
  if (!Number.isFinite(degrees)) return
  const fraction = (v: string) => Math.max(0, Math.min(1, parseFloat(v) / (v.endsWith('%') ? 100 : 1)))
  const lightness = fraction(parts[2])
  const a = fraction(parts[1]) * Math.min(lightness, 1 - lightness)
  const digits = [0, 8, 4].map(n => {
    const k = (n + (degrees % 360) / 30 + 12) % 12
    const channel = lightness - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))
    return Math.round(channel * 255).toString(16).padStart(2, '0')
  })
  return { color: digits.join('').toUpperCase(), alpha: parts[3] ? fraction(parts[3]) : 1 }
}

// Use the same ink for text, native shapes and the board behind them.
// Keep the decimal alpha until the layer and ancestor opacity are applied.
function slideColor(value: string, opacity = 1) {
  let color = value.trim()
  if (color.toLowerCase() === 'transparent') color = '#00000000'
  const hsl = hslInk(color)
  if (hsl) return { color: hsl.color, transparency: (1 - hsl.alpha * opacity) * 100 }
  color = expandHex(color)

  const rgb = /^rgba?\(([^()]+)\)$/i.exec(color)
  if (rgb) {
    const parts = rgb[1].trim().split(/\s*[,/]\s*|\s+/)
    if ((parts.length === 3 || parts.length === 4) && parts.every((v) => /^\d*\.?\d+%?$/.test(v))) {
      const channel = (v: string, max: number) => Math.min(1, parseFloat(v) / (v.endsWith('%') ? 100 : max))
      const digits = parts.slice(0, 3).map((v) => Math.round(channel(v, 255) * 255).toString(16).padStart(2, '0'))
      color = '#' + digits.join('')
      if (parts[3]) opacity *= channel(parts[3], 1)
    }
  }
  return { color: hex(color), transparency: (1 - alphaOf(color) * opacity) * 100 }
}

// pptxgenjs 4 writes fontFace directly into a double-quoted XML attribute.
const slideFont = (font: string) => pptxFontFace(font)
  .replace(/&/g, '&amp;').replace(/"/g, '&quot;').replace(/</g, '&lt;').replace(/>/g, '&gt;')

// Canvas decorations apply to the whole layer, including styled spans.
// Write each run explicitly so a mark on one price cannot affect its neighbour.
function decorations(layer: string, marks: RichDoc['marks'] = []) {
  return {
    ...(layer === 'line-through' || marks.some(m => m.type === 'strike') ? { strike: true } : {}),
    ...(layer === 'underline' || marks.some(m => m.type === 'underline') ? { underline: { style: 'sng' as const } } : {}),
  }
}

// The canvas applies text-transform across inline styles. Export the visible
// spelling without flattening the runs or changing the source document.
function displayRuns(parts: string[], transform: string): string[] {
  if (transform === 'uppercase') return parts.map(part => part.toUpperCase())
  if (transform === 'lowercase') {
    // Greek final sigma depends on neighbours. Use each lowered run's length
    // for the split because e.g. dotted capital I expands to two code points.
    const lower = parts.join('').toLowerCase()
    let start = 0
    return parts.map(part => {
      const end = start + part.toLowerCase().length
      const text = lower.slice(start, end)
      start = end
      return text
    })
  }
  if (transform !== 'capitalize') return parts
  const starts = new Set<number>()
  for (const word of new Intl.Segmenter(undefined, { granularity: 'word' }).segment(parts.join(''))) {
    if (word.isWordLike) starts.add(word.index)
  }
  let offset = 0
  return parts.map(part => {
    const text = part.replace(/\p{Ll}/gu, (c, i) => starts.has(offset + i) ? c.toUpperCase() : c)
    offset += part.length
    return text
  })
}

function textRuns(doc: RichDoc, k: number, p: TextShape['props'], opacity: number): PptxGenJS.TextProps[] | null {
  const { color: baseColor, decoration, transform } = p
  const paragraphs = doc.content ?? []
  let needsCanvas = false
  const runs = paragraphs.flatMap((para, i) => {
    // Tiptap serializes empty paragraphs with either no content or an empty array.
    const nodes: RichDoc[] = para.content?.length ? para.content : [{ type: 'text', text: '' }]
    const text = displayRuns(nodes.map(n => n.type === 'hardBreak' ? '\n' : n.text ?? ''), transform)
    return nodes.map((n, j) => {
      const style = n.marks?.find((m) => m.type === 'textStyle')?.attrs ?? {}
      const color = style.color || baseColor
      const size = style.fontSize ? inlinePixels(style.fontSize, p.size, true) : undefined
      if (size !== undefined && (!Number.isFinite(size) || size <= 0)) needsCanvas = true
      return {
        text: text[j],
        options: {
          ...slideColor(color, opacity),
          ...(style.fontFamily?.trim() ? { fontFace: slideFont(style.fontFamily) } : {}),
          ...(size ? { fontSize: size * k * PT_PER_IN } : {}),
          ...(n.marks?.some((m) => m.type === 'bold') ? { bold: true } : {}),
          ...(n.marks?.some((m) => m.type === 'italic') ? { italic: true } : {}),
          ...decorations(decoration, n.marks),
          ...(j === nodes.length - 1 && i < paragraphs.length - 1 ? { breakLine: true } : {}),
        },
      }
    })
  })
  return needsCanvas ? null : runs
}

// #176: pptxgenjs 4.0.1 writes an <a:pPr> before *every run* of a multi-run paragraph (genXmlTextBody fills each run
// with the text box's align/indent/bullet and emits paragraph props per run). OOXML allows one pPr, as the first child of
// <a:p>, so PowerPoint offers a repair. Align is set once on the text box, never per run; after writing we parse each
// slide/layout/master part as XML and drop only the extra pPr children of each a:p. Keep the first.
// Check this workaround and the slide-only hard break handling when upgrading pptxgenjs.
const A_NS = 'http://schemas.openxmlformats.org/drawingml/2006/main'
const PART = /^ppt\/(slides|slideLayouts|slideMasters|notesSlides)\/[^/]+\.xml$/

type VectorPaints = Map<string, { props: VectorShape['props']; opacity: number }>

function nativeRamp(editor: Editor, s: VectorShape, opacity: number) {
  const p = s.props
  if (p.fillType !== 'linear' || !Number.isFinite(p.angle) || !(p.w > 0 && p.h > 0) || p.stops.length < 2) return false
  // Impress centers DrawingML inset pens. Preserve the original gradient bounds.
  // A translucent stroke overlaps the fill. Fading both separately would
  // double-paint their intersection instead of fading the finished object.
  if (p.stroke && p.strokeWidth && (p.strokeAlign === 'inside' || opacity < 1)) return false
  // Impress stretches oblique ramps to the rotated bounding box and
  // ignores a wrapper group's turn on the outside-stroke fill. Only keep
  // axis-aligned page transforms, including composed quarter turns.
  const { a, b } = editor.getShapePageTransform(s)
  if (Math.min(Math.abs(a), Math.abs(b)) > 1e-9) return false
  if (p.stroke && p.strokeWidth && p.strokeAlign === 'outside' && (a < 0 || Math.abs(b) > 1e-9)) return false
  return p.stops.every(stop => stop.offset >= 0 && stop.offset <= 1 && /^#[0-9a-f]{6}([0-9a-f]{2})?$/i.test(expandHex(stop.color)))
}

// SVG paints an outside stroke at twice the width, then covers its inner
// half with the fill. DrawingML has no outside pen. Group the two editable
// passes so their edges and rotation stay aligned, even with a translucent fill.
const P_NS = 'http://schemas.openxmlformats.org/presentationml/2006/main'

function coverStroke(doc: Document, sp: Element, props: Element, nextId: () => number) {
  const p = (name: string) => doc.createElementNS(P_NS, 'p:' + name)
  const a = (name: string) => doc.createElementNS(A_NS, 'a:' + name)
  const group = p('grpSp')
  const nv = group.appendChild(p('nvGrpSpPr'))
  const info = sp.getElementsByTagNameNS(P_NS, 'cNvPr')[0]
  nv.appendChild(info.cloneNode(true))
  nv.appendChild(p('cNvGrpSpPr'))
  nv.appendChild(p('nvPr'))

  const xfrm = props.getElementsByTagNameNS(A_NS, 'xfrm')[0]
  const transform = group.appendChild(p('grpSpPr')).appendChild(xfrm.cloneNode(true) as Element)
  // Keep the same coordinate system inside the group. Rotate only once.
  for (const [tag, child] of [['off', 'chOff'], ['ext', 'chExt']]) {
    const source = xfrm.getElementsByTagNameNS(A_NS, tag)[0]
    const target = transform.appendChild(a(child))
    for (const attr of Array.from(source.attributes)) target.setAttribute(attr.name, attr.value)
  }
  xfrm.removeAttribute('rot')
  const face = sp.cloneNode(true) as Element
  const faceLine = face.getElementsByTagNameNS(A_NS, 'ln')[0]
  const invisible = a('ln')
  invisible.appendChild(a('noFill'))
  faceLine.parentNode!.replaceChild(invisible, faceLine)
  props.replaceChild(a('noFill'), props.getElementsByTagNameNS(A_NS, 'solidFill')[0])
  sp.parentNode!.replaceChild(group, sp)
  const groupId = info.getAttribute('id')
  for (const [part, label] of [[sp, 'Stroke'], [face, 'Fill']] as const) {
    const id = part.getElementsByTagNameNS(P_NS, 'cNvPr')[0]
    id.setAttribute('id', String(nextId()))
    id.setAttribute('name', label + ' ' + groupId)
    group.appendChild(part)
  }
  // Further paint edits belong on the face, never on the stroke underneath.
  return face.getElementsByTagNameNS(P_NS, 'spPr')[0]
}

function applyVectorPaints(doc: Document, paints: VectorPaints) {
  const ns = P_NS
  let lastId = 0
  for (const item of Array.from(doc.getElementsByTagNameNS(ns, 'cNvPr'))) {
    lastId = Math.max(lastId, Number(item.getAttribute('id')))
  }
  const node = (tag: string) => doc.createElementNS(A_NS, 'a:' + tag)
  let changed = false
  for (const sp of Array.from(doc.getElementsByTagNameNS(ns, 'sp'))) {
    const name = sp.getElementsByTagNameNS(ns, 'cNvPr')[0]?.getAttribute('name')
    if (!name) continue
    const entry = paints.get(name)
    if (!entry) continue
    const { props: paint, opacity } = entry
    let props = sp.getElementsByTagNameNS(ns, 'spPr')[0]
    if (paint.stroke && paint.strokeWidth) {
      if (paint.strokeAlign === 'inside') props.getElementsByTagNameNS(A_NS, 'ln')[0].setAttribute('algn', 'in')
      else if (paint.strokeAlign === 'outside') props = coverStroke(doc, sp, props, () => ++lastId)
      changed = true
    }
    if (paint.fillType === 'solid') continue
    const solid = props.getElementsByTagNameNS(A_NS, 'solidFill')[0]
    const fill = node('gradFill')
    fill.setAttribute('rotWithShape', '1')
    const list = fill.appendChild(node('gsLst'))
    // SVG uses unit-box coordinates. DrawingML uses a physical normal
    // spanning the entire rectangle, including the corners beyond SVG's stops.
    const radians = paint.angle % 360 * Math.PI / 180
    const x = Math.cos(radians), y = Math.sin(radians)
    const span = Math.abs(x) + Math.abs(y)
    const degrees = Math.atan2(y / paint.h, x / paint.w) * 180 / Math.PI
    for (const { color, offset } of [...paint.stops].sort((a, b) => a.offset - b.offset)) {
      const stop = list.appendChild(node('gs'))
      stop.setAttribute('pos', String(Math.round((0.5 + (offset - 0.5) / span) * 100000)))
      const rgb = stop.appendChild(node('srgbClr'))
      const expanded = expandHex(color)
      rgb.setAttribute('val', hex(expanded))
      rgb.appendChild(node('alpha')).setAttribute('val', String(Math.round(alphaOf(expanded) * opacity * 100000)))
    }
    const line = fill.appendChild(node('lin'))
    line.setAttribute('ang', String(Math.round((degrees + 360) * 60000) % 21600000))
    line.setAttribute('scaled', '0')
    props.replaceChild(fill, solid)
    changed = true
  }
  return changed
}

export function dropExtraParagraphProps(xml: string, paints?: VectorPaints, slide = false): string | null {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  let changed = paints?.size ? applyVectorPaints(doc, paints) : false
  // PptxGenJS 4 leaves a standalone rich hardBreak inside a:t. Use a:br
  // within the same paragraph, retaining the break's own character style.
  if (slide) {
    for (const run of Array.from(doc.getElementsByTagNameNS(A_NS, 'r'))) {
      if (run.getElementsByTagNameNS(A_NS, 't')[0]?.textContent !== '\n') continue
      const br = doc.createElementNS(A_NS, 'a:br')
      const style = run.getElementsByTagNameNS(A_NS, 'rPr')[0]
      if (style) br.appendChild(style)
      run.parentNode!.replaceChild(br, run)
      changed = true
    }
  }
  for (const p of Array.from(doc.getElementsByTagNameNS(A_NS, 'p'))) {
    const pprs = Array.from(p.childNodes).filter((c) => c.nodeType === 1 && (c as Element).namespaceURI === A_NS && (c as Element).localName === 'pPr')
    for (const extra of pprs.slice(1)) {
      p.removeChild(extra)
      changed = true
    }
  }
  return changed ? new XMLSerializer().serializeToString(doc) : null
}

function finishSlides(data: Uint8Array, paints: VectorPaints) {
  const files = unzipSync(data)
  for (const name of Object.keys(files)) {
    if (!PART.test(name)) continue
    const fixed = dropExtraParagraphProps(strFromU8(files[name]), paints, name.startsWith('ppt/slides/'))
    if (fixed !== null) files[name] = strToU8(fixed)
  }
  return zipSync(files)
}

async function render(editor: Editor, ids: TLShapeId[], scale: number) {
  return dataUrl((await editor.toImage(ids, { format: 'png', scale, background: false })).blob)
}

// Frame masks are convex. Equal bounding boxes alone miss rounded corners.
// A corner on an edge is inside, so flush text and shapes stay editable.
function clipsBounds(mask: { x: number; y: number }[], bounds: Box) {
  return bounds.corners.some(p => {
    let side = 0
    for (let i = 0; i < mask.length; i++) {
      const a = mask[i], b = mask[(i + 1) % mask.length]
      const cross = (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x)
      if (Math.abs(cross) < 1e-7) continue
      if (side && side !== Math.sign(cross)) return true
      side = Math.sign(cross)
    }
    return false
  })
}

// CSS centres the font metrics in each line. With exact point spacing, Impress places
// the first baseline one fifth of an em above the end of the line. Keep the original
// editable box and align its first line using the canvas font, independent of the glyphs.
// Colour and decoration leave the canvas line box unchanged. Use the
// measured layer font only when it also describes every styled run.
function hasMixedMetrics(p: TextShape['props']) {
  const doc = p.rich as RichDoc | null
  for (const paragraph of doc?.content ?? []) {
    for (const node of paragraph.content ?? []) {
      for (const mark of node.marks ?? []) {
        if (mark.type === 'italic' || (mark.type === 'bold' && p.weight !== 700)) return true
        if (mark.type !== 'textStyle') continue
        const { fontFamily, fontSize } = mark.attrs ?? {}
        if (fontFamily && cssFamily(fontFamily) !== cssFamily(p.font)) return true
        // Unit conversion (e.g. 6.35mm to 24px) can leave a fractional rounding error.
        if (fontSize && Math.abs(inlinePixels(fontSize, p.size, true) - p.size) > 1e-6) return true
      }
    }
  }
  return false
}

function lineLayout(p: TextShape['props'], k: number, ctx: CanvasRenderingContext2D | null): PptxGenJS.TextPropsOptions {
  if (!ctx || !(p.line > 0) || hasMixedMetrics(p)) return { margin: 0 }
  const pitch = p.size * p.line
  const points = k * PT_PER_IN
  ctx.save()
  ctx.font = `${p.weight} ${p.size}px ${withFontFallback(cssFamily(p.font))}`
  const { fontBoundingBoxAscent: ascent, fontBoundingBoxDescent: descent } = ctx.measureText('Mg')
  ctx.restore()
  const baseline = (pitch + ascent - descent) / 2
  if (!Number.isFinite(baseline) || ascent + descent <= 0) return { margin: 0 }
  const top = baseline - (pitch - p.size / 5)
  // pptxgenjs 4.0.1 writes the fourth text margin to a:bodyPr/@tIns.
  return { lineSpacing: pitch * points, margin: [0, 0, 0, top * points] }
}

// Page bounds include parent rotations. Native objects rotate around their
// centre in DrawingML, so keep the centre but recover the unrotated size.
// Rendered images already contain that rotation and still use the page bounds.
function nativeBox(editor: Editor, shape: TextShape | TLImageShape | VectorShape, at: Place, k: number) {
  const { a, b } = editor.getShapePageTransform(shape)
  const rotate = (Math.atan2(b, a) * 180 / Math.PI + 360) % 360
  const w = shape.props.w * k, h = shape.props.h * k
  return { x: at.x + (at.w - w) / 2, y: at.y + (at.h - h) / 2, w, h, rotate }
}

async function addObject(editor: Editor, pptx: PptxGenJS, slide: Slide, s: TLShape, at: Place, k: number, scale: number, opacity: number, ctx: CanvasRenderingContext2D | null, paints: VectorPaints) {
  // Vector eligibility below uses the composed page transform.
  if (s.rotation && s.type !== TEXT && s.type !== VECTOR) return slide.addImage({ data: await render(editor, [s.id], scale), ...at })
  if (s.type === 'image' && !(s as TLImageShape).props.crop) {
    const asset = editor.getAsset((s as TLImageShape).props.assetId!)
    if (asset?.props.src) {
      const flip = (s as TLImageShape).props.flipX || (s as TLImageShape).props.flipY
      // Rendered fallbacks already include layer opacity. Only the original asset needs it.
      if (flip) return slide.addImage({ data: await render(editor, [s.id], scale), ...at })
      const data = await originalImage(asset.props.src)
      return slide.addImage({ ...nativeBox(editor, s as TLImageShape, at, k), data, transparency: (1 - opacity) * 100 })
    }
  }
  if (s.type === TEXT) {
    const p = (s as TextShape).props
    // Canvas text uses one outline width for the entire layer, including rich runs.
    const outline = p.stroke && /^#[0-9a-f]{6}$/i.test(p.stroke)
      ? { color: hex(p.stroke), size: Math.max(1, p.size / 24) * k * PT_PER_IN }
      : undefined
    // Impress clips translucent text to its untracked width when spacing is positive.
    const ink = slideColor(p.color, opacity)
    const translucent = ink.transparency > 0
    if ((p.transform === 'capitalize' && !Intl.Segmenter) ||
      (p.stroke && !outline) || (p.letter > 0 && translucent) ||
      ((s.rotation || outline) && (p.transform !== 'none' || p.decoration !== 'none' || translucent))) {
      return slide.addImage({ data: await render(editor, [s.id], scale), ...at })
    }
    const runs = p.rich ? textRuns(p.rich, k, p, opacity) : undefined
    // A translucent price or time can be clipped even on an opaque text layer.
    if (runs === null || (p.letter > 0 && runs?.some(run => run.text?.trim() && (run.options?.transparency ?? 0) > 0))) {
      return slide.addImage({ data: await render(editor, [s.id], scale), ...at })
    }
    return slide.addText(runs ?? displayRuns([p.text], p.transform)[0], {
      ...nativeBox(editor, s as TextShape, at, k),
      fontFace: slideFont(p.font), fontSize: p.size * k * PT_PER_IN,
      ...decorations(p.decoration),
      // Match the canvas's white-space: pre for auto-sized text. A small
      // difference in font metrics should not push the last word onto a new line.
      wrap: !p.autoSize, charSpacing: p.letter * k * PT_PER_IN, outline,
      ...ink,
      bold: p.weight >= 600, align: p.align as 'left' | 'center' | 'right', valign: 'top', fit: 'none', ...lineLayout(p, k, ctx),
    })
  }
  if (s.type === 'note') {
    const n = s as TLNoteShape
    const colors = editor.getCurrentTheme().colors[editor.getColorMode()]
    return slide.addText(renderPlaintextFromRichText(editor, n.props.richText), {
      ...at, fill: { color: hex(getColorValue(colors, n.props.color, 'noteFill')) }, color: hex(getColorValue(colors, n.props.color, 'noteText')),
      fontSize: 22 * n.props.scale * k * PT_PER_IN, align: 'center', valign: 'middle', margin: 8,
    })
  }
  if (s.type === VECTOR) {
    const p = (s as VectorShape).props
    const simple = (p.kind === 'rect' || p.kind === 'ellipse') && p.dash === 'solid' && p.blend === 'normal'
    if (simple && (p.fillType === 'solid' || nativeRamp(editor, s as VectorShape, opacity))) {
      const ramp = p.fillType === 'linear'
      // A gradient changes only the fill. Keep the same geometry as a solid shape.
      const stroke = p.stroke ? p.strokeWidth : 0
      const outside = p.strokeAlign === 'outside'
      const color = ramp ? p.stops[0].color : p.fill
      const fill = color ? slideColor(color, opacity) : undefined
      const aligned = stroke && (p.strokeAlign === 'inside' || (outside && fill && fill.transparency < 100))
      const objectName = ramp || aligned ? (ramp ? 'Gradient ' : 'Outline ') + (paints.size + 1) : undefined
      if (objectName) paints.set(objectName, { props: p, opacity })
      // PptxGenJS expects inches and computes the DrawingML adjustment itself.
      const radius = p.kind === 'rect' ? Math.max(0, Math.min(p.radius, p.w / 2, p.h / 2)) : 0
      const shape = p.kind === 'ellipse' ? pptx.ShapeType.ellipse : radius ? pptx.ShapeType.roundRect : pptx.ShapeType.rect
      return slide.addShape(shape, {
        ...nativeBox(editor, s as VectorShape, at, k),
        ...(objectName ? { objectName } : {}),
        fill: fill ?? { type: 'none' },
        ...(stroke ? { line: { ...slideColor(p.stroke, opacity), width: stroke * (outside ? 2 : 1) * k * PT_PER_IN } } : {}),
        ...(radius ? { rectRadius: radius * k } : {}),
      })
    }
  }
  return slide.addImage({ data: await render(editor, [s.id], scale), ...at })
}

export async function exportPptx(editor: Editor, ids: TLShapeId[], editable: boolean, scale: number, name: string) {
  // All pages belong to the same edit. Watch even the last one before
  // waiting for fonts, image decoding, rasterization or PPTX serialization.
  const watches = new Map<TLShapeId, ReturnType<typeof watchArtboardExport>>()
  try {
    if (!ids.length) throw changedArtboard()
    for (const id of ids) {
      const shape = editor.getShape(id)
      if (!shape) throw changedArtboard()
      if (shape.type === 'frame' && !watches.has(id)) watches.set(id, watchArtboardExport(editor, shape))
    }
    const blob = await buildPptx(editor, slidesOf(editor, ids), editable, scale)
    for (const [id, watch] of watches) {
      const current = editor.getShape(id)
      if (watch.hasChanged() || current?.type !== 'frame' || artboardContentRevision(editor, current) !== watch.revision) {
        throw changedArtboard()
      }
    }
    download(blob, `${name}.pptx`)
  } finally {
    for (const watch of watches.values()) watch.dispose()
  }
}

async function buildPptx(editor: Editor, groups: TLShapeId[][], editable: boolean, scale: number) {
  const ctx = editable && typeof document !== 'undefined' ? document.createElement('canvas').getContext('2d') : null
  if (ctx) await document.fonts?.ready
  const paints: VectorPaints = new Map()
  const first = boundsOf(editor, groups[0])
  const slideH = SLIDE_W * first.h / first.w
  const pptx = new PptxGenJS()
  pptx.defineLayout({ name: 'COMFYART', width: SLIDE_W, height: slideH })
  pptx.layout = 'COMFYART'
  for (const group of groups) {
    const { x: x0, y: y0, w, h } = boundsOf(editor, group)
    const k = Math.min(SLIDE_W / w, slideH / h)
    const [ox, oy] = [(SLIDE_W - w * k) / 2, (slideH - h * k) / 2]
    const place = (b: Box): Place => ({ x: ox + (b.x - x0) * k, y: oy + (b.y - y0) * k, w: b.w * k, h: b.h * k })
    const slide = pptx.addSlide()
    const area = { x: ox, y: oy, w: w * k, h: h * k }
    if (!editable) {
      const { blob } = await exportImage(editor, group, { format: 'png', scale, background: true })
      slide.addImage({ data: await dataUrl(blob), ...area })
      continue
    }
    const frame = group.length === 1 ? editor.getShape(group[0]) : null
    if (frame?.type === 'frame' && !frame.meta.hidden && frame.opacity > 0) {
      slide.background = { color: 'FFFFFF' }
      const { fill, stroke, radius } = artboardStyle(frame as TLFrameShape)
      // Fit the backdrop to this board only. The deck's aspect ratio comes from slide one.
      const background = slideColor(fill || '#FFFFFF')
      if (fill && background.transparency === 0 && !stroke && !radius && ox < 1e-6 && oy < 1e-6) {
        slide.background = { color: background.color }
      } else if (fill || stroke || radius) {
        const r = Math.max(0, Math.min(radius ?? 0, w / 2, h / 2))
        slide.addShape(r ? pptx.ShapeType.roundRect : pptx.ShapeType.rect, {
          ...area,
          fill: background,
          line: stroke ? { ...slideColor(stroke), width: k * PT_PER_IN } : { type: 'none' },
          ...(r ? { rectRadius: r * k } : {}),
        })
      }
    }
    for (const s of leaves(editor, group)) {
      // Check ancestors even when a child was selected directly. Never embed
      // a hidden original or its cropped pixels in the presentation.
      const parents = editor.getShapeAncestors(s.id)
      const opacity = parents.reduce((value, parent) => value * parent.opacity, s.opacity)
      if (!opacity || parents.some(parent => parent.meta.hidden)) continue
      const bounds = editor.getShapePageBounds(s)
      if (!bounds) continue
      const mask = editor.getShapeMask(s)
      if (mask) {
        const visible = editor.getShapeMaskedPageBounds(s)
        if (!visible || visible.w <= 0 || visible.h <= 0) continue
        if (clipsBounds(mask, bounds)) {
          // A slide crop still embeds the original asset. Render only the visible pixels.
          const { blob } = await editor.toImage([s.id], { format: 'png', scale, background: false, bounds: visible, padding: 0 })
          slide.addImage({ data: await dataUrl(blob), ...place(visible) })
          continue
        }
      }
      await addObject(editor, pptx, slide, s, place(bounds), k, scale, opacity, ctx, paints)
    }
  }
  const data = (await pptx.write({ outputType: 'uint8array' })) as Uint8Array
  return new Blob([finishSlides(data, paints) as BlobPart], { type: 'application/vnd.openxmlformats-officedocument.presentationml.presentation' })
}
