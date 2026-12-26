import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import { Box, Mat, createShapeId, type Editor, type TLFrameShape, type TLImageShape, type TLShape, type TLShapeId } from 'tldraw'

import { artboardContentRevision, watchArtboardExport } from './artboardRevision'
import { fitDelivery } from './fitDelivery'
import { chatIdAtom, settingsAtom } from './bot'
import { canvasBlob } from './canvasBlob'
import { placeInChatFrame } from './chatFrame'
import { isViewUrl, refFromUrl, refKind, uploadImage, viewUrl } from './comfy'
import { placeHtml } from './embeds'
import { checkPageActions, checkPageCopy, checkPageNavigation, checkPageTables, htmlDownload, pageImageSlots, parseCheckedPage } from './ui/HtmlEmbedFrame'
import { cssFamily } from './fontName'
import { genInfoOf } from './generate'
import { type ErrorSink, fileSrc, GAP, jobOf, mediaAsset, placeMedia, toMedia } from './jobs'
import { describeItem, itemImages, libraryAtom, linkedKit } from './library'
import { correct, forget, MEMORY_SAVED_NOTE, memoryAtom, upsertMemory } from './memory'
import * as richText from './richText'
import { buildSlides } from './slides'
import { artboardStyle, exportImage } from './shapes/ArtboardShape'
import { COMMENT } from './shapes/CommentShape'
import { HTML, type HtmlShape } from './shapes/EmbedShapes'
import { GENERATOR, type GeneratorShape } from './shapes/GeneratorShape'
import { readableTextColor, TEXT, type TextShape } from './shapes/TextShape'
import { VECTOR, type VectorShape } from './shapes/VectorShape'
import { skillImageSource, skillTool } from './skills'
import { hexPaint, lowGradientContrast, lowTextContrast } from './textContrast'
import { fitTextPage, textBoundary, textPageFits } from './textPage'
import { loadPaper, normalized } from './vectorPath'
import { t } from './i18n'

export type Args = Record<string, any>
export type Handler = (editor: Editor, args: Args, onError: ErrorSink, chat: string) => unknown
export class CanvasInputError extends Error {}

function addVectorBatch(editor: Editor, args: Args) {
  const frame = typeof args.frame === 'string' ? editor.getShape(args.frame as TLShapeId) : undefined
  if (frame?.type !== 'frame' || editor.getAncestorPageId(frame) !== editor.getCurrentPageId() ||
      editor.isShapeOrAncestorLocked(frame) || editor.getIsReadonly()) throw new CanvasInputError('items require an editable frame on this page')
  const { items, sides } = args
  if (!Array.isArray(items) || !items.length || items.length > 64) throw new CanvasInputError('expected 1-64 items')
  const geometry = ['x', 'y', 'width', 'height']
  if (geometry.some(key => key in args)) throw new CanvasInputError('put geometry inside items only')
  if (sides !== undefined && (!Number.isInteger(sides) || sides < 3 || sides > 100)) throw new CanvasInputError('expected 3-100 sides')
  const allowed = new Set([...geometry, 'fill', 'stroke'])
  const shapes = items.map((item, index) => {
    if (!item || Object.keys(item).some(key => !allowed.has(key)) ||
        !geometry.every(key => Number.isFinite(item[key])) || item.width <= 0 || item.height <= 0 ||
        ![item.fill, item.stroke, args.fill, args.stroke].every(v => v === undefined || typeof v === 'string')) {
      throw new CanvasInputError(`invalid geometry or style in items[${index}]`)
    }
    const { x, y, width: w, height: h, fill = args.fill, stroke = args.stroke } = item
    return { id: createShapeId(), type: VECTOR as typeof VECTOR, parentId: frame.id, x, y,
      props: { kind: args.kind, w, h, ...(fill ? { fill } : {}), stroke: stroke || '', ...(sides ? { sides } : {}) } }
  })
  const ids = shapes.map(shape => shape.id)
  if (!editor.canCreateShapes(ids)) throw new CanvasInputError('items exceed the page shape limit')
  editor.createShapes<VectorShape>(shapes)
  if (ids.some(id => editor.getShape(id)?.parentId !== frame.id)) {
    editor.deleteShapes(ids)
    throw new CanvasInputError('could not place all items in frame')
  }
  return { shapes: ids }
}

// Largest crop matching the destination. Keep the original centre unless that
// would trim the protected detail, then shift only as far as necessary.
function coverDetail(detail: Args, relativeAspect: number) {
  function interval(start: number, end: number, span: number) {
    if (![start, end, span].every(Number.isFinite) || start < 0 || end > 1 || start >= end || span <= 0) {
      throw new CanvasInputError('Expected normalized keep_visible bounds and valid image dimensions')
    }
    if (end - start > span + Number.EPSILON) {
      throw new CanvasInputError('Cannot fit keep_visible. Change the destination aspect ratio or leave margins.')
    }
    const offset = Math.min(start, Math.max((1 - span) / 2, end - span))
    return [offset, Math.min(1, Math.max(end, offset + span))]
  }
  const [left, right] = interval(detail?.left, detail?.right, Math.min(1, relativeAspect))
  const [top, bottom] = interval(detail?.top, detail?.bottom, Math.min(1, 1 / relativeAspect))
  return { left, top, right, bottom }
}

function imagePlacement(editor: Editor, args: Args, source: { w: number; h: number }) {
  const frame = typeof args.frame === 'string' ? editor.getShape(args.frame as TLShapeId) : undefined
  if (frame?.type !== 'frame') throw new Error('destination must be a frame')
  let { x, y, width, height } = args
  if (![x, y, width, height].every(Number.isFinite) || x < 0 || y < 0 || width <= 0 || height <= 0 ||
      x + width > frame.props.w || y + height > frame.props.h) {
    throw new Error('the destination rectangle must be inside the frame')
  }
  // Full references use the slot as a maximum box. Leave the margins
  // editable on the artboard instead of stretching or padding the asset.
  const contain = args.fit === 'contain'
  if (args.fit !== undefined) {
    if (!contain || args.crop !== undefined || args.keep_visible !== undefined) {
      throw new CanvasInputError('Use fit=contain alone, without crop or keep_visible')
    }
    const scale = Math.min(width / source.w, height / source.h)
    const w = Math.min(width, source.w * scale)
    const h = Math.min(height, source.h * scale)
    if (![source.w, source.h, scale, w, h].every(n => Number.isFinite(n) && n > 0)) {
      throw new CanvasInputError('Expected positive, finite image dimensions')
    }
    x += (width - w) / 2
    y += (height - h) / 2
    width = w
    height = h
  }
  const applied = args.crop === undefined && args.keep_visible !== undefined
    ? coverDetail(args.keep_visible, (width / height) / (source.w / source.h)) : undefined
  const { left, top, right, bottom } = contain ? { left: 0, top: 0, right: 1, bottom: 1 } : applied ?? args.crop ?? {}
  if (![left, top, right, bottom].every(Number.isFinite) || left < 0 || top < 0 || right > 1 || bottom > 1 ||
      left >= right || top >= bottom) {
    throw new Error('crop must be ordered normalized bounds inside the original image')
  }
  const cropWidth = source.w * (right - left)
  const cropHeight = source.h * (bottom - top)
  if (![cropWidth, cropHeight].every(Number.isFinite) || cropWidth <= 0 || cropHeight <= 0 ||
      Math.abs(width - height * cropWidth / cropHeight) > 0.5) {
    throw new Error('the destination aspect ratio must match the cropped image')
  }
  const crop = { topLeft: { x: left, y: top }, bottomRight: { x: right, y: bottom } }
  // Keep subpixel crops intact. Round only the receipt to suppress floating-point noise at 1:1.
  const metrics = {
    crop_width_px: Number(cropWidth.toPrecision(10)),
    crop_height_px: Number(cropHeight.toPrecision(10)),
    scale_x: Number((width / cropWidth).toPrecision(10)),
    scale_y: Number((height / cropHeight).toPrecision(10)),
  }
  const valid = Object.values(metrics).every(value => Number.isFinite(value) && value > 0)
  return {
    frame, x, y, props: { w: width, h: height, crop: contain ? null : crop },
    metrics: valid ? {
      ...metrics,
      ...(applied && { applied_crop: applied }),
      ...(contain && { placed_bounds: { x, y, width, height } }),
    } : undefined,
  }
}

function checkAttachedImage(args: Args, id: unknown) {
  const attached = args._attached_image
  if (args.skill_image !== undefined || typeof id !== 'string' || !/^loose:\d+$/.test(id) ||
      typeof attached !== 'string' || !isViewUrl(attached) || refKind(attached) !== 'image') {
    throw new CanvasInputError('use one attached image id from this chat')
  }
}

async function placeSourceImage(editor: Editor, args: Args) {
  const attached = args._attached_image
  const { id, path } = args.skill_image ?? {}
  if (attached !== undefined) {
    checkAttachedImage(args, args.id)
  } else if (args.id !== undefined || typeof id !== 'string' || !id || typeof path !== 'string' || !path) {
    throw new Error('pass either a canvas id or a skill_image with an installed skill id and relative path')
  }
  const frameBefore = typeof args.frame === 'string' ? editor.getShape(args.frame as TLShapeId) : undefined
  if (frameBefore?.type !== 'frame') throw new Error('destination must be a frame')
  const revision = artboardContentRevision(editor, frameBefore)
  const ref = attached !== undefined ? refFromUrl(attached) : await skillImageSource(id, path)
  const media = await toMedia(ref, 'image')
  const placed = imagePlacement(editor, args, media)
  if (placed.frame !== frameBefore || artboardContentRevision(editor, placed.frame) !== revision) {
    throw new CanvasInputError('destination frame changed while reading the image')
  }
  let shapeId!: TLShapeId
  editor.run(() => {
    shapeId = placeMedia(editor, media, attached !== undefined ? ref.filename : path.split('/').pop() || ref.filename, placed.x, placed.y, placed.props.w, placed.frame.id)
    editor.updateShape<TLImageShape>({ id: shapeId, type: 'image', props: placed.props })
  })
  return { id: shapeId, ...placed.metrics }
}

const MAX_SHAPES = 300
const TEXT_PREVIEW = 200
const VIEW_MAX_PX = 1024
const CROP_SOURCE_MAX_PIXELS = 4096 * 4096
const PAGE_TEXT_CAP = 3000

function editableShape(editor: Editor, id: unknown): TLShape {
  const shape = typeof id === 'string' ? editor.getShape(id as TLShapeId) : undefined
  if (!shape || editor.getAncestorPageId(shape) !== editor.getCurrentPageId() || editor.isShapeOrAncestorLocked(shape)) {
    throw new CanvasInputError('expected an editable shape on this page — use ids from get_canvas')
  }
  return shape
}

function newShapeId(editor: Editor) {
  const id = createShapeId()
  if (editor.getIsReadonly() || !editor.canCreateShapes([id])) throw new CanvasInputError('cannot add a shape on this page')
  return id
}

export function shapeOf(editor: Editor, id: unknown): TLShape {
  const shape = typeof id === 'string' ? editor.getShape(id as TLShapeId) : undefined
  if (!shape) throw new Error(`no shape ${JSON.stringify(id)} — use ids from get_canvas`)
  return shape
}

function nameOf(editor: Editor, shape: TLShape): string {
  if (shape.type === 'frame') return (shape as TLFrameShape).props.name
  return mediaAsset(editor, shape)?.props.name || (shape.props as { name?: string }).name || ''
}

// Compare the measured box in frame coordinates. Transform the original
// corners through groups, without enclosing them in a box at each rotation.
function textBoxInFrame(editor: Editor, shape: TextShape, frame: TLFrameShape) {
  const { w, h } = shape.props
  if (!Number.isFinite(w) || !Number.isFinite(h) || w <= 0 || h <= 1) return undefined // not measured yet
  let transform = editor.getShapeLocalTransform(shape)
  let parentId = shape.parentId
  while (parentId !== frame.id) {
    const group = editor.getShape(parentId as TLShapeId)
    if (group?.type !== 'group') return undefined // Don't cross another clipping frame.
    transform = Mat.Compose(editor.getShapeLocalTransform(group), transform)
    parentId = group.parentId
  }
  return { transform, corners: transform.applyToPoints(new Box(0, 0, w, h).corners), w, h }
}

function textBoxOverhang(editor: Editor, shape: TextShape, frame: TLFrameShape) {
  const measured = textBoxInFrame(editor, shape, frame)
  if (!measured) return undefined
  const box = Box.FromPoints(measured.corners)
  return {
    left: -box.minX, top: -box.minY,
    right: box.maxX - frame.props.w, bottom: box.maxY - frame.props.h,
  }
}

function textBoxOverflow(editor: Editor, shape: TextShape, frame: TLFrameShape) {
  const distances = textBoxOverhang(editor, shape, frame)
  if (!distances) return undefined
  const edges = Object.entries(distances).filter(([, px]) => px >= 0.5)
  return edges.length ? Object.fromEntries(edges.map(([edge, px]) => [edge, Math.round(px)])) : undefined
}

function describe(editor: Editor, shape: TLShape) {
  const b = editor.getShapePageBounds(shape)!
  const x = Math.round(b.x)
  const y = Math.round(b.y)
  // Keep the rounded bounds for layout checks. update_shapes moves the precise
  // page origin, which can differ even on unrotated paths or nested layers.
  const { e, f } = editor.getShapePageTransform(shape)
  const parent = editor.getShape(shape.parentId as TLShapeId)
  const gen = genInfoOf(shape)
  const job = jobOf(shape)
  const media = mediaAsset(editor, shape)
  const text = shape.type === TEXT ? (shape as TextShape).props : null
  const copy = text?.rich ? richText.plainOf(text.rich) : text?.text
  const overflow = copy?.trim() && parent?.type === 'frame'
    ? textBoxOverflow(editor, shape as TextShape, parent) : undefined
  const image = shape.type === 'image' ? shape.props : null
  // tldraw stores the crop in mirrored space. place_image takes original asset coordinates.
  const crop = image?.crop
  return {
    id: shape.id,
    type: shape.type === GENERATOR ? (job ? 'generating' : 'generator') : shape.type,
    name: (copy === undefined ? nameOf(editor, shape) : copy.slice(0, textBoundary(copy, TEXT_PREVIEW))) || undefined,
    ...(overflow ? { text_box_overflow: overflow } : {}),
    ...(copy && copy.length > TEXT_PREVIEW ? { text_truncated: true } : {}),
    ...(shape.type === VECTOR ? { kind: shape.props.kind } : {}),
    x, y, width: Math.round(b.w), height: Math.round(b.h),
    ...(e !== x || f !== y ? { page_origin: { x: e, y: f } } : {}),
    ...(parent?.type === 'frame' ? { frame: parent.id } : {}),
    ...(text ? { align: text.align, auto_size: text.autoSize, font: text.font, font_size: text.size, font_weight: text.weight, line_height: text.line, letter_spacing: text.letter, text_color: text.color, text_stroke: text.stroke } : {}),
    ...(crop ? { crop: {
      left: image.flipX ? 1 - crop.bottomRight.x : crop.topLeft.x,
      top: image.flipY ? 1 - crop.bottomRight.y : crop.topLeft.y,
      right: image.flipX ? 1 - crop.topLeft.x : crop.bottomRight.x,
      bottom: image.flipY ? 1 - crop.topLeft.y : crop.bottomRight.y,
    } } : {}),
    ...(image?.flipX ? { flip_x: true } : {}),
    ...(image?.flipY ? { flip_y: true } : {}),
    ...(media?.props.src ? { url: media.props.src, pixels: `${media.props.w}x${media.props.h}` } : fileSrc(editor, shape) ? { url: fileSrc(editor, shape) } : {}),
    ...(gen?.prompt ? { prompt: gen.prompt.slice(0, 300) } : {}),
    ...(shape.type === GENERATOR ? { prompt: (shape as GeneratorShape).props.prompt.slice(0, 300) } : {}),
    ...(typeof shape.meta.pageText === 'string' ? { page_text: shape.meta.pageText.slice(0, PAGE_TEXT_CAP) } : {}),
  }
}

function pageOf(editor: Editor, page: unknown) {
  if (!page) return editor.getCurrentPage()
  const found = editor.getPages().find((p) => p.id === page || p.name === page)
  if (!found) throw new Error(`no page ${JSON.stringify(page)}`)
  return found
}

// tldraw resolves visibility overrides through ancestors. Opacity is separate.
// Read both live: users can hide a layer or a whole group between tool calls.
export function isLayerHidden(editor: Editor, shape: TLShape) {
  return editor.isShapeHidden(shape) || shape.opacity === 0 ||
    editor.getShapeAncestors(shape.id).some(parent => parent.opacity === 0)
}

function toPageShapes(editor: Editor, ids: TLShapeId[]) {
  return ids.map((id) => editor.getShape(id)!).filter(Boolean)
}

async function blobBase64(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer())
  let s = ''
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(s)
}

// The agent supplies references, never base64. Keep original bytes inside the
// saved shape so an exported page needs neither an active skill nor a server.
async function embedPageImages(source: string, images: { id: string; path: string; element_id?: string }[]) {
  if (!Array.isArray(images) || images.some(ref => !ref || typeof ref.id !== 'string' || !ref.id.trim()
      || typeof ref.path !== 'string' || !ref.path.trim()
      || Object.keys(ref).some(key => !['id', 'path', 'element_id'].includes(key)))) {
    throw new CanvasInputError('Use installed skill_images with id and path')
  }
  const ids = images.some(ref => Object.hasOwn(ref, 'element_id')) ? images.map(ref => ref.element_id) : undefined
  const { head, slots } = pageImageSlots(source, images.length, ids)
  const policy = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; base-uri 'none'; form-action 'none'"
  const edits = [{ start: head, end: head, text: `<meta http-equiv="Content-Security-Policy" content="${policy}">` }]
  let remaining = 4 * 1024 * 1024
  for (const [i, { id, path }] of images.entries()) {
    const ref = await skillImageSource(id, path)
    const response = await fetch(viewUrl(ref), {
      cache: 'no-store', credentials: 'same-origin', mode: 'same-origin', redirect: 'error',
    })
    if (!response.ok) throw new CanvasInputError(`Cannot read skill image ${i + 1}`)
    const blob = await response.blob()
    remaining -= blob.size
    if (remaining < 0) throw new CanvasInputError('Use up to 4 MiB of images per static HTML page')
    const format = ref.filename.split('.').pop()!.toLowerCase().replace(/^jpg$/, 'jpeg')
    const type = `image/${format}`
    // The local view endpoint can return a generic MIME type. Reject broken
    // images before creating a layer and use the installed raster extension.
    const decoded = await createImageBitmap(blob.slice(0, blob.size, type))
    decoded.close()
    edits.push({ ...slots[i], text: `src="data:${type};base64,${await blobBase64(blob)}"` })
  }
  const parts: string[] = []
  let offset = 0
  for (const { start, end, text } of edits.sort((a, b) => a.start - b.start)) {
    parts.push(source.slice(offset, start), text)
    offset = end
  }
  return { html: parts.join('') + source.slice(offset), checked: ids !== undefined }
}

// Measure before downscaling: thin strokes can disappear in a mobile preview.
const CONTRAST_STRIP = 256

function cropContrast(image: ImageBitmap | HTMLImageElement, x: number, y: number, w: number, h: number, paper: string) {
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = Math.min(h, CONTRAST_STRIP)
  const ctx = canvas.getContext('2d', { willReadFrequently: true })!
  ctx.fillStyle = paper
  return measureContrast(w, h, paper, (row, rows) => {
    ctx.fillRect(0, 0, w, rows)
    ctx.drawImage(image, x, y + row, w, rows, 0, 0, w, rows)
    return ctx.getImageData(0, 0, w, rows).data
  })
}

// Measure composited source pixels, before the preview is scaled. Use each
// cell's actual area so the last row and column can include remainder pixels.
export function measureContrast(w: number, h: number, paper: string,
  read: (row: number, rows: number) => Uint8ClampedArray) {
  const xs = [0, Math.floor(w / 3), Math.floor(2 * w / 3), w]
  const ys = [0, Math.floor(h / 3), Math.floor(2 * h / 3), h]
  const hits = Array.from({ length: 3 }, () => [0, 0, 0])
  const rgb = parseInt(paper.slice(1), 16)
  const r = rgb >> 16, g = (rgb >> 8) & 255, b = rgb & 255
  let left = w, top = h, right = w, bottom = h
  for (let row = 0; row < h; row += CONTRAST_STRIP) {
    const data = read(row, Math.min(CONTRAST_STRIP, h - row))
    for (let i = 0; i < data.length; i += 4) {
      if (Math.max(Math.abs(data[i] - r), Math.abs(data[i + 1] - g), Math.abs(data[i + 2] - b)) < 64) continue
      const px = (i / 4) % w, py = row + Math.floor(i / 4 / w)
      const band = py < ys[1] ? 0 : py < ys[2] ? 1 : 2
      hits[band][px < xs[1] ? 0 : px < xs[2] ? 1 : 2]++
      left = Math.min(left, px)
      top = Math.min(top, py)
      right = Math.min(right, w - px - 1)
      bottom = Math.min(bottom, h - py - 1)
    }
  }
  const margins = left === w ? null : { left, top, right, bottom }
  if (w < 3 || h < 3) return { contrast_margins_px: margins }
  const grid = hits.map((line, y) => line.map((count, x) => {
    const area = (xs[x + 1] - xs[x]) * (ys[y + 1] - ys[y])
    return Math.round(1000 * count / area) / 10
  }))
  return { contrast_margins_px: margins, contrast_grid_pct: grid }
}

function cropSource(editor: Editor, target: TLShape | undefined) {
  if (target?.type !== 'frame' && target?.type !== 'image') {
    throw new CanvasInputError('crop requires exactly one artboard or image id')
  }
  const asset = target.type === 'image' ? mediaAsset(editor, target) : null
  // place_image records a full [0,1] rectangle even when no pixels were removed.
  const crop = target.type === 'image' && target.props.crop
  const trimmed = crop && (crop.topLeft.x !== 0 || crop.topLeft.y !== 0 ||
    crop.bottomRight.x !== 1 || crop.bottomRight.y !== 1)
  if (target.type === 'image' && (editor.getAncestorPageId(target) !== editor.getCurrentPageId() ||
      asset?.type !== 'image' || asset.props.isAnimated || !asset.props.src.startsWith('/api/view?') ||
      trimmed || target.props.flipX || target.props.flipY)) {
    throw new CanvasInputError('use an uncropped, unflipped static project image on this page or inspect its artboard')
  }
  // Image coordinates refer to the source pixels, even when the canvas placement is small.
  const { w, h } = asset?.props ?? target.props
  const { a, b, c, d, e, f } = editor.getShapePageTransform(target)
  const epsilon = 1e-6
  if (Math.abs(a - 1) > epsilon || Math.abs(d - 1) > epsilon || Math.abs(b) > epsilon || Math.abs(c) > epsilon ||
      !Number.isInteger(w) || !Number.isInteger(h) || w <= 0 || h <= 0) {
    throw new CanvasInputError('crop requires an upright artboard or image with integer pixel dimensions')
  }
  checkCropSize(w, h)
  return { target, asset, w, h, e, f }
}

function checkCropSize(w: number, h: number) {
  if (w * h > CROP_SOURCE_MAX_PIXELS || Math.max(w, h) > 8192) {
    throw new CanvasInputError('1x crop source exceeds the preview limit of 16 megapixels or 8192 pixels on one side')
  }
}

function previewSource(editor: Editor, shape: TLShape) {
  try {
    const { w, h } = cropSource(editor, shape)
    return { id: shape.id, source_width: w, source_height: h }
  } catch (error) {
    // A rotated layout or trimmed image can still be viewed as a whole.
    if (error instanceof CanvasInputError) return {}
    throw error
  }
}

function previewLimit(args: Args) {
  const limit = args.max_px === undefined ? VIEW_MAX_PX : args.max_px
  if (!Number.isSafeInteger(limit) || limit <= 0) throw new CanvasInputError('max_px must be a positive integer')
  return Math.min(2048, limit)
}

function previewCrop(args: Args, w: number, h: number) {
  const { x, y, width, height } = args.crop ?? {}
  if (![x, y, width, height].every(Number.isSafeInteger) || x < 0 || y < 0 || width <= 0 ||
      height <= 0 || x + width > w || y + height > h) {
    throw new CanvasInputError('crop must be an integer-pixel rectangle inside the artboard or image')
  }
  const paper = args.crop.contrast_against
  if (paper !== undefined && (typeof paper !== 'string' || !/^#[0-9a-f]{6}$/i.test(paper))) {
    throw new CanvasInputError('crop.contrast_against must be a #RRGGBB color')
  }
  return { x, y, width, height, paper }
}

async function previewPixels(image: HTMLImageElement | ImageBitmap, limit: number, crop?: ReturnType<typeof previewCrop>) {
  const { x, y, width, height, paper } = crop ?? {
    x: 0, y: 0, paper: undefined,
    width: 'naturalWidth' in image ? image.naturalWidth : image.width,
    height: 'naturalHeight' in image ? image.naturalHeight : image.height,
  }
  const scale = Math.min(1, limit / Math.max(width, height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(width * scale))
  canvas.height = Math.max(1, Math.round(height * scale))
  const ctx = canvas.getContext('2d')!
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(image, x, y, width, height, 0, 0, canvas.width, canvas.height)
  return {
    width: canvas.width, height: canvas.height,
    ...(crop ? { crop: { x, y, width, height } } : {}),
    ...(paper === undefined ? {} : cropContrast(image, x, y, width, height, paper)),
    png: await blobBase64(await canvasBlob(canvas, 'image/png')),
  }
}

async function viewSourceImage(args: Args) {
  const limit = previewLimit(args)
  const attached = args._attached_image
  const { id, path } = args.skill_image ?? {}
  let src: string
  if (attached !== undefined) {
    checkAttachedImage(args, Array.isArray(args.ids) && args.ids.length === 1 ? args.ids[0] : undefined)
    if (args.crop !== undefined && /\.(gif|webp|svg)$/i.test(refFromUrl(attached).filename)) {
      throw new CanvasInputError('crop requires a static raster image')
    }
    src = attached
  } else {
    if (args.ids !== undefined || typeof id !== 'string' || !id ||
        typeof path !== 'string' || !path) {
      throw new CanvasInputError('preview an installed skill_image with id and path alone')
    }
    src = viewUrl(await skillImageSource(id, path))
  }
  const image = new Image()
  image.src = src
  try {
    await image.decode()
  } catch {
    throw new CanvasInputError('could not decode the requested image')
  }
  const { naturalWidth: w, naturalHeight: h } = image
  if (args.crop !== undefined) checkCropSize(w, h)
  return {
    ...(attached !== undefined ? { id: args.ids[0] } : { skill_image: { id, path } }),
    source_width: w, source_height: h,
    ...await previewPixels(image, limit, args.crop !== undefined ? previewCrop(args, w, h) : undefined),
  }
}

// Use the artwork's original page bounds before the preview is downsampled.
// A box can include transparent padding, so the preview is still authoritative.
function checkCropLayers(editor: Editor, target: TLShape, ids: unknown, area: Box) {
  if (target.type !== 'frame' || target.opacity === 0 || editor.isShapeHidden(target) ||
      editor.getAncestorPageId(target) !== editor.getCurrentPageId() ||
      !Array.isArray(ids) || ids.length < 1 || ids.length > 12 || new Set(ids).size !== ids.length) {
    throw new CanvasInputError('crop.check_ids requires one visible artboard and 1–12 distinct child ids')
  }
  return ids.map(id => {
    const child = typeof id === 'string' && editor.getShape(id as TLShapeId)
    if (!child || child.parentId !== target.id || child.opacity === 0 || editor.isShapeHidden(child)) {
      throw new CanvasInputError('check_ids must be visible direct children of the cropped artboard')
    }
    const b = editor.getShapePageBounds(child)
    if (!b || (child.type === TEXT && child.props.h <= 1)) {
      throw new CanvasInputError('Wait for layer layout before checking crop bounds')
    }
    const distances = {
      left: area.minX - b.minX, top: area.minY - b.minY,
      right: b.maxX - area.maxX, bottom: b.maxY - area.maxY,
    }
    const overflow_px = Object.fromEntries(Object.entries(distances)
      .filter(([, px]) => px >= 0.5).map(([edge, px]) => [edge, Math.round(px)]))
    const outside = b.maxX <= area.minX || b.minX >= area.maxX || b.maxY <= area.minY || b.minY >= area.maxY
    return { id, overflow_px, outside }
  })
}

async function viewCanvasCrop(editor: Editor, args: Args) {
  const { ids } = args
  const { target, asset, w, h, e, f } = cropSource(editor,
    Array.isArray(ids) && ids.length === 1 && typeof ids[0] === 'string'
      ? editor.getShape(ids[0] as TLShapeId)
      : undefined)
  const crop = previewCrop(args, w, h)
  const { x, y, width, height } = crop
  const layers = args.crop.check_ids === undefined ? undefined
    : checkCropLayers(editor, target, args.crop.check_ids, new Box(e + x, f + y, width, height))
  const revision = layers && target.type === 'frame' ? artboardContentRevision(editor, target) : undefined
  const limit = previewLimit(args)
  let image: ImageBitmap
  if (asset) {
    const source = new Image()
    source.src = asset.props.src
    await source.decode()
    if (source.naturalWidth !== w || source.naturalHeight !== h) throw new CanvasInputError('image dimensions changed')
    image = await createImageBitmap(source)
  } else {
    const { blob } = await exportImage(editor, [target.id], {
      format: 'png', scale: 1, pixelRatio: 1, background: false,
    })
    image = await createImageBitmap(blob)
  }
  try {
    if (image.width !== w || image.height !== h) throw new CanvasInputError('crop source does not match its pixel dimensions')
    if (revision && target.type === 'frame' && artboardContentRevision(editor, target) !== revision) {
      throw new CanvasInputError('Artboard changed during crop review. Preview the current layout again.')
    }
    const sx = target.props.w / w, sy = target.props.h / h
    return {
      id: target.id, source_width: w, source_height: h,
      ...(layers ? { crop_layers: layers } : {}),
      ...await previewPixels(image, limit, crop),
      bounds: asset
        ? { x: e + x * sx, y: f + y * sy, width: width * sx, height: height * sy }
        : { x: Math.round(e + x), y: Math.round(f + y), width, height },
    }
  } finally {
    image.close()
  }
}

function textStyleProps({ align, font, font_weight: weight, line_height: line, letter_spacing: letter, text_stroke: stroke }: Args): Partial<TextShape['props']> {
  if (align !== undefined && !['left', 'center', 'right'].includes(align)) {
    throw new CanvasInputError('align must be left, center or right')
  }
  if (stroke !== undefined && (typeof stroke !== 'string' || (stroke !== '' && !/^#[0-9a-f]{6}$/i.test(stroke)))) {
    throw new CanvasInputError('text_stroke must be #RRGGBB or an empty string')
  }
  if (font !== undefined && (typeof font !== 'string' || !cssFamily(font))) {
    throw new CanvasInputError('font must be a non-empty family name')
  }
  if (weight !== undefined && (!Number.isInteger(weight) || weight < 1 || weight > 1000)) {
    throw new Error('font_weight must be an integer from 1 to 1000')
  }
  if (line !== undefined && (!Number.isFinite(line) || line < 0.5)) {
    throw new Error('line_height must be a finite multiplier of at least 0.5')
  }
  if (letter !== undefined && (!Number.isFinite(letter) || letter < -20)) {
    throw new Error('letter_spacing must be a finite number of at least -20 px')
  }
  return {
    ...(stroke === undefined ? {} : { stroke }),
    ...(align === undefined ? {} : { align }),
    ...(font === undefined ? {} : { font: font.trim() }),
    ...(weight === undefined ? {} : { weight }),
    ...(line === undefined ? {} : { line }),
    ...(letter === undefined ? {} : { letter }),
  }
}

function textProps(args: Args): Partial<TextShape['props']> {
  return {
    text: String(args.text ?? ''),
    ...(args.font_size ? { size: Number(args.font_size) } : {}),
    ...textStyleProps(args),
    ...(args.color ? { color: String(args.color) } : {}),
    ...(args.width ? { w: Number(args.width), autoSize: false } : {}),
  }
}

// Recheck the original asset rectangle on the live layer, after any later
// edits. tldraw stores the crop in flipped coordinates. This checks geometry,
// not the rendered pixels or anything painted over the image.
function checkExportDetail(editor: Editor, frame: TLFrameShape, id: TLShapeId, detail: Args) {
  const layer = editor.getShape(id)
  if (layer?.type !== 'image' || layer.parentId !== frame.id || layer.props.crop?.isCircle ||
      !layer.opacity || !frame.opacity || editor.isShapeHidden(layer) || editor.isShapeHidden(frame)) {
    throw new CanvasInputError('keep_visible needs a visible rectangular image directly inside the artboard')
  }
  const { crop, flipX, flipY, w, h } = layer.props
  const start = crop?.topLeft ?? { x: 0, y: 0 }
  const end = crop?.bottomRight ?? { x: 1, y: 1 }
  function axis(lo: number, hi: number, flip: boolean, a: number, b: number, size: number) {
    if (![lo, hi, a, b, size].every(Number.isFinite) || lo < 0 || hi > 1 || lo >= hi || a >= b || size <= 0) {
      throw new CanvasInputError('Invalid keep_visible bounds or image crop')
    }
    const left = flip ? 1 - hi : lo
    const right = flip ? 1 - lo : hi
    if (left < a - 1e-9 || right > b + 1e-9) {
      throw new CanvasInputError('Image crop cuts into keep_visible. Check the source and framing before export.')
    }
    return [(left - a) * size / (b - a), (right - left) * size / (b - a)]
  }
  const [x, width] = axis(detail?.left, detail?.right, flipX, start.x, end.x, w)
  const [y, height] = axis(detail?.top, detail?.bottom, flipY, start.y, end.y, h)
  const region = new Box(x, y, width, height)
  const corners = editor.getShapeLocalTransform(layer).applyToPoints(region.corners)
  if (!corners.every(p => p.x >= -1e-6 && p.y >= -1e-6 &&
      p.x <= frame.props.w + 1e-6 && p.y <= frame.props.h + 1e-6)) {
    throw new CanvasInputError('Artboard clips keep_visible. Check image position and rotation before export.')
  }
  // The placement crop may be stale after edits. Round the live bounds out
  // for view_canvas, keeping rotation noise within the artboard edges.
  const bounds = Box.FromPoints(corners)
  function pixels(lo: number, hi: number, limit: number) {
    const snap = (n: number) => Math.round(n * 1e9) / 1e9
    const start = Math.max(0, Math.min(limit - 1, Math.floor(snap(lo))))
    const end = Math.min(limit, Math.max(start + 1, Math.ceil(snap(hi))))
    return [start, end - start]
  }
  const [left, wPx] = pixels(bounds.x, bounds.maxX, frame.props.w)
  const [top, hPx] = pixels(bounds.y, bounds.maxY, frame.props.h)
  return { corners, region, crop: { x: left, y: top, width: wPx, height: hPx } }
}

function overlapsBox(box: Box, width: number, height: number) {
  return box.maxX > 1e-6 && box.maxY > 1e-6 && box.x < width - 1e-6 && box.y < height - 1e-6
}

// Measure the full label, never just the search term. A fixed box can
// still wrap after an edit, font change or export to a different renderer.
function singleLineCheck() {
  let ctx: CanvasRenderingContext2D | null | undefined
  return ({ props: p }: TextShape) => {
    if (p.autoSize !== false || p.rich || p.transform !== 'none' || !p.font ||
        !(p.w > 0 && p.h > 1 && p.size > 0 && p.weight > 0) || !Number.isFinite(p.letter) ||
        /[\r\n\t\u2028\u2029]/.test(p.text) || typeof document === 'undefined') return
    try {
      if (ctx === undefined) ctx = document.createElement('canvas').getContext('2d')
      if (!ctx || (p.letter && !('letterSpacing' in ctx))) return
      const font = `${p.weight} ${p.size}px ${cssFamily(p.font)}`
      if (document.fonts && !document.fonts.check(font, p.text)) return
      ctx.font = font
      if ('letterSpacing' in ctx) ctx.letterSpacing = `${p.letter}px`
      const width = ctx.measureText(p.text).width
      if (Number.isFinite(width) && width > 0) return Math.max(0, width - p.w)
    } catch {
      // An unsupported font or missing measurement must not block search or export.
    }
  }
}

// Collect once per export, independent of z-order. Compare on both sets of
// local axes so rotated boxes can share page bounds without actually touching.
function labelOverlapCheck(editor: Editor, frame: TLFrameShape) {
  type Label = { inverse: Mat; corners: Box['corners']; w: number; h: number }
  const boxes = new Map<TLShapeId, Label>()
  for (const id of editor.getShapeAndDescendantIds([frame.id])) {
    const layer = editor.getShape(id)
    if (layer?.type !== TEXT || isLayerHidden(editor, layer)) continue
    const { rich, text } = layer.props
    if (!(rich ? richText.plainOf(rich) : text).trim()) continue
    const box = textBoxInFrame(editor, layer, frame)
    if (box) boxes.set(id, { inverse: box.transform.clone().invert(), corners: box.corners, w: box.w, h: box.h })
  }
  const intersects = (a: Label, b: Label) =>
    overlapsBox(Box.FromPoints(a.inverse.applyToPoints(b.corners)), a.w, a.h)
  return (id: TLShapeId) => {
    const box = boxes.get(id)
    if (!box) return false
    for (const other of boxes.values()) {
      if (box !== other && intersects(box, other) && intersects(other, box)) return true
    }
    return false
  }
}

function opaquePanel(p: VectorShape['props']) {
  if ((p.kind !== 'rect' && p.kind !== 'ellipse') || p.blend !== 'normal' || !(p.w > 0 && p.h > 0)) return false
  const opaque = (color: string) => /^#(?:[a-f0-9]{3}f?|[a-f0-9]{6}(?:ff)?)$/i.test(color.trim())
  if (p.fillType === 'solid') return opaque(p.fill)
  return (p.fillType === 'radial' || (p.fillType === 'linear' && Number.isFinite(p.angle))) &&
    p.stops.length >= 2 && p.stops.every(stop => stop.offset >= 0 && stop.offset <= 1 && opaque(stop.color))
}

// In panel coordinates a rounded rectangle is a smaller box expanded by a
// disk. Scale an ellipse to a unit disk so the same tests cover both.
function panelContact(p: Pick<VectorShape['props'], 'kind' | 'w' | 'h' | 'radius'>, corners: Box['corners']) {
  const { w, h } = p
  if (!overlapsBox(Box.FromPoints(corners), w, h)) return
  const ellipse = p.kind === 'ellipse'
  const r = ellipse ? 1 : Math.min(p.radius, w / 2, h / 2)
  const halfW = ellipse ? 1 : w / 2, halfH = ellipse ? 1 : h / 2
  const coreW = halfW - r, coreH = halfH - r
  const points = corners.map(point => {
    const x = ellipse ? point.x * 2 / w - 1 : point.x - halfW
    const y = ellipse ? point.y * 2 / h - 1 : point.y - halfH
    // Vector from the nearest point of the inner box to this corner.
    const dx = x - Math.max(-coreW, Math.min(x, coreW))
    const dy = y - Math.max(-coreH, Math.min(y, coreH))
    return { x, y, dx, dy }
  })
  if (points.every(q => Math.hypot(q.dx, q.dy) <= r + 1e-6)) return 'covered'

  // The panel axes were checked above. Test the target edge normals and
  // corner-to-arc directions too. Contact at just one point isn't overlap.
  function separated(nx: number, ny: number) {
    const length = Math.hypot(nx, ny)
    if (!length) return false
    const extent = coreW * Math.abs(nx) + coreH * Math.abs(ny) + (r - 1e-6) * length
    return points.every(q => q.x * nx + q.y * ny >= extent) ||
      points.every(q => q.x * nx + q.y * ny <= -extent)
  }
  for (const [i, q] of points.entries()) {
    const next = points[(i + 1) % points.length]
    if (separated(next.y - q.y, q.x - next.x) || (r && separated(q.dx, q.dy))) return
  }
  return 'overlap'
}

// Test both rectangles' local axes so rotation and mere edge contact do not
// create spurious intersections. An image box says nothing about pixel alpha.
function boxObstruction(editor: Editor, shape: TextShape | TLImageShape, siblings: readonly TLShapeId[], frame: TLFrameShape,
  detail?: ReturnType<typeof checkExportDetail>) {
  const at = siblings.indexOf(shape.id)
  const { w, h } = shape.props
  if (at < 0 || !(w > 0 && h > 0)) return
  const transform = editor.getShapeLocalTransform(shape)
  const corners = transform.applyToPoints(new Box(0, 0, w, h).corners)
  if (shape.type === 'image') {
    // Both boxes are in the frame's coordinate system. A rotated layer can
    // miss the frame even when their axis-aligned bounds intersect.
    const { w: fw, h: fh } = frame.props
    if (!overlapsBox(Box.FromPoints(corners), fw, fh)) return 'outside'
    const local = transform.clone().invert().applyToPoints(new Box(0, 0, fw, fh).corners)
    if (!overlapsBox(Box.FromPoints(local), w, h)) return 'outside'
  }
  const intersects = (matrix: typeof transform, width: number, height: number, local: typeof corners) => {
    if (!(width > 0 && height > 0) || !overlapsBox(Box.FromPoints(local), width, height)) return false
    const points = matrix.applyToPoints(new Box(0, 0, width, height).corners)
    const box = Box.FromPoints(transform.clone().invert().applyToPoints(points))
    if (!detail) return overlapsBox(box, w, h)
    const { x, y, w: dw, h: dh } = detail.region
    return overlapsBox(new Box(box.x - x, box.y - y, box.w, box.h), dw, dh)
  }
  const target = detail?.corners ?? corners
  let foreground = false
  let panel = false
  let detailCovered = false
  for (let i = at + 1; i < siblings.length; i++) {
    const layer = editor.getShape(siblings[i])
    // A label or a second photo can overlap a protected product feature.
    // Ignore text boxes awaiting measurement and do not infer pixel coverage.
    if (!foreground && (shape.type === TEXT || detail) &&
        (layer?.type === 'image' || (detail && layer?.type === TEXT && layer.props.h > 1)) &&
        layer.opacity > 0 && !editor.isShapeHidden(layer)) {
      const matrix = editor.getShapeLocalTransform(layer)
      foreground = intersects(matrix, layer.props.w, layer.props.h, matrix.clone().invert().applyToPoints(target))
    }
    if (layer?.type !== VECTOR || layer.opacity !== 1) continue
    const p = layer.props
    if (!opaquePanel(p) || editor.isShapeHidden(layer)) continue
    const inverse = editor.getShapeLocalTransform(layer).clone().invert()
    const contact = panelContact(p, inverse.applyToPoints(corners))
    if (contact === 'covered') return 'covered'
    if (shape.type === TEXT && contact) panel = true
    if (detail && contact && !detailCovered) {
      const part = panelContact(p, inverse.applyToPoints(detail.corners))
      if (part === 'covered') detailCovered = true
      else if (part) panel = true
    }
  }
  if (detailCovered) return 'detail'
  if (foreground || panel) return detail ? 'detail_overlap' : { image: foreground, panel }
}

// Only sample a bordered panel's fill when the whole label clears its stroke.
// VectorShape doubles non-centred strokes. Even an outside stroke can show
// through translucent paint, so reserve its full inward extent.
function clearOfStroke(p: VectorShape['props'], corners: Box['corners']) {
  if (!p.stroke) return true
  const inset = p.strokeWidth * (p.strokeAlign === 'center' ? 0.5 : 1)
  if (!(inset >= 0)) return false
  const a = p.w / 2, b = p.h / 2
  const r = Math.min(p.radius, a, b)
  return corners.every(({ x, y }) => {
    const u = Math.abs(x - a), v = Math.abs(y - b)
    if (p.kind === 'ellipse') {
      // The smaller semi-axis gives a lower bound on clearance in pixels.
      return (1 - Math.hypot(u / a, v / b)) * Math.min(a, b) > inset
    }
    if (a - u <= inset || b - v <= inset) return false
    return r <= inset || Math.hypot(Math.max(0, u - a + r), Math.max(0, v - b + r)) < r - inset
  })
}

function textBoxLowContrast(editor: Editor, shape: TextShape, frame: TLFrameShape, siblings: readonly TLShapeId[]) {
  const { w, h, color, stroke, rich } = shape.props
  if (!(shape.opacity > 0 && shape.opacity <= 1) || !color || stroke || rich || !(w > 0)) return false
  const ink = hexPaint(readableTextColor(color))
  const at = siblings.indexOf(shape.id)
  if (ink === undefined || at < 0) return false
  const overlays: NonNullable<typeof ink>[] = []

  // Trace fully backing solid panels to an opaque base. Test containment
  // in each sibling's own coordinates, including relative rotations.
  const transform = editor.getShapeLocalTransform(shape)
  const corners = transform.applyToPoints(new Box(0, 0, w, h).corners)
  // undefined misses the label. null means the paint is unknown or uneven.
  const panelAt = (i: number) => {
    const layer = editor.getShape(siblings[i])
    if (!layer) return null
    if (layer.opacity === 0 || editor.isShapeHidden(layer)) return
    if (layer.type !== VECTOR && layer.type !== TEXT && layer.type !== 'image') return null
    const { w: width, h: height } = layer.props
    if (!(width > 0 && height > 0) || (layer.type === TEXT && height <= 1)) return null
    const matrix = editor.getShapeLocalTransform(layer)
    const local = matrix.clone().invert().applyToPoints(corners)
    const box = Box.FromPoints(local)
    // A stroke can reach the label from outside the panel's fill bounds.
    const stroke = layer.type === VECTOR && layer.props.stroke && layer.props.strokeAlign !== 'inside'
      ? layer.props.strokeWidth * (layer.props.strokeAlign === 'center' ? 0.5 : 1) : 0
    if (!(stroke >= 0)) return null
    const bounds = new Box(-stroke, -stroke, width + 2 * stroke, height + 2 * stroke)
    if (!overlapsBox(stroke ? new Box(box.x + stroke, box.y + stroke, box.w, box.h) : box, bounds.w, bounds.h)) return
    const points = matrix.applyToPoints(bounds.corners)
    if (!overlapsBox(Box.FromPoints(transform.clone().invert().applyToPoints(points)), w, h)) return
    if (layer.type !== VECTOR || !(layer.opacity > 0 && layer.opacity <= 1)) return null
    const p = layer.props
    if ((p.kind !== 'rect' && p.kind !== 'ellipse') || p.blend !== 'normal') return null
    // A label in the unused corner sees the layer below. A label crossing
    // the curve has no single background to compare against.
    const contact = panelContact(p, local)
    if (!contact) return stroke ? null : undefined
    if (contact !== 'covered' || !clearOfStroke(p, local)) return null
    if (p.fillType !== 'solid') {
      if (i >= at || layer.opacity !== 1 || !opaquePanel(p)) return null
      return p.stops.map(stop => hexPaint(stop.color)!)
    }
    const paint = hexPaint(p.fill)
    if (!paint) return null
    paint.a *= layer.opacity
    return paint
  }
  const tints: typeof overlays = []
  let knownForeground = true
  for (let i = at + 1; i < siblings.length; i++) {
    const paint = panelAt(i)
    // An incomplete stack can't predict the final pixels. Keep the
    // underlying contrast check when any foreground layer is uncertain.
    if (paint === null || Array.isArray(paint)) {
      knownForeground = false
      tints.length = 0
      break
    }
    if (paint && paint.a > 0) tints.push(paint)
  }
  for (let i = at - 1; i >= 0; i--) {
    const paint = panelAt(i)
    if (paint === null) return knownForeground && lowTextContrast(ink, undefined, shape.opacity, overlays, tints)
    if (!paint) continue
    if (Array.isArray(paint)) return knownForeground && lowGradientContrast(ink, paint, shape.opacity, overlays, tints)
    if (paint.a === 1) return lowTextContrast(ink, paint, shape.opacity, overlays, tints)
    if (paint.a > 0) overlays.push(paint)
  }
  // Without an opaque fill we can only bound the contrast.
  // The corners are already in the direct parent's coordinate space.
  const { fill, radius, stroke: border } = artboardStyle(frame)
  const base = typeof fill === 'string' ? hexPaint(fill) : undefined
  return !border && (knownForeground || base?.a === 1) &&
    lowTextContrast(ink, base, shape.opacity, overlays, tints) &&
    panelContact({ kind: 'rect', w: frame.props.w, h: frame.props.h, radius: radius ?? 0 }, corners) === 'covered'
}

function matchesImageSource(editor: Editor, shape: TLShape, source: string) {
  if (shape.type !== 'image') return false
  const asset = mediaAsset(editor, shape)
  const src = asset?.type === 'image' && asset.props.src
  return !!src && isViewUrl(src) && viewUrl(refFromUrl(src)) === source
}

type ApprovedArtboardExport = { url: string; revision: string; sha256: string }

async function exportArtboard(editor: Editor, args: Args, chat: string, review?: ApprovedArtboardExport) {
  const frame = typeof args.id === 'string' ? editor.getShape(args.id as TLShapeId) : undefined
  const siblings = frame?.type === 'frame' ? editor.getSortedChildIdsForParent(frame.id) : []
  if (frame?.type !== 'frame' || !siblings.length) {
    throw new Error('export requires a non-empty artboard')
  }
  const { width, height } = args
  if (!Number.isInteger(width) || !Number.isInteger(height) || width <= 0 || height <= 0 ||
      frame.props.w !== width || frame.props.h !== height) {
    throw new Error('export width and height must match the artboard at 1x')
  }
  const { revision, hasChanged, dispose } = watchArtboardExport(editor, frame)
  const currentFrame = () => {
    const current = editor.getShape(frame.id)
    if (current?.type !== 'frame' || current.props.w !== width || current.props.h !== height) {
      if (review) throw new CanvasInputError('artboard changed during reviewed delivery')
      throw new Error('artboard size changed during export')
    }
    if (hasChanged() || artboardContentRevision(editor, current) !== revision) {
      if (review) throw new CanvasInputError('artboard changed during reviewed delivery')
      throw new Error('artboard content changed during export')
    }
    return current
  }
  try {
    if (review && review.revision !== revision) throw new CanvasInputError('artboard changed since review')
    // Check inside the revision watch: resolving a bundled image can yield to edits.
    const requiredOverflows: { index: number, [edge: string]: number }[] = []
    // Source and copy checks intentionally count hidden layers. Report visibility
    // separately, including unmeasured labels and opacity inherited from groups.
    const visibility: Record<string, number[]> = {}
    const inspected = new Set<TLShapeId>()
    const shortfall = singleLineCheck()
    let overlapsLabel: ReturnType<typeof labelOverlapCheck> | undefined
    let hiddenImage = false
    let detail: ReturnType<typeof checkExportDetail> | undefined
    let imageObstruction: ReturnType<typeof boxObstruction>
    const inspectText = (shape: TextShape, index: number, prefix: 'required_text' | 'row_text') => {
      if (inspected.has(shape.id)) return
      inspected.add(shape.id)
      const flag = (kind: string) => { (visibility[`${prefix}_${kind}`] ??= []).push(index) }
      const isHidden = isLayerHidden(editor, shape)
      if (isHidden) flag('hidden')
      if (!(shape.props.h > 1)) return
      // Row overflow was measured during the revision-bound row check.
      if (prefix === 'required_text') {
        const edges = textBoxOverflow(editor, shape, frame)
        if (edges) requiredOverflows.push({ index, ...edges })
      }
      // Sibling paint checks still need the frame's own stacking context.
      if (isHidden) return
      const { h, line, size } = shape.props
      if (h < Math.floor(2 * line * size) && (shortfall(shape) ?? 0) > 0) flag('wrap_risk')
      const direct = shape.parentId === frame.id
      const obstruction = direct ? boxObstruction(editor, shape, siblings, frame) : undefined
      if (obstruction === 'covered') return flag('covered')
      overlapsLabel ??= labelOverlapCheck(editor, frame)
      if (overlapsLabel(shape.id)) flag('label_overlaps')
      if (!direct) return
      if (typeof obstruction === 'object') {
        if (obstruction.panel) flag('panel_overlaps')
        if (obstruction.image) return flag('image_overlaps')
      }
      if (frame.opacity === 1 && textBoxLowContrast(editor, shape, frame, siblings)) flag('low_contrast')
    }
    const upload = args.required_upload
    const skillImage = args.required_skill_image
    if (upload !== undefined && skillImage !== undefined) throw new CanvasInputError('Require only one image source')
    if (args.keep_visible !== undefined && skillImage === undefined && upload === undefined) {
      throw new CanvasInputError('Export keep_visible requires required_skill_image or required_upload')
    }
    const absent = args.absent_text
    const checkLayers = absent !== undefined || args.required_text !== undefined || skillImage !== undefined || upload !== undefined
    if (checkLayers) {
      const page = editor.getAncestorPageId(frame)
      if (!page) throw new CanvasInputError('Expected an artboard on a page')
      const ids = [frame.id]
      if (absent !== undefined) {
        // A replacement can be correct while an old caption still appears
        // elsewhere. Check the same revision, without deleting hidden variants.
        const hits = await searchFrames(editor, { ids, required_text: absent, exclude_hidden: true }, { id: page })
        if (!('text_coverage' in hits)) throw new CanvasInputError('Could not verify absent_text')
        const { exact, partial } = hits.text_coverage[0]
        const index = exact.findIndex((count: number, i: number) => count || partial[i])
        if (index >= 0) throw new CanvasInputError(
          `absent_text[${index}] still matches a non-hidden text layer. Check the brief and locate it with find_text.`)
      }
      if (args.required_text !== undefined) {
        const exactLayers: TextShape[] = []
        const hits = await searchFrames(editor, { ids, required_text: args.required_text }, { id: page, exactLayers })
        if (!('text_coverage' in hits)) throw new CanvasInputError('Could not verify required_text')
        const counts = hits.text_coverage[0].exact
        const mismatch = counts.findIndex((n: number) => n !== 1)
        if (mismatch >= 0) {
          throw new CanvasInputError(`required_text[${mismatch}] matched ${counts[mismatch]} whole layers. Check the artboard and copy.`)
        }
        exactLayers.forEach((shape, index) => inspectText(shape, index, 'required_text'))
      }
      if (upload !== undefined || skillImage !== undefined) {
        let matches: TLShapeId[]
        if (upload !== undefined) {
          checkAttachedImage(args, upload)
          const src = viewUrl(refFromUrl(args._attached_image))
          matches = [...editor.getShapeAndDescendantIds(ids)].filter(id => {
            const shape = editor.getShape(id)
            return shape && matchesImageSource(editor, shape, src)
          })
        } else {
          const hits = await searchFrames(editor, { ids, find_skill_image: skillImage }, { id: page })
          matches = 'image_hits' in hits ? hits.image_hits[0].ids : []
        }
        if (matches.length !== 1) {
          const key = upload !== undefined ? 'required_upload' : 'required_skill_image'
          throw new CanvasInputError(`Expected exactly one ${key} layer. Check the artboard and image source.`)
        }
        const layer = shapeOf(editor, matches[0])
        hiddenImage = isLayerHidden(editor, layer)
        detail = args.keep_visible === undefined ? undefined
          : checkExportDetail(editor, frame, layer.id, args.keep_visible)
        if (!hiddenImage && layer.type === 'image' && layer.parentId === frame.id) {
          imageObstruction = boxObstruction(editor, layer, siblings, frame, detail)
        }
      }
      currentFrame()
    }
    // The server has matched these IDs to complete rows. Values can repeat,
    // so index cells by the caller's selection, not text or display order.
    const cells = args._row_text_ids
    if (cells !== undefined) {
      if (!Array.isArray(cells) || !cells.length || cells.length > 36) throw new CanvasInputError('Invalid row selection')
      cells.forEach((id, index) => {
        const cell = typeof id === 'string' ? editor.getShape(id as TLShapeId) : undefined
        if (cell?.type !== TEXT || cell.parentId !== frame.id || !(cell.props.h > 1)) {
          throw new CanvasInputError('Row selection changed. Recheck the artboard before export.')
        }
        inspectText(cell, index, 'row_text')
      })
    }
    const { blob } = await exportImage(editor, [frame.id], {
      format: 'png', scale: 1, pixelRatio: 1, background: args.background === true,
    })
    const image = await createImageBitmap(blob)
    const matches = image.width === width && image.height === height
    image.close()
    if (!matches) throw new Error('exported PNG dimensions do not match the artboard')
    const digest = bytesToHex(sha256(new Uint8Array(await blob.arrayBuffer())))
    if (review && digest !== review.sha256) throw new CanvasInputError('rendered PNG differs from the reviewed artboard')
    currentFrame()
    // These checks belong to this request, not to the saved canvas metadata.
    const checks = {
      ...visibility,
      ...(absent !== undefined && { absent_text_checked: absent.length }),
      ...(upload !== undefined && { upload_checked: upload }),
      ...(hiddenImage && (upload !== undefined ? { required_upload_hidden: true } : { required_skill_image_hidden: true })),
      ...(imageObstruction === 'outside' && { required_image_outside: true }),
      ...(imageObstruction === 'covered' && { required_image_covered: true }),
      ...(imageObstruction === 'detail' && { required_detail_covered: true }),
      ...(requiredOverflows.length && { required_text_overflows: requiredOverflows }),
      ...(imageObstruction === 'detail_overlap' && { required_detail_overlap: true }),
      ...(detail && { detail_checked: true, detail_crop: detail.crop }),
    }
    const delivery = { width, height, format: 'png', content_revision: revision, sha256: digest,
      ...(checkLayers && { layers_checked: true }) }
    if (review) {
      const saved = await fetch(review.url, {
        cache: 'no-store', credentials: 'same-origin', mode: 'same-origin', redirect: 'error',
      })
      if (!saved.ok || bytesToHex(sha256(new Uint8Array(await saved.arrayBuffer()))) !== digest) {
        throw new CanvasInputError('saved PNG differs from the reviewed artboard')
      }
      currentFrame()
      return { id: frame.id, status: 'done', ...delivery, url: review.url, ...checks }
    }
    const name = frame.props.name.replace(/[\\/:*?"<>|\u0000-\u001f\u007f]/g, '_').trim().replace(/^\.+/, '') || 'artboard'
    // Identical artwork on separately named or duplicated boards must remain independently downloadable.
    const board = bytesToHex(sha256(new TextEncoder().encode(frame.id))).slice(0, 16)
    const url = viewUrl(await uploadImage(blob, `${Array.from(name).slice(0, 36).join('')}-${board}-${digest}.png`))
    const current = currentFrame()
    const saved = { ...delivery, url }
    editor.updateShape<TLFrameShape>({ id: frame.id, type: 'frame', meta: { ...current.meta, exported: saved } })
    if ((!chat || chatIdAtom.get() === chat) && editor.getAncestorPageId(current) === editor.getCurrentPageId() &&
        !editor.isShapeHidden(current) && current.opacity > 0) {
      const bounds = editor.getShapePageBounds(current)
      if (bounds) fitDelivery(editor, bounds)
    }
    return { id: frame.id, status: 'done', ...saved, ...checks }
  } finally {
    dispose()
  }
}

// A single pen path keeps the shaft and head together through editing and export.
async function addArrow(editor: Editor, args: Args) {
  const { x, y, end_x: ex, end_y: ey, bend = 0, stroke = '#333333', stroke_width: strokeWidth = 4 } = args
  const allowed = ['kind', 'frame', 'x', 'y', 'end_x', 'end_y', 'bend', 'stroke', 'stroke_width']
  if (Object.keys(args).some(k => !allowed.includes(k)) ||
      ![x, y, ex, ey].every(v => Number.isFinite(v) && Math.abs(v) <= 100000) ||
      !Number.isFinite(strokeWidth) || strokeWidth < 1 || strokeWidth > 64 ||
      typeof stroke !== 'string' || !/^#[0-9a-f]{6}$/i.test(stroke)) {
    throw new CanvasInputError('invalid arrow coordinates or style')
  }
  const length = Math.hypot(ex - x, ey - y)
  if (length < 4 || !Number.isFinite(bend) || Math.abs(bend) > length / 2) {
    throw new CanvasInputError('arrow needs length >= 4 and |bend| <= half its length')
  }
  const paper = await loadPaper()
  const frame = typeof args.frame === 'string' ? editor.getShape(args.frame as TLShapeId) : undefined
  if (frame?.type !== 'frame' || editor.getAncestorPageId(frame) !== editor.getCurrentPageId() ||
      editor.isShapeOrAncestorLocked(frame) || editor.getIsReadonly()) {
    throw new CanvasInputError('arrow needs an editable frame on this page')
  }
  // A quadratic reaches half its control point offset at t=0.5.
  const start = new paper.Point(x, y)
  const tip = new paper.Point(ex, ey)
  const control = start.add(tip).divide(2).add(new paper.Point(y - ey, ex - x).multiply(2 * bend / length))
  // Split just before the tip so its editable anchor is unique.
  const t = 1 - Math.min(length / 4, strokeWidth * 5) / (2 * control.getDistance(tip))
  const mid = start.add(control.subtract(start).multiply(t))
  const right = control.add(tip.subtract(control).multiply(t))
  const base = mid.add(right.subtract(mid).multiply(t))
  const side = new paper.Point(base.y - tip.y, tip.x - base.x).multiply(0.55)
  const path = new paper.Path({ insert: false })
  path.moveTo(start)
  path.quadraticCurveTo(mid, base)
  path.lineTo(base.add(side))
  path.lineTo(tip)
  path.lineTo(base.subtract(side))
  path.lineTo(base)
  const { x: left, y: top, w, h, d } = normalized(paper, path)
  const id = createShapeId()
  if (!editor.canCreateShapes([id])) throw new CanvasInputError('page shape limit reached')
  editor.createShape<VectorShape>({
    id, type: VECTOR, parentId: frame.id, x: left, y: top,
    props: { kind: 'path', w, h, d, fill: '#00000000', stroke, strokeWidth },
  })
  if (editor.getShape(id)?.parentId !== frame.id) {
    editor.deleteShapes([id])
    throw new CanvasInputError('could not place arrow in frame')
  }
  return { id }
}

function addVectorShape(editor: Editor, args: Args, frame?: TLFrameShape) {
  if (!frame && args.kind === 'arrow') return addArrow(editor, args)
  if (['end_x', 'end_y', 'bend', 'stroke_width'].some(k => k in args)) throw new CanvasInputError('arrow fields require kind arrow')
  const kinds = ['rect', 'ellipse', 'polygon', 'star']
  if (!kinds.includes(args.kind)) throw new Error(`kind must be one of ${kinds.join(', ')}`)
  if (args.items !== undefined) return addVectorBatch(editor, args)
  const id = createShapeId()
  const center = editor.getViewportPageBounds().center
  const { gradient } = args
  editor.createShape<VectorShape>({
    id, type: VECTOR, ...(frame ? { parentId: frame.id } : {}), x: Number(args.x ?? center.x), y: Number(args.y ?? center.y),
    props: {
      kind: args.kind, w: Number(args.width) || 200, h: Number(args.height) || 200,
      ...(args.fill ? { fill: String(args.fill) } : {}),
      ...(gradient ? {
        fillType: gradient.type, stops: gradient.stops,
        ...(gradient.angle !== undefined ? { angle: gradient.angle } : {}),
      } : {}),
      stroke: args.stroke ? String(args.stroke) : '',
      ...(args.sides ? { sides: Number(args.sides) } : {}),
    },
  })
  if (frame) {
    if (editor.getShape(id)?.parentId !== frame.id) {
      editor.deleteShapes([id])
      throw new CanvasInputError('could not place gradient in frame')
    }
  } else if (args.frame) {
    editor.reparentShapes([id], shapeOf(editor, args.frame).id)
    editor.updateShape({ id, type: VECTOR, x: Number(args.x ?? GAP), y: Number(args.y ?? GAP) })
  }
  return { id }
}

function searchFrames(editor: Editor, args: Args, owningPage?: { id: string, exactLayers?: TextShape[] }) {
  const { ids, find_text: query, find_skill_image: image, required_text: required } = args
  const key = required !== undefined ? 'required_text' : image !== undefined ? 'find_skill_image' : 'find_text'
  const width = args.preview_width
  const excludeHidden = args.exclude_hidden
  if (excludeHidden !== undefined && (typeof excludeHidden !== 'boolean' || key === 'find_skill_image')) {
    throw new CanvasInputError('Use exclude_hidden with find_text or required_text')
  }
  const filterInfo = excludeHidden ? { exclude_hidden: true } : {}
  if (width !== undefined && (key === 'find_skill_image' || !Number.isInteger(width) || width < 64 || width > 512)) {
    throw new CanvasInputError('Use preview_width (64–512 px) with find_text or required_text')
  }
  if (!Array.isArray(ids) || !ids.length || ids.length > 12 || new Set(ids).size !== ids.length ||
      Object.keys(args).some(field => !['ids', 'page', key, 'preview_width', 'exclude_hidden'].includes(field))) {
    throw new CanvasInputError(`Use ${key} with 1–12 distinct frame ids and optional page`)
  }
  const page = owningPage ?? pageOf(editor, args.page)
  function frameOnPage(id: unknown) {
    const frame = typeof id === 'string' ? editor.getShape(id as TLShapeId) : undefined
    if (frame?.type !== 'frame' || editor.getAncestorPageId(frame) !== page.id) {
      throw new CanvasInputError('Expected frames on the requested page')
    }
    return frame
  }
  function previewFont(shape: TextShape, query: string, frame: TLFrameShape) {
    // Use the artboard itself, not its rotated page bounds or the editor zoom.
    const { rich, size: base } = shape.props
    const font = rich ? richText.matchedFontSize(rich, query, base) : base
    if (!Number.isFinite(font) || font <= 0) {
      throw new CanvasInputError('Cannot estimate matching font size. Inspect with view_canvas at thumbnail_width')
    }
    const size = font * width / frame.props.w
    if (!Number.isFinite(size) || size <= 0) throw new CanvasInputError('Invalid text or frame size')
    return Number(size.toPrecision(4))
  }
  if (required !== undefined) {
    if (!Array.isArray(required) || !required.length || required.length > 12 ||
        required.some(value => typeof value !== 'string' || !value.trim() || value.length > 128) ||
        new Set(required).size !== required.length) {
      throw new CanvasInputError('Use 1–12 distinct nonblank strings of up to 128 UTF-16 units each')
    }
    // One traversal per frame. Count matching layers, not occurrences within a layer.
    const coverage = ids.map((id: unknown) => {
      const frame = frameOnPage(id)
      const exact = required.map(() => 0)
      const partial = required.map(() => 0)
      const sizes = width === undefined ? undefined : required.map((): number | null => null)
      for (const child of editor.getShapeAndDescendantIds([frame.id])) {
        const shape = editor.getShape(child)
        if (shape?.type !== TEXT || (excludeHidden && isLayerHidden(editor, shape))) continue
        const { rich, text } = shape.props
        const copy = rich ? richText.plainOf(rich) : text
        required.forEach((value, i) => {
          if (copy === value) {
            exact[i]++
            if (sizes) sizes[i] = Math.min(sizes[i] ?? Infinity, previewFont(shape, value, frame))
            if (owningPage?.exactLayers) owningPage.exactLayers[i] = shape
          } else if (copy.includes(value)) partial[i]++
        })
      }
      return { frame: frame.id, exact, partial, ...(sizes && { font_px: sizes }) }
    })
    const result = { page: page.id, required_text: required, text_coverage: coverage, ...filterInfo,
      ...(width !== undefined && { preview_width: width }) }
    if (!textPageFits(result)) throw new CanvasInputError('Check fewer frames or required strings at once')
    return result
  }
  function scan(matches: (shape: TLShape) => boolean) {
    const shortfall = singleLineCheck()
    const hits = ids.map((id: unknown) => {
      const frame = frameOnPage(id)
      const fontPx: Record<string, number> = {}
      const missing: Record<string, number> = {}
      let nearest: { id: TLShapeId; side: string; gap_px: number } | undefined
      const layers = [...editor.getShapeAndDescendantIds([frame.id])].filter(child => {
        const shape = editor.getShape(child)
        if (!shape || !matches(shape) || (excludeHidden && isLayerHidden(editor, shape))) return false
        if (width !== undefined && shape.type === TEXT) {
          fontPx[child] = previewFont(shape, query, frame)
          const edges = textBoxOverhang(editor, shape, frame)
          // Keep hidden matches for copy audits, but don't let an unused
          // variant steer a thumbnail review away from the printed label.
          if (edges && (excludeHidden || !isLayerHidden(editor, shape))) {
            const extra = shortfall(shape)
            if (extra !== undefined) missing[child] = Number((extra * width / frame.props.w).toPrecision(4))
            for (const [side, over] of Object.entries(edges)) {
              const gap = -over * width / frame.props.w
              if (Number.isFinite(gap) && (!nearest || gap < nearest.gap_px)) {
                nearest = { id: child, side, gap_px: gap }
              }
            }
          }
        }
        return true
      })
      if (nearest) nearest.gap_px = Number(nearest.gap_px.toPrecision(4))
      return { frame: frame.id, ids: layers, ...(width !== undefined ? { font_px: fontPx } : {}),
        ...(Object.keys(missing).length && { single_line_shortfall_px: missing }),
        ...(nearest && { nearest_edge: nearest }) }
    })
    const result = image === undefined
      ? { page: page.id, text_hits: hits, ...filterInfo, ...(width !== undefined ? { preview_width: width } : {}) }
      : { page: page.id, skill_image: image, image_hits: hits }
    // Drop optional widths before the existing edge and font checks.
    if (width !== undefined && !textPageFits(result)) {
      for (const hit of hits) delete hit.single_line_shortfall_px
      if (!textPageFits(result)) for (const hit of hits) delete hit.nearest_edge
    }
    if (!textPageFits(result)) throw new CanvasInputError('Search fewer frames or use a more specific reference')
    return result
  }
  if (image !== undefined) {
    if (!image || typeof image.id !== 'string' || !image.id || typeof image.path !== 'string' || !image.path ||
        Object.keys(image).some(k => k !== 'id' && k !== 'path')) {
      throw new CanvasInputError('find_skill_image needs an installed skill id and image path')
    }
    // Resolve the current installation on each check. Names, crops and duplicated
    // layers cannot identify the asset. Never fetch pixels or follow remote URLs.
    return skillImageSource(image.id, image.path).then(ref => {
      const source = viewUrl(ref)
      return scan(shape => matchesImageSource(editor, shape, source))
    })
  }
  if (typeof query !== 'string' || !query.trim() || query.length > 512) {
    throw new CanvasInputError('Use find_text with a nonblank phrase of up to 512 UTF-16 units')
  }
  return scan(shape => {
    if (shape.type !== TEXT) return false
    const { text, rich } = shape.props
    return (rich ? richText.plainOf(rich) : text).includes(query)
  })
}

// Use the toolbar's exact download bytes (including any UTF-8 marker).
// Neither serialize the preview frame nor hand authored markup to the agent.
async function inspectHtmlDownload(editor: Editor, args: Args) {
  const ids = args.ids
  if (args.html_download !== true || !Array.isArray(ids) || ids.length !== 1 || typeof ids[0] !== 'string'
    || (args.page !== undefined && (typeof args.page !== 'string' || !args.page.trim()))
    || Object.keys(args).some(key => !['page', 'ids', 'html_download'].includes(key))) {
    throw new CanvasInputError('Use html_download=true with one HTML id and optional page only')
  }
  const page = pageOf(editor, args.page)
  const id = ids[0] as TLShapeId
  const layer = editor.getShape(id)
  if (layer?.type !== HTML || !editor.getPageShapeIds(page.id).has(id)) {
    throw new CanvasInputError('Expected one HTML layer on the requested page')
  }
  const blob = htmlDownload(layer.props.html)
  const bytes = new Uint8Array(await blob.arrayBuffer())
  if (editor.getShape(id) !== layer || !editor.getPageShapeIds(page.id).has(id)) {
    throw new CanvasInputError('HTML layer changed during inspection. Read it again.')
  }
  return { page: page.id, html_download: { id, bytes: bytes.length, sha256: bytesToHex(sha256(bytes)) } }
}

export const LAYOUT_HANDLERS: Record<string, Handler> = {
  get_canvas: (editor, args) => {
    if (args.html_download !== undefined) return inspectHtmlDownload(editor, args)
    const exportIds = Array.isArray(args.export_revisions_for) ? args.export_revisions_for : null
    const verifyTexts = Array.isArray(args._verify_texts) ? args._verify_texts : null
    if (args.find_text !== undefined || args.find_skill_image !== undefined || args.required_text !== undefined) {
      return searchFrames(editor, args)
    }
    if (args.compare_text_to !== undefined) {
      const source = args.compare_text_to
      const targets = args.ids
      if (typeof source !== 'string' || !Array.isArray(targets) || !targets.length || targets.length > 12 ||
          new Set([source, ...targets]).size !== targets.length + 1 || args.text_offset !== undefined ||
          args.offset !== undefined || exportIds || verifyTexts) {
        throw new CanvasInputError('Use compare_text_to with 1–12 other distinct text ids and no pagination or revisions')
      }
      const page = pageOf(editor, args.page)
      const members = editor.getPageShapeIds(page.id)
      const read = (id: unknown) => {
        const shape = typeof id === 'string' ? editor.getShape(id as TLShapeId) : undefined
        if (shape?.type !== TEXT || !members.has(shape.id)) {
          throw new CanvasInputError('Expected editable text layers on the requested page')
        }
        const { text, rich } = shape.props
        return rich ? richText.plainOf(rich) : text
      }
      const reference = read(source)
      const shapes = targets.map((id: string) => {
        const copy = read(id)
        const summary = { id, type: TEXT, text_matches: copy === reference }
        if (summary.text_matches) return summary
        let i = 0
        while (i < Math.min(reference.length, copy.length) && reference[i] === copy[i]) i++
        // A differing low surrogate must point back to the start of the character.
        return { ...summary, first_difference: Math.min(textBoundary(copy, i), textBoundary(reference, i)) }
      })
      const result = { page: page.id, text_source: source, shapes }
      if (!textPageFits(result)) throw new CanvasInputError('Compare fewer text layers at a time')
      return result
    }
    if (args.text_offset !== undefined) {
      const start = args.text_offset
      if (!Number.isSafeInteger(start) || start < 0 || !Array.isArray(args.ids) || args.ids.length !== 1 ||
          exportIds || verifyTexts || (args.offset !== undefined && args.offset !== 0)) {
        throw new CanvasInputError('Use a non-negative text_offset with one editable text id and no other pagination or revisions')
      }
      const page = pageOf(editor, args.page)
      const shape = typeof args.ids[0] === 'string' ? editor.getShape(args.ids[0] as TLShapeId) : undefined
      if (shape?.type !== TEXT || !editor.getPageShapeIds(page.id).has(shape.id)) {
        throw new CanvasInputError('Expected one editable text layer on the requested page')
      }
      const { rich, text } = shape.props
      const copy = rich ? richText.plainOf(rich) : text
      if (start > copy.length || textBoundary(copy, start) !== start) {
        throw new CanvasInputError('Invalid text_offset. Restart at 0 and follow next_text_offset')
      }
      return fitTextPage(copy, start, 3000, end => ({
        page: page.id,
        shapes: [{
          id: shape.id, type: TEXT, text: copy.slice(start, end), text_offset: start, text_length: copy.length,
          ...(end < copy.length ? { next_text_offset: end } : {}),
        }],
      }), 'Text layer metadata exceeds the tool result limit')
    }
    if (exportIds || verifyTexts) {
      const frames = [...new Set(exportIds ?? [])].slice(0, MAX_SHAPES).flatMap((id) => {
        const frame = typeof id === 'string' ? editor.getShape(id as TLShapeId) : undefined
        return frame?.type === 'frame' ? [frame] : []
      })
      const exportRevisions = Object.fromEntries(frames.map((frame) => [frame.id, {
        width: frame.props.w, height: frame.props.h, content_revision: artboardContentRevision(editor, frame),
      }]))
      return {
        export_revisions: exportRevisions,
        shapes: frames.map((frame) => ({ id: frame.id, type: frame.type, width: frame.props.w, height: frame.props.h })),
        ...(verifyTexts ? { verified_text_ids: verifyTexts.slice(0, MAX_SHAPES).flatMap((item) => {
          if (typeof item?.id !== 'string' || typeof item.text !== 'string') return []
          const shape = editor.getShape(item.id as TLShapeId)
          if (shape?.type !== TEXT) return []
          if (!frames.some(frame => (item.frame_id === undefined || item.frame_id === frame.id) &&
              editor.hasAncestor(shape, frame.id))) return []
          const { text, rich } = (shape as TextShape).props
          return (rich ? richText.plainOf(rich) : text) === item.text ? [shape.id] : []
        }) } : {}),
      }
    }
    const page = pageOf(editor, args.page)
    const ids = [...editor.getPageShapeIds(page.id)]
    const offset = args.offset === undefined ? 0 : args.offset
    if (!Number.isSafeInteger(offset) || offset < 0) throw new CanvasInputError('offset must be a non-negative integer')
    if (args.ids !== undefined && (!Array.isArray(args.ids) || args.ids.some((id: unknown) => typeof id !== 'string'))) {
      throw new CanvasInputError('ids must be an array of strings')
    }
    const wanted = args.ids ? new Set(args.ids) : null
    const matches = toPageShapes(editor, ids).filter(s => s.type !== COMMENT && (!wanted || wanted.has(s.id)))
    const shapes = matches.slice(offset, offset + MAX_SHAPES).map(s => describe(editor, s))
    const next = offset + shapes.length
    const kit = linkedKit(editor.getDocumentSettings().meta.brandKit)
    return {
      project: editor.getDocumentSettings().name || undefined,
      pages: editor.getPages().map((p) => ({ id: p.id, name: p.name, current: p.id === editor.getCurrentPageId() })),
      page: page.id,
      shapes,
      ...(next < matches.length ? { truncated: true, next_offset: next } : {}),
      selection: editor.getSelectedShapeIds(),
      brand_kit: kit ? { id: kit.id, name: kit.name } : null,
    }
  },
  view_canvas: async (editor, args) => {
    if (args.skill_image !== undefined || args._attached_image !== undefined) return viewSourceImage(args)
    if (args.crop !== undefined) return viewCanvasCrop(editor, args)
    const ids = Array.isArray(args.ids) && args.ids.length ? args.ids.map((id: string) => shapeOf(editor, id).id) : [...editor.getCurrentPageShapeIds()]
    if (!ids.length) throw new Error('the page is empty')
    const shapes = toPageShapes(editor, ids)
    const bounds = Box.Common(shapes.map((s) => editor.getShapePageBounds(s)!))
    const source = args.ids?.length === 1 && shapes.length === 1 ? previewSource(editor, shapes[0]) : {}
    const maxPx = Math.max(1, Math.min(2048, Math.floor(Number(args.max_px) || VIEW_MAX_PX)))
    // Retain up to 2x detail on small placements when the requested budget allows it.
    const scale = Math.min(2, maxPx / Math.max(bounds.w, bounds.h))
    const { blob } = await exportImage(editor, ids, { format: 'png', background: true, scale, pixelRatio: 1 })
    // Export can trim whitespace or include strokes. Measure the actual PNG before reporting its size.
    const image = await createImageBitmap(blob)
    try {
      const fit = Math.min(1, maxPx / Math.max(image.width, image.height))
      const width = Math.max(1, Math.round(image.width * fit))
      const height = Math.max(1, Math.round(image.height * fit))
      let preview = blob
      if (fit < 1) {
        const canvas = document.createElement('canvas')
        canvas.width = width
        canvas.height = height
        canvas.getContext('2d')!.drawImage(image, 0, 0, width, height)
        preview = await canvasBlob(canvas, 'image/png')
      }
      return {
        ...source, width, height,
        bounds: { x: Math.round(bounds.x), y: Math.round(bounds.y), width: Math.round(bounds.w), height: Math.round(bounds.h) },
        png: await blobBase64(preview),
      }
    } finally {
      image.close()
    }
  },
  brand_kits: (editor) => {
    const linked = linkedKit(editor.getDocumentSettings().meta.brandKit)
    return {
      linked: linked?.id ?? null,
      items: libraryAtom.get().map((k) => ({ id: k.id, kind: k.kind, name: k.name, summary: describeItem(k), images: itemImages(k) })),
    }
  },
  place_html: (editor, args, _onError, chat) => {
    const source = String(args.html)
    let checked: number | undefined
    let actions: number | undefined
    const required = args.required_navigation
    if (required !== undefined && args.check_navigation !== true) {
      throw new CanvasInputError('required_navigation needs check_navigation=true')
    }
    let tables: ReturnType<typeof checkPageTables> | undefined
    let copy: ReturnType<typeof checkPageCopy> | undefined
    try {
      if (args.required_actions !== undefined || args.check_navigation === true || args.table_ids !== undefined || args.copy_languages !== undefined) {
        const page = parseCheckedPage(source)
        if (args.required_actions !== undefined) actions = checkPageActions(page, args.required_actions)
        if (args.copy_languages !== undefined) copy = checkPageCopy(page, args.copy_languages, args._copy_rows)
        if (args.check_navigation === true) checked = checkPageNavigation(page, required)
        if (args.table_ids !== undefined) {
          if (args.check_table_header && typeof args._table_header !== 'string') {
            throw new Error('Table header check requires a current CSV header. Refresh the agent.')
          }
          tables = checkPageTables(page, args.table_ids, args._table_rows, args._table_header)
        }
      }
    } catch (e) {
      throw new CanvasInputError(e instanceof Error ? e.message : 'Cannot check page')
    }
    const place = (html: string) => {
      const id = placeHtml(editor, html, String(args.name ?? t('botCommands.webPage')))
      // A frame under the viewport center can capture a new shape. Tool coordinates are page-local.
      editor.reparentShapes([id], editor.getCurrentPageId())
      editor.updateShape<HtmlShape>({
        id, type: HTML,
        ...(args.x != null ? { x: Number(args.x) } : {}),
        ...(args.y != null ? { y: Number(args.y) } : {}),
        props: { ...(args.width ? { w: Number(args.width) } : {}), ...(args.height ? { h: Number(args.height) } : {}) },
      })
      if (chat && args.x == null && args.y == null) placeInChatFrame(editor, id, chat)
      return { id, ...tables, ...copy, ...(actions !== undefined && { checked_actions: actions }),
        ...(checked !== undefined && { checked_links: checked }),
        ...(args.required_actions && actions === undefined && { action_style_review: true }),
        ...(args.check_navigation === true && checked === undefined && { navigation_style_review: true }),
        ...(required && checked !== undefined && { navigation_checked: true }),
        ...(required?.link_ids && checked !== undefined && { link_ids_checked: true }) }
    }
    if (args.skill_images === undefined) return place(source)
    const page = editor.getCurrentPageId()
    return embedPageImages(source, args.skill_images).then(({ html, checked }) => {
      if (editor.getCurrentPageId() !== page || editor.getIsReadonly() || (chat && chatIdAtom.get() !== chat)) {
        throw new CanvasInputError('Page changed while preparing skill images')
      }
      return { ...place(html), embedded_images: args.skill_images.length, ...(checked && { image_ids_checked: true }) }
    }, error => {
      throw new CanvasInputError(error instanceof Error ? error.message : 'Cannot embed skill images')
    })
  },
  create_slides: (editor, args, onError) => {
    if (!Array.isArray(args.slides) || !args.slides.length) throw new Error('slides must be a non-empty array')
    const before = new Set(editor.getCurrentPageShapeIds())
    const ids = buildSlides(editor, String(args.title ?? t('botCommands.presentation')), args.slides.map((s: Args) => ({
      title: String(s.title ?? ''), bullets: Array.isArray(s.bullets) ? s.bullets.map(String) : [], image: s.image ? String(s.image) : undefined,
    })), onError)
    const frames = [...editor.getCurrentPageShapeIds()].filter((id) => !before.has(id) && editor.getShape(id)?.type === 'frame')
    return { frames, ids, note: ids.length ? 'images are generating: call wait_generation with ids' : undefined }
  },
  add_text: (editor, args) => {
    if (typeof args.text !== 'string') throw new CanvasInputError('add_text requires text as a string')
    const frame = args.frame === undefined ? undefined : editableShape(editor, args.frame)
    if (frame && frame.type !== 'frame') throw new CanvasInputError('destination must be a frame')
    const id = newShapeId(editor)
    const origin = frame ? { x: GAP, y: GAP } : editor.getViewportPageBounds().center
    editor.createShape<TextShape>({
      id, type: TEXT, ...(frame && { parentId: frame.id }),
      x: Number(args.x ?? origin.x), y: Number(args.y ?? origin.y), props: textProps(args),
    })
    return { id }
  },
  add_shape: (editor, args) => addVectorShape(editor, args),
  add_gradient_shape: (editor, args) => {
    const frame = typeof args.frame === 'string' ? editor.getShape(args.frame as TLShapeId) : undefined
    if (frame?.type !== 'frame' || editor.getAncestorPageId(frame) !== editor.getCurrentPageId() ||
        editor.isShapeOrAncestorLocked(frame) || editor.getIsReadonly()) {
      throw new CanvasInputError('destination must be a frame editable on this page')
    }
    return addVectorShape(editor, args, frame)
  },
  create_frame: (editor, args) => {
    const { width: w, height: h, children = [] } = args
    if (![w, h].every(n => Number.isFinite(n) && n > 0)) throw new CanvasInputError('expected positive width and height')
    if (!Array.isArray(children)) throw new CanvasInputError('children must be an array of shape ids')
    // Resolve every reference first. A failed lookup must not leave an empty frame behind.
    const ids = children.map(child => editableShape(editor, child).id)
    const id = newShapeId(editor)
    const center = editor.getViewportPageBounds().center
    editor.createShape<TLFrameShape>({
      id, type: 'frame', ...(ids.length && { parentId: editor.getCurrentPageId() }),
      x: Number(args.x ?? center.x - w / 2), y: Number(args.y ?? center.y - h / 2),
      props: { w, h, name: String(args.name ?? t('common.artboard')) },
    })
    if (ids.length) editor.reparentShapes(ids, id)
    return { id }
  },
  place_image: (editor, args) => {
    if (args.skill_image !== undefined || args._attached_image !== undefined) return placeSourceImage(editor, args)
    const source = typeof args.id === 'string' ? editor.getShape(args.id as TLShapeId) : undefined
    const asset = source?.type === 'image' && source.props.assetId ? editor.getAsset(source.props.assetId) : undefined
    if (source?.type !== 'image' || asset?.type !== 'image' || !asset.props.src) throw new Error('source must be an image with an available canvas asset')
    const { frame, x, y, props, metrics } = imagePlacement(editor, args, asset.props)
    const id = createShapeId()
    editor.createShape<TLImageShape>({
      id, type: 'image', parentId: frame.id, x, y,
      props: { ...props, assetId: asset.id, altText: source.props.altText },
    })
    return { id, ...metrics }
  },
  export_artboard: (editor, args, _onError, chat) => {
    if ('_verified_reviewed_artboard' in args) {
      throw new CanvasInputError('reviewed delivery requires the updated server')
    }
    return exportArtboard(editor, args, chat)
  },
  deliver_reviewed_artboard: (editor, args, _onError, chat) => {
    const review = args._verified_reviewed_artboard
    const digest = /^[a-f0-9]{64}$/
    if (typeof review?.url !== 'string' || !review.url.startsWith('/api/view?') ||
        typeof review.revision !== 'string' || !digest.test(review.revision) ||
        typeof review.sha256 !== 'string' || !digest.test(review.sha256)) {
      throw new CanvasInputError('reviewed delivery requires a verified preview')
    }
    return exportArtboard(editor, args, chat, review)
  },
  update_shapes: (editor, args) => {
    if (!Array.isArray(args.updates)) throw new Error('updates must be an array')
    const updates = (args.updates as Args[]).map((u) => {
      const shape = shapeOf(editor, u.id)
      if ((u.x !== undefined && !Number.isFinite(u.x)) || (u.y !== undefined && !Number.isFinite(u.y))) {
        throw new CanvasInputError('x and y must be finite page coordinates')
      }
      if (u.font_size !== undefined && (!Number.isFinite(u.font_size) || u.font_size <= 0)) {
        throw new Error('font_size must be a finite positive number')
      }
      if (shape.type === TEXT && u.width != null && (!Number.isFinite(u.width) || u.width <= 0)) {
        throw new CanvasInputError('text width must be a finite positive number')
      }
      const textStyle = {
        ...(u.font_size !== undefined ? { size: u.font_size } : {}),
        ...textStyleProps(u),
      }
      if (u.text_stroke !== undefined && (shape.type !== TEXT || editor.getIsReadonly() ||
          editor.isShapeOrAncestorLocked(shape) || editor.getAncestorPageId(shape) !== editor.getCurrentPageId())) {
        throw new CanvasInputError('text_stroke updates require an editable text shape on this page')
      }
      // An outline changes paint, not text metrics.
      const restyle = Object.keys(textStyle).some(key => key !== 'stroke')
      if (shape.type !== TEXT) {
        if (u.text != null || u.align !== undefined) throw new CanvasInputError(t('err.editableTextRequired'))
        if (restyle) throw new Error('font, font_size, font_weight, line_height and letter_spacing require an editable text shape')
      }
      return { u, id: shape.id, textStyle, restyle }
    })
    const updated: string[] = []
    editor.run(() => {
      for (const { u, id, textStyle, restyle } of updates) {
        if (u.frame !== undefined) editor.reparentShapes([id], u.frame ? shapeOf(editor, u.frame).id : editor.getCurrentPageId())
        const current = editor.getShape(id)!
        // A rotated layer's bounding box can start far from its origin.
        // Read the current page origin after reparenting or earlier moves in the batch.
        const point = u.x != null || u.y != null
          ? editor.getPointInParentSpace(id, {
            x: u.x ?? editor.getShapePageTransform(id).e,
            y: u.y ?? editor.getShapePageTransform(id).f,
          })
          : null
        const props: Record<string, unknown> = { ...textStyle }
        if (u.width != null && 'w' in current.props) props.w = Number(u.width)
        if (u.height != null && 'h' in current.props) props.h = Number(u.height)
        if (u.name != null && current.type === 'frame') props.name = String(u.name)
        if (current.type === TEXT) {
          const replace = u.text != null && String(u.text) !== current.props.text
          let rich = current.props.rich
          if (replace) {
            props.text = String(u.text)
            if (rich) rich = richText.reviseInlineText(rich, String(u.text))
          }
          if (rich) rich = richText.inheritTextStyle(rich, { ...textStyle, color: u.color })
          if (rich !== current.props.rich) props.rich = rich
          if (u.width != null) props.autoSize = false
          // Re-measure wrapped text even when its frame is offscreen.
          if (replace || restyle || u.width != null) props.h = 1
        }
        if (u.color != null && current.type === TEXT) props.color = String(u.color)
        if (u.color != null && current.type === VECTOR) props.fill = String(u.color)
        editor.updateShape({
          id, type: current.type,
          ...(point ? { x: point.x, y: point.y } : {}),
          ...(u.rotation != null ? { rotation: (Number(u.rotation) * Math.PI) / 180 } : {}),
          ...(u.opacity != null ? { opacity: Number(u.opacity) } : {}),
          ...(Object.keys(props).length ? { props } : {}),
        })
        updated.push(id)
      }
    })
    return { updated }
  },
  delete_shapes: (editor, args) => {
    const ids = (args.ids ?? []).map((id: string) => shapeOf(editor, id).id)
    editor.deleteShapes(ids)
    return { deleted: ids }
  },
  focus: (editor, args) => {
    const shapes = (args.ids ?? []).map((id: string) => shapeOf(editor, id))
    const page = shapes[0] && editor.getAncestorPageId(shapes[0])
    if (page) editor.setCurrentPage(page)
    editor.select(...shapes.map((s: TLShape) => s.id))
    editor.zoomToSelection({ animation: { duration: 200 } })
    return { selected: shapes.map((s: TLShape) => s.id) }
  },
  memory: async (_editor, args) => {
    if (settingsAtom.get()['memory-enabled'] === false && args.action !== 'forget') throw new Error('the user turned memory off; do not read or save memories')
    if (args.action === 'list') return { memories: memoryAtom.get().map((m) => ({ text: m.text, category: m.category ?? 'about' })) }
    if (args.action === 'add') {
      // #423: dedupe before write (same fact → skip, changed fact → update); one row per turn is merged server-side
      const r = await upsertMemory([{ text: String(args.text ?? ''), category: args.category }], t('botCommands.chat'))
      const written = [...r.added, ...r.updated.map((u) => u.memory)]
      return {
        saved: true, added: args.text, memory_ids: written.map((m) => m.id), updated_ids: r.updated.map((u) => u.memory.id), texts: written.map((m) => m.text),
        ...(r.updated.length ? { updated: r.updated.map((u) => `${u.old} → ${u.memory.text}`) } : {}),
        ...(r.unchanged.length ? { unchanged: r.unchanged.map((m) => m.text) } : {}),
        note: MEMORY_SAVED_NOTE,
      }
    }
    // #381: exact text only; several matches write nothing and come back as candidates for the user to pick
    if (args.action === 'correct') { const r = await correct([{ old: String(args.old ?? ''), new: String(args.new ?? '') }], t('botCommands.chat')); return { corrected: r.changed, ...(r.candidates ? { ambiguous: r.candidates.map((m) => m.text), note: 'several memories match; the user is choosing one, nothing was changed' } : {}), ...(r.rejected ? { rejected: r.rejected } : {}) } }
    if (args.action === 'forget') { const r = await forget([String(args.text ?? '')], t('botCommands.chat')); return { forgotten: r.changed, ...(r.candidates ? { ambiguous: r.candidates.map((m) => m.text), note: 'several memories match; the user is choosing one, nothing was changed' } : {}), ...(r.rejected ? { rejected: r.rejected } : {}) } }
    throw new Error('action must be list, add, correct or forget')
  },
  skill: async (_editor, args) => skillTool(args),
}
