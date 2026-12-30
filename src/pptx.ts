import { strFromU8, strToU8, unzipSync, zipSync } from 'fflate'
import PptxGenJS from 'pptxgenjs'
import { getColorValue, renderPlaintextFromRichText, Box, type Editor, type TLImageShape, type TLNoteShape, type TLShape, type TLShapeId } from 'tldraw'

import { canvasBlob } from './canvasBlob'
import { alphaOf } from './palette'
import { download } from './psd'
import type { RichDoc } from './richText'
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
    const [p, q] = [editor.getShapePageBounds(a)!, editor.getShapePageBounds(b)!]
    return p.y - q.y || p.x - q.x
  }).map((id) => [id])
}

function leaves(editor: Editor, ids: TLShapeId[]): TLShape[] {
  const out: TLShape[] = []
  const walk = (id: TLShapeId) => {
    const s = editor.getShape(id)
    if (!s || s.meta.hidden) return
    if (CONTAINERS.includes(s.type)) editor.getSortedChildIdsForParent(id).forEach(walk)
    else out.push(s)
  }
  ids.forEach(walk)
  return out
}

function boundsOf(editor: Editor, ids: TLShapeId[]) {
  const b = ids.map((id) => editor.getShapePageBounds(id)!)
  const [x, y] = [Math.min(...b.map((r) => r.x)), Math.min(...b.map((r) => r.y))]
  return { x, y, w: Math.max(...b.map((r) => r.maxX)) - x, h: Math.max(...b.map((r) => r.maxY)) - y }
}

const dataUrl = (blob: Blob) => new Promise<string>((resolve) => {
  const r = new FileReader()
  r.onload = () => resolve(String(r.result))
  r.readAsDataURL(blob)
})

const hex = (color: string) => color.replace('#', '').slice(0, 6).toUpperCase()
const transparency = (color: string, opacity: number) => (1 - alphaOf(color) * opacity) * 100

function textRuns(doc: RichDoc, k: number, baseColor: string, opacity: number): PptxGenJS.TextProps[] {
  const paragraphs = doc.content ?? []
  return paragraphs.flatMap((para, i) => {
    const nodes = para.content ?? [{ type: 'text', text: '' }]
    return nodes.map((n, j) => {
      const style = n.marks?.find((m) => m.type === 'textStyle')?.attrs ?? {}
      const color = style.color || baseColor
      const size = parseFloat(style.fontSize)
      return {
        text: n.type === 'hardBreak' ? '\n' : n.text ?? '',
        options: {
          color: hex(color), transparency: transparency(color, opacity),
          ...(style.fontFamily ? { fontFace: String(style.fontFamily).replace(/['"]/g, '') } : {}),
          ...(size ? { fontSize: size * k * PT_PER_IN } : {}),
          ...(n.marks?.some((m) => m.type === 'bold') ? { bold: true } : {}),
          ...(n.marks?.some((m) => m.type === 'italic') ? { italic: true } : {}),
          ...(n.marks?.some((m) => m.type === 'underline') ? { underline: { style: 'sng' as const } } : {}),
          ...(j === nodes.length - 1 && i < paragraphs.length - 1 ? { breakLine: true } : {}),
        },
      }
    })
  })
}

// #176: pptxgenjs 4.0.1 writes an <a:pPr> before *every run* of a multi-run paragraph (genXmlTextBody fills each run
// with the text box's align/indent/bullet and emits paragraph props per run). OOXML allows one pPr, as the first child of
// <a:p>, so PowerPoint offers a repair. Align is set once on the text box, never per run; after writing we parse each
// slide/layout/master part as XML and drop only the *extra* pPr children of each <a:p> (the first one stays; runs, rPr
// and everything else are untouched). Parts with no duplicates are left byte-for-byte as written.
// Recheck on any pptxgenjs upgrade: if it stops emitting per-run pPr this becomes a no-op and can be removed.
const A_NS = 'http://schemas.openxmlformats.org/drawingml/2006/main'
const PART = /^ppt\/(slides|slideLayouts|slideMasters|notesSlides)\/[^/]+\.xml$/

export function dropExtraParagraphProps(xml: string): string | null {
  const doc = new DOMParser().parseFromString(xml, 'application/xml')
  let changed = false
  for (const p of Array.from(doc.getElementsByTagNameNS(A_NS, 'p'))) {
    const pprs = Array.from(p.childNodes).filter((c) => c.nodeType === 1 && (c as Element).namespaceURI === A_NS && (c as Element).localName === 'pPr')
    for (const extra of pprs.slice(1)) {
      p.removeChild(extra)
      changed = true
    }
  }
  return changed ? new XMLSerializer().serializeToString(doc) : null
}

// Keep the exact raster payloads (including crop/flip) used in the slide. Batch
// adjacent native leaves, but never paint through an intervening picture.
type CoverLayer = TLShape[] | { blob: Blob; at?: Place; opacity?: number }

async function cover(editor: Editor, bounds: ReturnType<typeof boundsOf>, layers: CoverLayer[]) {
  if (!layers.length || typeof createImageBitmap !== 'function') return
  const scale = Math.min(1, 320 / Math.max(bounds.w, bounds.h))
  const width = Math.max(1, Math.round(bounds.w * scale))
  const height = Math.max(1, Math.round(bounds.h * scale))
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.fillStyle = '#fff'
  ctx.fillRect(0, 0, width, height)

  const sx = width / SLIDE_W
  const sy = height / (SLIDE_W * bounds.h / bounds.w)
  for (const layer of layers) {
    const at = Array.isArray(layer) ? undefined : layer.at
    const dx = at ? at.x * sx : 0
    const dy = at ? at.y * sy : 0
    const dw = at ? at.w * sx : width
    const dh = at ? at.h * sy : height
    if (dx >= width || dy >= height || dx + dw <= 0 || dy + dh <= 0) continue
    let blob: Blob
    if (Array.isArray(layer)) {
      const { x, y, w, h } = bounds
      blob = (await editor.toImage(layer.map(s => s.id), {
        bounds: new Box(x, y, w, h), padding: 0, scale, pixelRatio: 1, background: false, format: 'png',
      })).blob
    } else blob = layer.blob
    // Even an oversized object straddling the slide edge gets a bounded decode.
    const bitmap = await createImageBitmap(blob, {
      resizeWidth: Math.max(1, Math.min(320, Math.round(dw))),
      resizeHeight: Math.max(1, Math.min(320, Math.round(dh))),
      resizeQuality: 'high',
    })
    try {
      ctx.globalAlpha = Array.isArray(layer) ? 1 : layer.opacity ?? 1
      ctx.drawImage(bitmap, dx, dy, dw, dh)
    } finally {
      bitmap.close()
    }
  }
  if (layers.some(layer => Array.isArray(layer) && layer.some(s => editor.getShape(s.id) !== s))) return
  return new Uint8Array(await (await canvasBlob(canvas)).arrayBuffer())
}

function finishPackage(data: Uint8Array, preview?: Uint8Array<ArrayBuffer>) {
  const files = unzipSync(data)
  for (const name of Object.keys(files)) {
    if (!PART.test(name)) continue
    const fixed = dropExtraParagraphProps(strFromU8(files[name]))
    if (fixed !== null) files[name] = strToU8(fixed)
  }
  // PptxGenJS already declares image/png in [Content_Types].xml.
  const path = 'docProps/thumbnail.png'
  if (preview && !files[path]) {
    const root = '_rels/.rels'
    const doc = new DOMParser().parseFromString(strFromU8(files[root]), 'application/xml')
    const rels = doc.documentElement
    const type = 'http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail'
    if (!Array.from(rels.children).some(r => r.getAttribute('Type') === type || r.getAttribute('Id') === 'rIdCover')) {
      const rel = doc.createElementNS(rels.namespaceURI, 'Relationship')
      rel.setAttribute('Id', 'rIdCover')
      rel.setAttribute('Type', type)
      rel.setAttribute('Target', path)
      rels.appendChild(rel)
      files[root] = strToU8(new XMLSerializer().serializeToString(doc))
      files[path] = preview
    }
  }
  return zipSync(files)
}

async function addObject(editor: Editor, pptx: PptxGenJS, slide: Slide, s: TLShape, at: Place, k: number, scale: number, opacity: number) {
  // Rendered fallbacks already contain the inherited opacity. Original assets need it
  // applied once, both in DrawingML and when compositing the cover.
  const picture = async (blob: Blob, alpha = 1) => {
    slide.addImage({ data: await dataUrl(blob), ...at, transparency: (1 - alpha) * 100 })
    return { blob, at, opacity: alpha }
  }
  const raster = async () => picture((await editor.toImage([s.id], { format: 'png', scale, background: false })).blob)
  if (s.rotation) return raster()
  if (s.type === 'image' && !(s as TLImageShape).props.crop) {
    const asset = editor.getAsset((s as TLImageShape).props.assetId!)
    if (asset?.props.src) {
      const flip = (s as TLImageShape).props.flipX || (s as TLImageShape).props.flipY
      return flip ? raster() : picture(await (await fetch(asset.props.src)).blob(), opacity)
    }
  }
  if (s.type === TEXT) {
    const p = (s as TextShape).props
    return slide.addText(p.rich ? textRuns(p.rich, k, p.color, opacity) : p.text, {
      ...at, fontFace: p.font.split(',')[0].replace(/['"]/g, '').trim(), fontSize: p.size * k * PT_PER_IN,
      // Plain text has a fixed CSS line box. Mixed rich runs can have their own sizes.
      lineSpacing: !p.rich && p.line > 0 ? p.line * p.size * k * PT_PER_IN : undefined,
      color: hex(p.color), transparency: p.rich ? undefined : transparency(p.color, opacity),
      bold: p.weight >= 600, align: p.align as 'left' | 'center' | 'right', valign: 'top', margin: 0, fit: 'none',
    })
  }
  if (s.type === 'note') {
    const n = s as TLNoteShape
    const colors = editor.getCurrentTheme().colors[editor.getColorMode()]
    return slide.addText(renderPlaintextFromRichText(editor, n.props.richText), {
      ...at, fill: { color: hex(getColorValue(colors, n.props.color, 'noteFill')), transparency: (1 - opacity) * 100 },
      color: hex(getColorValue(colors, n.props.color, 'noteText')), transparency: (1 - opacity) * 100,
      fontSize: 22 * n.props.scale * k * PT_PER_IN, align: 'center', valign: 'middle', margin: 8,
    })
  }
  if (s.type === VECTOR) {
    const p = (s as VectorShape).props
    if ((p.kind === 'rect' || p.kind === 'ellipse') && p.fillType === 'solid' && p.dash === 'solid' && p.blend === 'normal') {
      const shape = p.kind === 'ellipse' ? pptx.ShapeType.ellipse : p.radius ? pptx.ShapeType.roundRect : pptx.ShapeType.rect
      return slide.addShape(shape, {
        ...at,
        ...(p.fill ? { fill: { color: hex(p.fill), transparency: transparency(p.fill, opacity) } } : { fill: { type: 'none' } as never }),
        ...(p.stroke && p.strokeWidth ? { line: { color: hex(p.stroke), transparency: transparency(p.stroke, opacity), width: p.strokeWidth * k * PT_PER_IN } } : {}),
        ...(p.kind === 'rect' && p.radius ? { rectRadius: Math.min(0.5, p.radius / Math.min(p.w, p.h)) } : {}),
      })
    }
  }
  return raster()
}

export async function exportPptx(editor: Editor, ids: TLShapeId[], editable: boolean, scale: number, name: string) {
  const groups = slidesOf(editor, ids)
  const first = boundsOf(editor, groups[0])
  const slideH = SLIDE_W * first.h / first.w
  const pptx = new PptxGenJS()
  pptx.defineLayout({ name: 'COMFYART', width: SLIDE_W, height: slideH })
  pptx.layout = 'COMFYART'
  let preview: Uint8Array<ArrayBuffer> | undefined
  for (const group of groups) {
    const { x: x0, y: y0, w, h } = boundsOf(editor, group)
    const k = Math.min(SLIDE_W / w, slideH / h)
    const [ox, oy] = [(SLIDE_W - w * k) / 2, (slideH - h * k) / 2]
    const place = (b: Box): Place => ({ x: ox + (b.x - x0) * k, y: oy + (b.y - y0) * k, w: b.w * k, h: b.h * k })
    const slide = pptx.addSlide()
    if (!editable) {
      const { blob } = await editor.toImage(group, { format: 'png', scale, background: true })
      if (group === groups[0]) preview = await cover(editor, first, [{ blob }]).catch(() => undefined)
      slide.addImage({ data: await dataUrl(blob), x: ox, y: oy, w: w * k, h: h * k })
      continue
    }
    const frame = group.length === 1 ? editor.getShape(group[0]) : null
    if (frame?.type === 'frame') slide.background = { color: 'FFFFFF' }
    const layers: CoverLayer[] = []
    for (const s of leaves(editor, group)) {
      const opacity = editor.getShapeAncestors(s.id).reduce((value, parent) => value * parent.opacity, s.opacity)
      if (opacity === 0) continue
      const at = place(editor.getShapePageBounds(s)!)
      const added = await addObject(editor, pptx, slide, s, at, k, scale, opacity)
      if (group !== groups[0]) continue
      const last = layers.at(-1)
      if ('blob' in added) layers.push(added)
      else if (Array.isArray(last)) last.push(s)
      else layers.push([s])
    }
    if (layers.length) preview = await cover(editor, first, layers).catch(() => undefined)
  }
  const data = (await pptx.write({ outputType: 'uint8array' })) as Uint8Array
  download(new Blob([finishPackage(data, preview) as BlobPart], { type: 'application/vnd.openxmlformats-officedocument.presentationml.presentation' }), `${name}.pptx`)
}
