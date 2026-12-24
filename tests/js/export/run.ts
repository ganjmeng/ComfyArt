// #156: run the real export button once per format against a mock editor; write the produced files to OUT_DIR.
import { writeFileSync, readFileSync } from 'node:fs'
import path from 'node:path'
import { DOMParser, XMLSerializer } from '@xmldom/xmldom'
import { ExportDialog, exportAtom } from '../../../src/ui/ExportDialog'
import { resetHooks, sets } from './react'
import { downloads } from './psd'

const out = process.env.OUT_DIR!
// #176: pptx.ts uses the browser's DOMParser/XMLSerializer; node has none, so supply xmldom's.
Object.assign(globalThis, { DOMParser, XMLSerializer })
const fix = process.env.FIXTURES!
const g = globalThis as Record<string, unknown>
const net: string[] = []
g.fetch = async (u: string) => { net.push(String(u)); throw new Error('network disabled in tests') }
g.FileReader = class { result: string | null = null; onload: (() => void) | null = null
  readAsDataURL(b: Blob) { void b.arrayBuffer().then((a) => { this.result = `data:${b.type};base64,${Buffer.from(a).toString('base64')}`; this.onload?.() }) } }

// Two frames 800x600 and 400x300 (page units). Match tldraw's raster pixelRatio default of 2.
const shapes: Record<string, { type: string; x: number; y: number; w: number; h: number }> = {
  'shape:f1': { type: 'frame', x: 0, y: 0, w: 800, h: 600 },
  'shape:f2': { type: 'frame', x: 0, y: 700, w: 400, h: 300 },
  // #169: a frame holding text boxes and a solid rect, for the editable-text PPT
  'shape:f3': { type: 'frame', x: 0, y: 1100, w: 800, h: 600 },
  'shape:f4': { type: 'frame', x: 0, y: 1900, w: 600, h: 600 },
  'shape:t1': { type: 'ca-text', x: 550, y: 1200, w: 100, h: 400 },
  'shape:t2': { type: 'ca-text', x: 100, y: 1500, w: 400, h: 100 },
  'shape:r1': { type: 'ca-vector', x: 150, y: 1350, w: 100, h: 200 },
  'shape:ring': { type: 'ca-vector', x: 266, y: 2350, w: 68, h: 120 },
  'shape:caption': { type: 'ca-text', x: 80, y: 2110, w: 430, h: 100 },
  'shape:pill': { type: 'ca-vector', x: 140, y: 2230, w: 320, h: 80 },
  'shape:bleed': { type: 'ca-vector', x: -30, y: 2000, w: 660, h: 100 },
  'shape:g1': { type: 'frame', x: 0, y: 2600, w: 400, h: 300 },
  'shape:turned-outline': { type: 'ca-vector', x: 160, y: 2720, w: 200, h: 150 },
  'shape:veil': { type: 'ca-vector', x: 230, y: 2740, w: 120, h: 80 },
  'shape:g2': { type: 'frame', x: 0, y: 3000, w: 400, h: 300 },
  'shape:badge': { type: 'ca-vector', x: 240, y: 2620, w: 120, h: 60 },
  'shape:orb': { type: 'ca-vector', x: 240, y: 3020, w: 100, h: 120 },
  'shape:horizontal': { type: 'ca-vector', x: 20, y: 2620, w: 200, h: 150 },
  'shape:radial': { type: 'ca-vector', x: 40, y: 2720, w: 200, h: 150 },
  'shape:vertical': { type: 'ca-vector', x: 20, y: 3020, w: 200, h: 150 },
  'shape:inset': { type: 'ca-vector', x: 240, y: 3160, w: 100, h: 120 },
  'shape:diagonal': { type: 'ca-vector', x: 40, y: 3080, w: 150, h: 200 },
  'shape:rotated-parent': { type: 'ca-vector', x: 60, y: 2640, w: 200, h: 150 },
  'shape:translucent': { type: 'ca-vector', x: 60, y: 3040, w: 200, h: 150 },
}
const gradient = { kind: 'rect', fillType: 'linear', dash: 'solid', blend: 'normal', stroke: '', strokeWidth: 0, radius: 0 }
const opaqueStops = [{ offset: 0, color: '#112233' }, { offset: 1, color: '#AABBCC' }]
const props: Record<string, Record<string, unknown>> = {
  'shape:t1': { w: 400, h: 100, autoSize: true, transform: 'capitalize', text: 'hello 可编辑文字 mixed', font: "'Inter', sans-serif", size: 24, line: 1.25, letter: 6, color: '#112233', weight: 700, align: 'left',
    rich: { type: 'doc', content: [
      { type: 'paragraph', content: [{ type: 'text', text: 'he', marks: [{ type: 'strike' }] }, { type: 'text', text: 'llo 可编辑文字' },
        { type: 'hardBreak' }, { type: 'hardBreak' },
        { type: 'text', text: ' mixed', marks: [{ type: 'italic' }, { type: 'strike' }, { type: 'underline' }, { type: 'textStyle', attrs: { color: 'rgb(170, 0, 0)', fontSize: '12px', fontFamily: 'Georgia' } }] }] },
      { type: 'paragraph', content: [] },
      { type: 'paragraph', content: [{ type: 'text', text: '第二段', marks: [{ type: 'textStyle', attrs: { color: '#0a0' } }] }] },
    ] } },
  'shape:t2': { autoSize: false, decoration: 'line-through', transform: 'lowercase', text: 'AI 设计 · 排版\nNEXT', font: "'Noto Sans CJK SC', sans-serif", size: 24, weight: 400, line: 1.6, letter: -2.5, color: '#112233', align: 'left' },
  'shape:caption': { text: 'Entry 18:00\nStart 19:00', font: 'Arial', size: 24, weight: 400, line: 1.6,
    letter: 0, color: '#112233', align: 'left', transform: 'none', decoration: 'none',
    rich: { type: 'doc', content: [
      { type: 'paragraph', content: [{ type: 'text', text: 'Entry ' },
        { type: 'text', text: '18:00', marks: [{ type: 'textStyle', attrs: { color: 'rgba(170, 51, 0, 0.5)' } }] }] },
      { type: 'paragraph', content: [{ type: 'text', text: 'Start 19:00', marks: [{ type: 'underline' }] }] },
    ] } },
  'shape:pill': { kind: 'rect', fillType: 'solid', dash: 'solid', blend: 'normal', fill: '#123456', radius: 90, stroke: '#FFEE88', strokeWidth: 8, strokeAlign: 'inside' },
  'shape:ring': { kind: 'ellipse', w: 120, h: 68, fillType: 'solid', dash: 'solid', blend: 'normal', fill: 'rgb(238 221 204 / 50%)', stroke: '#048', strokeWidth: 8, strokeAlign: 'outside' },
  'shape:bleed': { kind: 'ellipse', fillType: 'solid', dash: 'solid', blend: 'normal', fill: '#234567' },
  'shape:r1': { kind: 'rect', fillType: 'solid', dash: 'solid', blend: 'normal', fill: '#f00', stroke: 'rgba(17,34,51,0.4)', strokeWidth: 2, radius: 0, w: 200, h: 100 },
}
Object.assign(props, {
  'shape:badge': { ...gradient, radius: 15, angle: 180, stops: opaqueStops, stroke: '#172941', strokeWidth: 4, strokeAlign: 'center' },
  'shape:orb': { ...gradient, kind: 'ellipse', angle: -90, stops: opaqueStops, stroke: '#172941', strokeWidth: 4, strokeAlign: 'outside' },
  'shape:horizontal': { ...gradient, w: 150, h: 200, angle: 0, stops: opaqueStops },
  'shape:radial': { ...gradient, angle: 0, fillType: 'radial', stops: opaqueStops },
  'shape:vertical': { ...gradient, angle: 90, stops: [
    { offset: 1, color: '#abc0' }, { offset: 0, color: '#112233' }, { offset: 0.25, color: '#44556680' },
  ] },
  'shape:inset': { ...gradient, angle: 0, stops: opaqueStops, stroke: '#172941', strokeWidth: 4, strokeAlign: 'inside' },
  'shape:diagonal': { ...gradient, w: 200, h: 150, angle: 45, stops: [
    opaqueStops[0], { offset: 0.35, color: '#F84' }, opaqueStops[1],
  ] },
  'shape:rotated-parent': { ...gradient, angle: 0, stops: opaqueStops },
  'shape:turned-outline': { ...gradient, w: 150, h: 200, angle: 0, stops: opaqueStops, stroke: '#172941', strokeWidth: 4, strokeAlign: 'outside' },
  'shape:veil': { ...gradient, angle: 0, stops: [
    { offset: 0, color: '#2040A004' }, { offset: 0.5, color: '#E0408080' }, { offset: 1, color: '#50B070CC' },
  ] },
  'shape:translucent': { ...gradient, angle: 90, stops: opaqueStops, stroke: '#172941', strokeWidth: 4, strokeAlign: 'center' },
})
const children: Record<string, string[]> = {
  'shape:f3': ['shape:t1', 'shape:r1', 'shape:t2'],
  'shape:f4': ['shape:bleed', 'shape:pill', 'shape:ring', 'shape:caption'],
  'shape:g1': ['shape:horizontal', 'shape:badge', 'shape:radial', 'shape:rotated-parent', 'shape:turned-outline', 'shape:veil'],
  'shape:g2': ['shape:vertical', 'shape:orb', 'shape:inset', 'shape:diagonal', 'shape:translucent'],
}
const fills: Record<string, string> = { 'shape:f3': 'rgb(23 42 70)', 'shape:f4': '#defabc' }
const toImageCalls: unknown[] = []
const clockwise = (id: string) => id === 'shape:horizontal' || id === 'shape:turned-outline'
const editor = {
  getColorMode: () => 'light',
  getBindingsFromShape: () => [],
  getShapeAndDescendantIds: (ids: string[]) => new Set(ids.flatMap(id => [id, ...(children[id] ?? [])])),
  getShape: (id: string) => shapes[id] && { id, type: shapes[id].type, meta: fills[id] ? { style: { fill: fills[id] } } : {},
    rotation: id === 'shape:ring' || id === 'shape:diagonal' ? -Math.PI / 2 : 0, opacity: id === 'shape:veil' ? 0.78125 : id === 'shape:translucent' || id === 'shape:r1' ? 0.5 : 1, props: { w: shapes[id].w, h: shapes[id].h, ...props[id] } },
  // The title and rectangle inherit their turns. The ellipse rotates locally.
  getShapePageTransform: (s: { id: string }) => s.id === 'shape:t1' || s.id === 'shape:ring' || s.id === 'shape:diagonal' ? { a: 0, b: -1 }
    : s.id === 'shape:rotated-parent' ? { a: Math.SQRT1_2, b: Math.SQRT1_2 }
    : s.id === 'shape:r1' || clockwise(s.id) ? { a: 0, b: 1 } : { a: 1, b: 0 },
  getShapeMask: (s: { id: string }) => s.id === 'shape:bleed'
    ? [{ x: 0, y: 1900 }, { x: 600, y: 1900 }, { x: 600, y: 2500 }, { x: 0, y: 2500 }] : undefined,
  getShapeMaskedPageBounds: () => ({ x: 0, y: 2000, w: 600, h: 100 }),
  getShapePageBounds: (ref: string | { id: string }) => {
    const { x, y, w, h } = shapes[typeof ref === 'string' ? ref : ref.id]
    const maxX = x + w, maxY = y + h
    return { x, y, w, h, maxX, maxY, corners: [{ x, y }, { x: maxX, y }, { x: maxX, y: maxY }, { x, y: maxY }] }
  },
  getShapeAncestors: (ref: string | { id: string }) => {
    const id = typeof ref === 'string' ? ref : ref.id
    if (id === 'shape:veil') return [{ meta: {}, rotation: 0, opacity: 0.8 }]
    if (clockwise(id)) return [{ meta: {}, rotation: Math.PI / 2, opacity: 1 }]
    if (id === 'shape:r1') return [{ meta: {}, rotation: Math.PI / 2, opacity: 0.5 }]
    return id === 'shape:rotated-parent' ? [{ meta: {}, rotation: Math.PI / 4, opacity: 1 }] : []
  },
  getSelectedShapeIds: () => [],
  getDocumentSettings: () => ({ name: 'Export: test/1' }),
  getSortedChildIdsForParent: (id: string) => children[id] ?? [],
  toImage: async (ids: string[], o: { format: string; scale: number; pixelRatio?: number; bounds?: { w: number; h: number } }) => {
    toImageCalls.push({ ids, ...o })
    const s = shapes[ids[0]]
    if (o.format === 'svg') return { blob: new Blob([`<svg xmlns="http://www.w3.org/2000/svg" width="${s.w}" height="${s.h}" viewBox="0 0 ${s.w} ${s.h}"><rect width="${s.w}" height="${s.h}" fill="#1e3cc8"/></svg>`], { type: 'image/svg+xml' }), width: s.w, height: s.h }
    const { w, h } = o.bounds ?? s
    const [width, height] = [w * o.scale, h * o.scale]
    const pixelRatio = o.pixelRatio ?? 2
    const ext = o.format === 'jpeg' ? 'jpg' : 'png'
    const bytes = readFileSync(path.join(fix, `${width * pixelRatio}x${height * pixelRatio}.${ext}`))
    return { blob: new Blob([bytes], { type: `image/${o.format}` }), width, height }
  },
}

function findPrimary(node: unknown): (() => unknown) | null {
  if (!node || typeof node !== 'object') return null
  const n = node as { type?: unknown; props?: Record<string, unknown> }
  if (n.props?.className === 'ca-panel__primary') return n.props.onClick as () => unknown
  const kids = n.props?.children
  for (const k of Array.isArray(kids) ? kids : [kids]) { const f = findPrimary(k); if (f) return f }
  if (typeof n.type === 'function') return findPrimary((n.type as (p: unknown) => unknown)(n.props))
  return null
}

function findChips(node: unknown, out: unknown[] = []): unknown[] {
  if (!node || typeof node !== 'object') return out
  const n = node as { type?: unknown; props?: Record<string, unknown> }
  if (n.type === 'Chips') out.push(n.props?.value)
  const kids = n.props?.children
  for (const k of Array.isArray(kids) ? kids : [kids]) findChips(k, out)
  if (typeof n.type === 'function') findChips((n.type as (p: unknown) => unknown)(n.props), out)
  return out
}

async function exportAs(format: string | null, ids: string[], scale: number) {
  exportAtom.set(ids as never)
  resetHooks(format === null ? [] : [format, scale, false, false])
  const errors: string[] = []
  const tree = ExportDialog({ editor: editor as never, onError: (m: string) => errors.push(m) })
  const click = findPrimary(tree)
  if (!click) throw new Error('no export button')
  await click()
  // #505: wait for this export to settle (busy set true then false in run()'s finally) rather than a fixed 50 ms —
  // under load pptxgenjs took longer, so the pptx download landed in the next format's slice (pptx [] / pptx-text x2).
  const BUSY = 3  // useState order in ExportDialog: format, scale, background, busy
  const settled = () => { const b = sets.filter(([k]) => k === BUSY).map(([, v]) => v); return b.length >= 2 && b[b.length - 1] === false }
  const deadline = Date.now() + 60_000  // hang guard only; normal settle is well under a second
  while (!settled()) {
    if (Date.now() > deadline) throw new Error(`export ${format} never settled`)
    await new Promise((r) => setTimeout(r, 5))
  }
  return { errors, closed: exportAtom.get() === null }
}

async function recordExport(name: string, format: string | null, ids: string[], scale: number) {
  const before = downloads.length
  const beforeImages = toImageCalls.length
  const status = await exportAs(format, ids, scale)
  const created = downloads.slice(before)
  for (const { name: filename, blob } of created) {
    writeFileSync(path.join(out, `${name}-${filename}`), Buffer.from(await blob.arrayBuffer()))
  }
  return { ...status, files: created.map((download) => download.name), calls: toImageCalls.slice(beforeImages) }
}

const result: Record<string, unknown> = {}
// #169: open the dialog with no state set -> its own defaults (format, scale) as shown in the Chips.
exportAtom.set(['shape:f1'] as never)
resetHooks([])
const defaults = findChips(ExportDialog({ editor: editor as never, onError: () => {} }))
for (const [name, fmt, scale] of [
  ['png', 'png', 2], ['png-1x', 'png', 1], ['jpeg', 'jpeg', 2], ['jpeg-1x', 'jpeg', 1],
  ['pdf', 'pdf', 1], ['pdf-2x', 'pdf', 2], ['svg', 'svg', 2],
] as const) {
  result[name] = await recordExport(name, fmt, ['shape:f1'], scale)
}
// Stable CSS font metrics for the editable text box. Keep real PptxGenJS serialization.
g.document = { documentElement: { dataset: {} }, createElement: () => ({ getContext: () => ({
  save() {}, restore() {}, measureText: () => ({ fontBoundingBoxAscent: 22, fontBoundingBoxDescent: 5 }),
}) }) }
// #176: pptx now goes through download() too (written, then each paragraph's duplicate <a:pPr> stripped).
for (const [fmt, ids, scale] of [['pptx', ['shape:f1', 'shape:f2'], 1], ['pptx-text', ['shape:f3', 'shape:f4'], 2]] as const) {
  result[fmt] = await recordExport(fmt, fmt, [...ids], scale)
}
result['pptx-gradient'] = await recordExport('pptx-gradient', 'pptx-text', ['shape:g1', 'shape:g2'], 1)
// #169: clicking Export with untouched defaults uses 2x
result.default = await recordExport('default', null, ['shape:f1'], 0)
// A failed original must leave the dialog open without a broken download.
shapes['shape:photo'] = { type: 'image', x: 0, y: 0, w: 400, h: 300 }
props['shape:photo'] = { assetId: 'asset:photo' }
Object.assign(editor, { getAsset: () => ({ props: { src: 'offline:photo' } }) })
const png = readFileSync(path.join(fix, '400x300.png'))
g.Image = class {
  src = ''
  async decode() {
    if (this.src !== `data:image/png;base64,${png.toString('base64')}`) throw new Error('invalid image')
  }
}
for (const [name, status, bytes] of [
  ['http', 404, png], ['invalid', 200, png.subarray(0, 12)], ['valid', 200, png],
] as const) {
  g.fetch = async () => new Response(bytes, { status, headers: { 'Content-Type': 'image/png' } })
  result[name] = await recordExport(name, 'pptx-text', ['shape:photo'], 1)
}
// Reuse the offline decoder boundary. A transparent canvas stands in for
// decoded AVIF pixels. Neither conversion nor MIME repair needs another fetch.
const prevDoc = g.document, prevImage = g.Image
const avif = Buffer.from('00000018667479706d69663100000000617669666d696631', 'hex')
let expectedImage = `data:image/avif;base64,${avif.toString('base64')}`
const alphaPng = readFileSync(path.join(fix, 'alpha.png'))
let drawn = false
g.Image = class {
  src = ''
  naturalWidth = 9
  naturalHeight = 6
  async decode() {
    if (this.src !== expectedImage) throw new Error('incorrect image type')
  }
}
g.document = { createElement: () => ({
  width: 0, height: 0,
  getContext: () => ({ drawImage: () => { drawn = true } }),
  toBlob(cb: (b: Blob | null) => void, type: string) {
    cb(drawn && type === 'image/png' && this.width === 9 && this.height === 6 ? new Blob([alphaPng], { type }) : null)
  },
}) }
let reads = 0
g.fetch = async () => {
  reads++
  return new Response(avif, { headers: { 'Content-Type': 'image/png' } })
}
result.avif = await recordExport('avif', 'pptx-text', ['shape:photo'], 1)
if (reads !== 1) throw new Error('expected one AVIF fetch')
for (const name of ['upright', 'turned', 'mirrored']) {
  const photo = readFileSync(path.join(fix, name + '.jpg'))
  expectedImage = `data:image/jpeg;base64,${photo.toString('base64')}`
  reads = 0
  drawn = false
  g.fetch = async () => { reads++; return new Response(photo) }
  result[name] = await recordExport(name, 'pptx-text', ['shape:photo'], 1)
  if (reads !== 1) throw new Error('expected one JPEG fetch')
}
g.document = prevDoc
g.Image = prevImage
g.fetch = async () => new Response(png, { headers: { 'Content-Type': 'image/avif' } })
result.relabel = await recordExport('relabel', 'pptx-text', ['shape:photo'], 1)
// A page can change while another page is waiting on a photo or rasterization.
const pair = ['shape:f1', 'shape:f2']
children[pair[0]] = ['shape:photo']
children[pair[1]] = ['shape:time']
shapes['shape:time'] = { type: 'ca-text', x: 10, y: 710, w: 360, h: 50 }
props['shape:time'] = { ...props['shape:t2'], text: '10:15', transform: 'none', decoration: 'none' }
g.fetch = async () => {
  props['shape:time'].text = '11:45'
  return new Response(png, { headers: { 'Content-Type': 'image/png' } })
}
result['changed-text'] = await recordExport('changed-text', 'pptx-text', pair, 1)
result.retry = await recordExport('retry', 'pptx-text', pair, 1)
const raster = editor.toImage
editor.toImage = async (ids, opts) => {
  const page = await raster(ids, opts)
  if (ids[0] === pair[1]) fills[pair[0]] = '#123456'
  return page
}
result['changed-image'] = await recordExport('changed-image', 'pptx', pair, 1)
editor.toImage = raster
// Functional CSS paints must survive as native slide colors, including layer and parent opacity.
fills['shape:f3'] = 'hsl(120deg, 100%, 50%)'
children['shape:f3'] = ['shape:r1', 'shape:t2']
props['shape:t2'].color = 'hsla(-100grad, 100%, 50%, 0.4)'
props['shape:t2'].letter = 0
props['shape:r1'].fill = 'hsl(0.5turn 100% 50% / 80%)'
props['shape:r1'].stroke = 'hsla(0rad 100% 50% / 40%)'
result.hsl = await recordExport('hsl', 'pptx-text', ['shape:f3'], 1)
// Same time in two layers. Only the tracked translucent run needs the image fallback.
shapes['shape:caption'].y = 1960
shapes['shape:doors'] = { type: 'ca-text', x: 80, y: 2200, w: 400, h: 300 }
props['shape:doors'] = { ...props['shape:caption'], letter: 4 }
children['shape:f4'] = ['shape:caption', 'shape:doors']
result.tracked = await recordExport('tracked', 'pptx-text', ['shape:f4'], 1)
// An imported span's relative size follows its layer, while points are absolute.
const units = ['1.5em', '125%', '18pt', '20px', null]
children['shape:f1'] = [24, 32].map((size, i) => {
  const id = 'shape:units-' + size
  shapes[id] = { type: 'ca-text', x: 20, y: 100 + 100 * i, w: 760, h: 90 }
  props[id] = { ...props['shape:caption'], size, text: 'ABCDE', rich: { type: 'doc', content: [
    { type: 'paragraph', content: units.map((fontSize, j) => ({ type: 'text', text: 'ABCDE'[j],
      marks: [{ type: 'textStyle', attrs: { fontSize } }] })) },
  ] } }
  return id
})
// Relative to the root, not the layer. Keep this fallback local to its text box.
shapes['shape:root-size'] = { type: 'ca-text', x: 20, y: 320, w: 200, h: 150 }
props['shape:root-size'] = { ...props['shape:caption'], text: 'Fee', rich: { type: 'doc', content: [
  { type: 'paragraph', content: [{ type: 'text', text: 'Fee', marks: [{ type: 'textStyle', attrs: { fontSize: '2rem' } }] }] },
] } }
children['shape:f1'].push('shape:root-size')
result.units = await recordExport('units', 'pptx-text', ['shape:f1'], 1)
console.log(JSON.stringify({ result, defaults, toImageCalls, net }))
