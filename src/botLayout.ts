import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import { Box, createShapeId, type Editor, type TLFrameShape, type TLImageShape, type TLShape, type TLShapeId } from 'tldraw'

import { adjustedCanvas, NO_ADJUST } from './adjust'
import { artboardContentRevision, watchArtboardExport } from './artboardRevision'
import { chatIdAtom, settingsAtom } from './bot'
import { canvasBlob } from './canvasBlob'
import { placeInChatFrame } from './chatFrame'
import { isViewUrl, refFromUrl, refKind, uploadImage, viewUrl } from './comfy'
import { clearEdgeColor } from './edgeKey'
import { placeHtml } from './embeds'
import { cssFamily } from './fontName'
import { genInfoOf } from './generate'
import { type ErrorSink, fileSrc, GAP, jobOf, mediaAsset, placeMedia, toMedia } from './jobs'
import { describeItem, itemImages, libraryAtom, linkedKit } from './library'
import { correct, forget, MEMORY_SAVED_NOTE, memoryAtom, upsertMemory } from './memory'
import { projection } from './perspective'
import { plainOf } from './richText'
import { buildSlides } from './slides'
import { artboardStyle, exportImage } from './shapes/ArtboardShape'
import { COMMENT } from './shapes/CommentShape'
import { HTML, type HtmlShape } from './shapes/EmbedShapes'
import { GENERATOR, type GeneratorShape } from './shapes/GeneratorShape'
import { TEXT, type TextShape } from './shapes/TextShape'
import { VECTOR, type VectorShape } from './shapes/VectorShape'
import { skillImageSource, skillTool } from './skills'
import { toneReview } from './toneReview'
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

function imagePlacement(editor: Editor, args: Args, source: { w: number; h: number }, project = false) {
  const frame = typeof args.frame === 'string' ? editor.getShape(args.frame as TLShapeId) : undefined
  if (frame?.type !== 'frame') throw new Error('destination must be a frame')
  const { x, y, width, height } = args
  if (![x, y, width, height].every(Number.isFinite) || x < 0 || y < 0 || width <= 0 || height <= 0 ||
      x + width > frame.props.w || y + height > frame.props.h) {
    throw new Error('the destination rectangle must be inside the frame')
  }
  const { left, top, right, bottom } = args.crop ?? {}
  if (![left, top, right, bottom].every(Number.isFinite) || left < 0 || top < 0 || right > 1 || bottom > 1 ||
      left >= right || top >= bottom) {
    throw new Error('crop must be ordered normalized bounds inside the original image')
  }
  const cropWidth = source.w * (right - left)
  const cropHeight = source.h * (bottom - top)
  if (![cropWidth, cropHeight].every(Number.isFinite) || cropWidth <= 0 || cropHeight <= 0 ||
      (!project && Math.abs(width - height * cropWidth / cropHeight) > 0.5)) {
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
  return { frame, x, y, props: { w: width, h: height, crop }, metrics: valid ? metrics : undefined }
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

function projectRaster(editor: Editor, shape: TLShape | undefined) {
  const asset = mediaAsset(editor, shape)
  if (asset?.type !== 'image' || asset.props.isAnimated || !isViewUrl(asset.props.src) ||
      asset.meta.svgDownload || !['image/png', 'image/jpeg'].includes(asset.props.mimeType ?? '')) return null
  return asset
}

// Choose a small area of the assembled frame for visual review, not a quality score.
// Count transition pixels by projected 64px tile. Keep the surrounding backdrop in view.
function edgeReviewCrop(pixels: ImageData, frame: TLFrameShape, args: Args) {
  const { width: w, height: h, data } = pixels
  const { left, top, right, bottom } = args.crop
  const scaleX = args.width / ((right - left) * w)
  const scaleY = args.height / ((bottom - top) * h)
  const cols = Math.ceil(frame.props.w / 64)
  const counts = new Uint32Array(cols * Math.ceil(frame.props.h / 64))
  let peak = -1
  for (let row = Math.ceil(top * h - 0.5); row + 0.5 < bottom * h; row++) {
    const y = args.y + (row + 0.5 - top * h) * scaleY
    for (let col = Math.ceil(left * w - 0.5); col + 0.5 < right * w; col++) {
      const alpha = data[(row * w + col) * 4 + 3]
      if (!alpha || alpha === 255) continue
      const x = args.x + (col + 0.5 - left * w) * scaleX
      const tile = Math.floor(y / 64) * cols + Math.floor(x / 64)
      counts[tile]++
      if (peak < 0 || counts[tile] > counts[peak]) peak = tile
    }
  }
  if (peak < 0) return {}
  const width = Math.min(160, frame.props.w)
  const height = Math.min(160, frame.props.h)
  const x = Math.max(0, Math.min(peak % cols * 64 + 32 - 80, frame.props.w - width))
  const y = Math.max(0, Math.min(Math.floor(peak / cols) * 64 + 32 - 80, frame.props.h - height))
  return { edge_review_crop: { x, y, width, height } }
}

function sourceClip(rings: unknown, width: number, height: number) {
  if (!Array.isArray(rings) || !rings.length || rings.length > 16) throw new CanvasInputError('Invalid clip_polygons')
  const path = new Path2D()
  for (const ring of rings) {
    if (!Array.isArray(ring) || ring.length < 3 || ring.length > 128) throw new CanvasInputError('Invalid polygon')
    for (const [i, point] of ring.entries()) {
      if (!Array.isArray(point) || point.length !== 2 || !point.every(Number.isFinite) ||
          point[0] < 0 || point[0] > width || point[1] < 0 || point[1] > height) {
        throw new CanvasInputError('Polygon vertices must be inside the original image')
      }
      if (i === 0) path.moveTo(point[0], point[1])
      else path.lineTo(point[0], point[1])
    }
    path.closePath()
  }
  return path
}

const ADJUST_KEYS = ['exposure', 'contrast', 'highlights', 'shadows', 'saturation', 'clarity']

async function placeRasterCopy(editor: Editor, args: Args, mode: 'clip' | 'key' | 'adjust' | 'project') {
  const project = mode === 'project'
  if (project !== ('perspective' in args) || (project && ('edge_key' in args || 'clip_polygons' in args)) ||
      'skill_image' in args || '_attached_image' in args) {
    throw new CanvasInputError('Use a canvas image and one image operation at a time')
  }
  const adjust = mode === 'adjust'
  const clip = mode === 'clip'
  if (adjust) {
    const sliders = args.adjust
    if ('edge_key' in args || 'clip_polygons' in args || 'skill_image' in args || '_attached_image' in args ||
        !sliders || typeof sliders !== 'object' || Array.isArray(sliders) || !Object.keys(sliders).length ||
        Object.entries(sliders).some(([k, v]) => !ADJUST_KEYS.includes(k) || typeof v !== 'number' ||
          !Number.isInteger(v) || Math.abs(v) > 100)) throw new CanvasInputError('Invalid image adjustment')
  } else if ('adjust' in args) throw new CanvasInputError('Use adjust separately from masking')
  const source = shapeOf(editor, args.id)
  const asset = projectRaster(editor, source)
  const key = args.edge_key
  if (clip && 'edge_key' in args) throw new CanvasInputError('Use clip_polygons or edge_key separately')
  if (mode === 'key' && (!key || typeof key.color !== 'string' || !/^#[0-9a-fA-F]{6}$/.test(key.color) ||
      !Number.isInteger(key.tolerance) || key.tolerance < 0 || key.tolerance > 100 ||
      !Number.isInteger(key.softness) || key.softness < 0 || key.softness > 128)) {
    throw new CanvasInputError('Invalid edge_key color, tolerance or softness')
  }
  if (source.type !== 'image' || !asset || editor.getAncestorPageId(source) !== editor.getCurrentPageId()) {
    throw new CanvasInputError('Image processing needs a static project PNG or JPEG on this page')
  }
  const { frame, x, y, props, metrics } = imagePlacement(editor, args, asset.props, project)
  if (project) checkCropSize(props.w, props.h)
  const warp = project ? projection(props.w, props.h, args.perspective) : undefined
  const revision = artboardContentRevision(editor, frame)
  const checkPlacement = () => {
    if (!editor.canCreateShape({ type: 'image' })) throw new CanvasInputError('Shape limit reached')
    if (editor.getIsReadonly() || editor.getShape(source.id) !== source || editor.getAsset(asset.id) !== asset ||
        editor.getShape(frame.id) !== frame || editor.getAncestorPageId(frame) !== editor.getCurrentPageId() ||
        editor.isShapeOrAncestorLocked(frame) || artboardContentRevision(editor, frame) !== revision) {
      throw new CanvasInputError('Source or destination changed or cannot be edited')
    }
  }
  checkPlacement()
  const { w, h, src } = asset.props
  checkCropSize(w, h)
  const path = clip ? sourceClip(args.clip_polygons, w, h) : null
  const image = new Image()
  image.src = src
  await image.decode()
  if (image.naturalWidth !== w || image.naturalHeight !== h) throw new CanvasInputError('image dimensions changed')
  const canvas = adjust
    ? adjustedCanvas(image, { ...NO_ADJUST, ...args.adjust })
    : Object.assign(document.createElement('canvas'), { width: w, height: h })
  const ctx = canvas.getContext('2d')!
  if (!adjust) {
    if (path) ctx.clip(path, 'evenodd')
    ctx.drawImage(image, 0, 0)
  }
  const pixels = ctx.getImageData(0, 0, w, h)
  let receipt
  if (warp) {
    const result = await warp(pixels, args.crop, checkPlacement)
    if (!result.projected_pixels) throw new CanvasInputError('The projection is fully transparent. Check the crop and destination size.')
    canvas.width = props.w
    canvas.height = props.h
    ctx.putImageData(result.pixels, 0, 0)
    receipt = { projected_pixels: result.projected_pixels, crop_width_px: metrics?.crop_width_px, crop_height_px: metrics?.crop_height_px }
  } else {
    let counts = null
    if (mode === 'key') {
      for (let i = 3; i < pixels.data.length; i += 4) {
        if (pixels.data[i] !== 255) throw new CanvasInputError('edge_key requires an opaque source')
      }
      counts = clearEdgeColor(pixels, key)
      if (!counts.cleared_pixels || counts.cleared_pixels + counts.softened_pixels === w * h) {
        throw new CanvasInputError('No distinct foreground and edge color. Check the source and tolerance.')
      }
      ctx.putImageData(pixels, 0, 0)
    }
    const { left, top, right, bottom } = args.crop
    let visible = false
    for (let row = Math.floor(top * h); !visible && row < bottom * h; row++) {
      for (let col = Math.floor(left * w); col < right * w; col++) {
        if (pixels.data[4 * (row * w + col) + 3]) { visible = true; break }
      }
    }
    if (!visible) throw new CanvasInputError('The selected crop would be transparent')
    const reviewFrame = (adjust || path || counts?.softened_pixels) && previewSource(editor, frame).id
    const hint = adjust
      ? { adjust: args.adjust, tone_review: toneReview(image, pixels, {
          x, y, width: props.w, height: props.h, crop: args.crop,
        }, reviewFrame ? frame.props : undefined) }
      : reviewFrame ? edgeReviewCrop(pixels, frame, args) : {}
    receipt = { ...metrics, ...counts, ...hint }
  }
  const png = await canvasBlob(canvas)
  checkPlacement()
  const ref = await uploadImage(png, project ? 'perspective.png' : adjust ? 'adjusted.png' : path ? 'clipped.png' : 'edge-key.png')
  const media = await toMedia(ref, 'image')
  checkPlacement()
  let id!: TLShapeId
  editor.run(() => {
    id = placeMedia(editor, media, ref.filename, x, y, props.w, frame.id)
    editor.updateShape<TLImageShape>({ id, type: 'image', props: { ...props, crop: project ? null : props.crop, altText: source.props.altText } })
  })
  if (editor.getShape(id)?.parentId !== frame.id) throw new CanvasInputError('Could not place the image')
  return { id, ...receipt }
}

const MAX_SHAPES = 300
const VIEW_MAX_PX = 1024
const CROP_SOURCE_MAX_PIXELS = 4096 * 4096
const PAGE_TEXT_CAP = 3000

export function shapeOf(editor: Editor, id: unknown): TLShape {
  const shape = typeof id === 'string' ? editor.getShape(id as TLShapeId) : undefined
  if (!shape) throw new Error(`no shape ${JSON.stringify(id)} — use ids from get_canvas`)
  return shape
}

function nameOf(editor: Editor, shape: TLShape): string {
  if (shape.type === 'frame') return (shape as TLFrameShape).props.name
  if (shape.type === TEXT) return (shape as TextShape).props.text.slice(0, 200)
  return mediaAsset(editor, shape)?.props.name || (shape.props as { name?: string }).name || ''
}

function describe(editor: Editor, shape: TLShape) {
  const b = editor.getShapePageBounds(shape)!
  const parent = editor.getShape(shape.parentId as TLShapeId)
  const gen = genInfoOf(shape)
  const job = jobOf(shape)
  const media = mediaAsset(editor, shape)
  const text = shape.type === TEXT ? (shape as TextShape).props : null
  const image = shape.type === 'image' ? shape.props : null
  // tldraw stores the crop in mirrored space. place_image takes original asset coordinates.
  const crop = image?.crop
  return {
    id: shape.id,
    type: shape.type === GENERATOR ? (job ? 'generating' : 'generator') : shape.type,
    name: nameOf(editor, shape) || undefined,
    ...(shape.type === VECTOR ? { kind: shape.props.kind } : {}),
    x: Math.round(b.x), y: Math.round(b.y), width: Math.round(b.w), height: Math.round(b.h),
    ...(parent?.type === 'frame' ? { frame: parent.id } : {}),
    ...(text ? { font: text.font, font_size: text.size, font_weight: text.weight, line_height: text.line, letter_spacing: text.letter, text_color: text.color } : {}),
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

function toPageShapes(editor: Editor, ids: TLShapeId[]) {
  return ids.map((id) => editor.getShape(id)!).filter(Boolean)
}

async function blobBase64(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer())
  let s = ''
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(s)
}

// Measure before downscaling: thin strokes can disappear in a mobile preview.
function contrastMargins(image: ImageBitmap | HTMLImageElement, x: number, y: number, w: number, h: number, paper: string) {
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = Math.min(h, 256)
  const ctx = canvas.getContext('2d', { willReadFrequently: true })!
  ctx.fillStyle = paper
  const rgb = parseInt(paper.slice(1), 16)
  const r = rgb >> 16, g = (rgb >> 8) & 255, b = rgb & 255
  let left = w, top = h, right = w, bottom = h
  for (let row = 0; row < h; row += canvas.height) {
    const rows = Math.min(canvas.height, h - row)
    ctx.fillRect(0, 0, w, rows)
    ctx.drawImage(image, x, y + row, w, rows, 0, 0, w, rows)
    const { data } = ctx.getImageData(0, 0, w, rows)
    for (let i = 0; i < data.length; i += 4) {
      if (Math.max(Math.abs(data[i] - r), Math.abs(data[i + 1] - g), Math.abs(data[i + 2] - b)) < 64) continue
      const px = (i / 4) % w, py = row + Math.floor(i / 4 / w)
      left = Math.min(left, px)
      top = Math.min(top, py)
      right = Math.min(right, w - px - 1)
      bottom = Math.min(bottom, h - py - 1)
    }
  }
  return left === w ? null : { left, top, right, bottom }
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
    ...(paper === undefined ? {} : { contrast_margins_px: contrastMargins(image, x, y, width, height, paper) }),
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
    if (args.ids !== undefined || args.crop !== undefined || typeof id !== 'string' || !id ||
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

async function viewCanvasCrop(editor: Editor, args: Args) {
  const { ids } = args
  const { target, asset, w, h, e, f } = cropSource(editor,
    Array.isArray(ids) && ids.length === 1 && typeof ids[0] === 'string'
      ? editor.getShape(ids[0] as TLShapeId)
      : undefined)
  const crop = previewCrop(args, w, h)
  const { x, y, width, height } = crop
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
    const sx = target.props.w / w, sy = target.props.h / h
    return {
      id: target.id, source_width: w, source_height: h,
      ...await previewPixels(image, limit, crop),
      bounds: asset
        ? { x: e + x * sx, y: f + y * sy, width: width * sx, height: height * sy }
        : { x: Math.round(e + x), y: Math.round(f + y), width, height },
    }
  } finally {
    image.close()
  }
}

// Render each placement in isolation at the same 1x frame origin. The source
// asset alone cannot account for a crop, mirror, rotation or placement scale.
async function layerAlpha(editor: Editor, id: TLShapeId, bounds: Box) {
  const { blob } = await exportImage(editor, [id], {
    format: 'png', bounds, background: false, padding: 0, scale: 1, pixelRatio: 1,
  })
  const bitmap = await createImageBitmap(blob)
  try {
    const { width, height } = bitmap
    if (width !== bounds.w || height !== bounds.h) throw new CanvasInputError('Unexpected overlap raster size')
    const canvas = document.createElement('canvas')
    canvas.width = width
    canvas.height = height
    const ctx = canvas.getContext('2d')!
    ctx.drawImage(bitmap, 0, 0)
    const rgba = ctx.getImageData(0, 0, width, height).data
    const alpha = new Uint8Array(width * height)
    for (let i = 0; i < alpha.length; i++) alpha[i] = rgba[4 * i + 3]
    // A missing image can also produce a transparent export.
    if (!alpha.some(Boolean)) throw new CanvasInputError('Cannot verify overlap: a layer rendered empty')
    return alpha
  } finally {
    bitmap.close()
  }
}

// For disjoint layers, measure the smallest square clearance between nonzero
// pixels. Each pass sees sources in the current row and all rows on one side.
// Retain just two rows even on a 16 MP frame. Dimensions are capped at 8192.
function imageGap(below: Uint8Array, above: Uint8Array, w: number, h: number) {
  const far = Math.max(w, h) + 1
  let best = far, px = 0, py = 0
  let prev = new Uint16Array(w + 2), row = new Uint16Array(w + 2)
  row.fill(far)
  for (const step of [1, -1]) {
    prev.fill(far)
    for (let y = step > 0 ? 0 : h - 1; y >= 0 && y < h; y += step) {
      const offset = y * w - 1
      for (let x = 1; x <= w; x++) {
        row[x] = below[offset + x] ? 0 : 1 + Math.min(row[x - 1], prev[x - 1], prev[x], prev[x + 1])
      }
      for (let x = w; x >= 1; x--) {
        row[x] = Math.min(row[x], row[x + 1] + 1)
        if (above[offset + x] && row[x] < best) {
          best = row[x]
          px = x - 1
          py = y
        }
      }
      const swap = prev
      prev = row
      row = swap
    }
  }
  // A radius of best around the upper pixel includes a nearest lower pixel.
  // Give close pairs some context. For distant pairs inspect the whole frame.
  const gap_px = best - 1
  const size = Math.max(160, 2 * best + 65)
  if (size > 512) return { gap_px }
  const width = Math.min(w, size), height = Math.min(h, size)
  const x = Math.max(0, Math.min(px - Math.floor(width / 2), w - width))
  const y = Math.max(0, Math.min(py - Math.floor(height / 2), h - height))
  return { gap_px, gap_crop: { x, y, width, height } }
}

// Keep the lower layer fixed. Moving the upper ink past the other run's
// far edge on every shared scanline is sufficient, even for disconnected
// silhouettes. This deliberately does not search for holes in the lower art.
function separationMoves(below: Uint8Array, above: Uint8Array, frame: Box, layer: TLImageShape) {
  const { w, h } = frame
  const { x, y, props } = layer
  const fits = (dx: number, dy: number) => x + dx >= 0 && y + dy >= 0 &&
    x + props.w + dx <= w && y + props.h + dy <= h
  // Clipped pixels are unknown and could appear after translating a layer.
  if (layer.rotation || !fits(0, 0)) return []

  const lowerTop = new Int32Array(w).fill(h)
  const upperTop = new Int32Array(w).fill(h)
  let left = 0, right = 0, up = 0, down = 0
  for (let row = 0; row < h; row++) {
    // The right/bottom edge sentinel contributes at most zero until the
    // opposite layer appears in this row/column.
    let lowerLeft = w, upperLeft = w
    for (let col = 0; col < w; col++) {
      const i = row * w + col
      if (below[i]) {
        lowerLeft = Math.min(lowerLeft, col)
        lowerTop[col] = Math.min(lowerTop[col], row)
      }
      if (above[i]) {
        upperLeft = Math.min(upperLeft, col)
        upperTop[col] = Math.min(upperTop[col], row)
      }
      if (below[i]) {
        right = Math.max(right, col - upperLeft + 1)
        down = Math.max(down, row - upperTop[col] + 1)
      }
      if (above[i]) {
        left = Math.max(left, col - lowerLeft + 1)
        up = Math.max(up, row - lowerTop[col] + 1)
      }
    }
  }
  return [[-left, 0], [right, 0], [0, -up], [0, down]]
    .filter(([dx, dy]) => (dx || dy) && fits(dx, dy))
    .sort(([a, b], [c, d]) => Math.hypot(a, b) - Math.hypot(c, d))
    .map(([dx, dy]) => ({ dx, dy, x: frame.x + x + dx, y: frame.y + y + dy }))
}

async function imageOverlap(editor: Editor, ids: TLShapeId[]) {
  if (!Array.isArray(ids) || ids.length !== 2 || ids[0] === ids[1]) {
    throw new CanvasInputError('Provide two distinct image ids')
  }
  const [a, b] = ids.map(id => {
    const shape = editor.getShape(id)
    const asset = projectRaster(editor, shape)
    if (shape?.type !== 'image' || !asset || editor.isShapeHidden(shape) || !shape.opacity) {
      throw new CanvasInputError('Use visible static project PNG or JPEG layers')
    }
    checkCropSize(asset.props.w, asset.props.h)
    return shape
  })
  const frame = editor.getShape(a.parentId as TLShapeId)
  if (frame?.type !== 'frame' || b.parentId !== frame.id || frame.parentId !== editor.getCurrentPageId() ||
      !frame.opacity || editor.isShapeHidden(frame) || artboardStyle(frame).radius) {
    throw new CanvasInputError('Use two children of one rectangular top-level artboard on this page')
  }
  const { w, h, e, f } = cropSource(editor, frame)
  const bounds = new Box(e, f, w, h)
  const [lower, upper] = editor.getSortedChildIdsForParent(frame.id).filter(id => id === a.id || id === b.id)
  const watch = watchArtboardExport(editor, frame)
  try {
    const below = await layerAlpha(editor, lower, bounds)
    const above = await layerAlpha(editor, upper, bounds)
    if (watch.hasChanged() || editor.getCurrentPageId() !== frame.parentId ||
        artboardContentRevision(editor, frame) !== watch.revision) {
      throw new CanvasInputError('Artboard changed during overlap check')
    }
    let shared = 0, opaque = 0, left = w, top = h, right = 0, bottom = 0
    for (let i = 0; i < below.length; i++) {
      if (!below[i] || !above[i]) continue
      shared++
      if (below[i] === 255) opaque++
      const x = i % w, y = Math.floor(i / w)
      left = Math.min(left, x)
      top = Math.min(top, y)
      right = Math.max(right, x)
      bottom = Math.max(bottom, y)
    }
    const movable = a.id === upper ? a : b
    const moves = shared && !editor.getIsReadonly() && !editor.isShapeOrAncestorLocked(movable)
      ? separationMoves(below, above, bounds, movable) : []
    return { image_overlap: {
      ...(moves.length ? { separate_upper: moves } : {}),
      ...(shared ? {} : imageGap(below, above, w, h)),
      frame: frame.id, lower, upper, shared_pixels: shared, opaque_lower_pixels: opaque,
      bounds: shared ? { x: left, y: top, width: right - left + 1, height: bottom - top + 1 } : null,
    } }
  } finally {
    watch.dispose()
  }
}

function textStyleProps({ font, font_weight: weight, line_height: line, letter_spacing: letter }: Args): Partial<TextShape['props']> {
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
    ...(args.align ? { align: String(args.align) } : {}),
    ...(args.width ? { w: Number(args.width), autoSize: false } : {}),
  }
}

type ApprovedArtboardExport = { url: string; revision: string; sha256: string }

async function exportArtboard(editor: Editor, args: Args, chat: string, review?: ApprovedArtboardExport) {
  const frame = typeof args.id === 'string' ? editor.getShape(args.id as TLShapeId) : undefined
  if (frame?.type !== 'frame' || !editor.getSortedChildIdsForParent(frame.id).length) {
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
    const delivery = { width, height, format: 'png', content_revision: revision, sha256: digest }
    if (review) {
      const saved = await fetch(review.url, {
        cache: 'no-store', credentials: 'same-origin', mode: 'same-origin', redirect: 'error',
      })
      if (!saved.ok || bytesToHex(sha256(new Uint8Array(await saved.arrayBuffer()))) !== digest) {
        throw new CanvasInputError('saved PNG differs from the reviewed artboard')
      }
      currentFrame()
      return { id: frame.id, status: 'done', ...delivery, url: review.url }
    }
    const name = frame.props.name.replace(/[\\/:*?"<>|\u0000-\u001f\u007f]/g, '_').trim().replace(/^\.+/, '') || 'artboard'
    const url = viewUrl(await uploadImage(blob, `${Array.from(name).slice(0, 36).join('')}-${digest}.png`))
    const current = currentFrame()
    const saved = { ...delivery, url }
    editor.updateShape<TLFrameShape>({ id: frame.id, type: 'frame', meta: { ...current.meta, exported: saved } })
    if ((!chat || chatIdAtom.get() === chat) && editor.getAncestorPageId(current) === editor.getCurrentPageId() &&
        !editor.isShapeHidden(current) && current.opacity > 0) {
      const bounds = editor.getShapePageBounds(current)
      if (bounds) editor.zoomToBounds(bounds, { inset: 112, targetZoom: 1 })
    }
    return { id: frame.id, status: 'done', ...saved }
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

export const LAYOUT_HANDLERS: Record<string, Handler> = {
  image_overlap: (editor, args) => imageOverlap(editor, args.image_overlap),
  get_canvas: (editor, args) => {
    if ('image_overlap' in args) throw new CanvasInputError('image_overlap requires the updated server')
    const exportIds = Array.isArray(args.export_revisions_for) ? args.export_revisions_for : null
    const verifyTexts = Array.isArray(args._verify_texts) ? args._verify_texts : null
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
          return (rich ? plainOf(rich) : text) === item.text ? [shape.id] : []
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
    const id = placeHtml(editor, String(args.html), String(args.name ?? t('botCommands.webPage')))
    // A frame under the viewport center can capture a new shape. Tool coordinates are page-local.
    editor.reparentShapes([id], editor.getCurrentPageId())
    editor.updateShape<HtmlShape>({
      id, type: HTML,
      ...(args.x != null ? { x: Number(args.x) } : {}),
      ...(args.y != null ? { y: Number(args.y) } : {}),
      props: { ...(args.width ? { w: Number(args.width) } : {}), ...(args.height ? { h: Number(args.height) } : {}) },
    })
    if (chat && args.x == null && args.y == null) placeInChatFrame(editor, id, chat)
    return { id }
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
    const id = createShapeId()
    const center = editor.getViewportPageBounds().center
    editor.createShape<TextShape>({ id, type: TEXT, x: Number(args.x ?? center.x), y: Number(args.y ?? center.y), props: textProps(args) })
    if (args.frame) {
      const frame = shapeOf(editor, args.frame)
      editor.reparentShapes([id], frame.id)
      editor.updateShape({ id, type: TEXT, x: Number(args.x ?? GAP), y: Number(args.y ?? GAP) })
    }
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
    const id = createShapeId()
    const w = Number(args.width) || 1080
    const h = Number(args.height) || 1080
    const center = editor.getViewportPageBounds().center
    editor.createShape<TLFrameShape>({ id, type: 'frame', x: Number(args.x ?? center.x - w / 2), y: Number(args.y ?? center.y - h / 2), props: { w, h, name: String(args.name ?? t('common.artboard')) } })
    if (Array.isArray(args.children) && args.children.length) editor.reparentShapes(args.children.map((c: string) => shapeOf(editor, c).id), id)
    return { id }
  },
  place_keyed_image: (editor, args) => placeRasterCopy(editor, args, 'key'),
  place_clipped_image: (editor, args) => placeRasterCopy(editor, args, 'clip'),
  place_adjusted_image: (editor, args) => placeRasterCopy(editor, args, 'adjust'),
  place_projected_image: (editor, args) => placeRasterCopy(editor, args, 'project'),
  place_cylindrical_image: (editor, args) => {
    if (!args.perspective?.cylinder) throw new CanvasInputError('Missing cylinder')
    return placeRasterCopy(editor, args, 'project')
  },
  place_image: (editor, args) => {
    if ('adjust' in args) throw new CanvasInputError('Image adjustment requires the updated server')
    if ('edge_key' in args || 'clip_polygons' in args || 'perspective' in args) throw new CanvasInputError('Image masking requires the updated server')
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
      if (u.font_size !== undefined && (!Number.isFinite(u.font_size) || u.font_size <= 0)) {
        throw new Error('font_size must be a finite positive number')
      }
      const textStyle = {
        ...(u.font_size !== undefined ? { size: u.font_size } : {}),
        ...textStyleProps(u),
      }
      const restyle = Object.keys(textStyle).length > 0
      if (shape.type !== TEXT) {
        if (u.text != null) throw new CanvasInputError(t('err.editableTextRequired'))
        if (restyle) throw new Error('font, font_size, font_weight, line_height and letter_spacing require an editable text shape')
      }
      return { u, id: shape.id, textStyle, restyle }
    })
    const updated: string[] = []
    editor.run(() => {
      for (const { u, id, textStyle, restyle } of updates) {
        if (u.frame !== undefined) editor.reparentShapes([id], u.frame ? shapeOf(editor, u.frame).id : editor.getCurrentPageId())
        const current = editor.getShape(id)!
        const point = u.x != null || u.y != null
          ? editor.getPointInParentSpace(id, { x: Number(u.x ?? editor.getShapePageBounds(current)!.x), y: Number(u.y ?? editor.getShapePageBounds(current)!.y) })
          : null
        const props: Record<string, unknown> = { ...textStyle }
        if (u.width != null && 'w' in current.props) props.w = Number(u.width)
        if (u.height != null && 'h' in current.props) props.h = Number(u.height)
        if (u.name != null && current.type === 'frame') props.name = String(u.name)
        if (u.text != null && current.type === TEXT) Object.assign(props, { text: String(u.text), rich: null })
        if (current.type === TEXT && (u.text != null || restyle || (u.width != null && !current.props.autoSize))) {
          props.h = 1 // Re-measure wrapped text even when its frame is offscreen.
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
