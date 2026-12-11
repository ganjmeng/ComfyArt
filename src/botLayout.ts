import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import { createShapeId, type Editor, type TLFrameShape, type TLImageShape, type TLShape, type TLShapeId } from 'tldraw'

import { artboardContentRevision, watchArtboardExport } from './artboardRevision'
import { settingsAtom } from './bot'
import { canvasBlob } from './canvasBlob'
import { placeInChatFrame } from './chatFrame'
import { uploadImage, viewUrl } from './comfy'
import { placeHtml } from './embeds'
import { genInfoOf } from './generate'
import { type ErrorSink, fileSrc, GAP, jobOf, mediaAsset, placeMedia, toMedia } from './jobs'
import { describeItem, itemImages, libraryAtom, linkedKit } from './library'
import { correct, forget, MEMORY_SAVED_NOTE, memoryAtom, upsertMemory } from './memory'
import { plainOf } from './richText'
import { buildSlides } from './slides'
import { exportImage } from './shapes/ArtboardShape'
import { COMMENT } from './shapes/CommentShape'
import { HTML, type HtmlShape } from './shapes/EmbedShapes'
import { GENERATOR, type GeneratorShape } from './shapes/GeneratorShape'
import { TEXT, type TextShape } from './shapes/TextShape'
import { VECTOR, type VectorShape } from './shapes/VectorShape'
import { skillImageSource, skillTool } from './skills'
import { t } from './i18n'
import { MAX_PATH_COORDINATE, segmentsToPath } from './vectorPath'

export type Args = Record<string, any>
export type Handler = (editor: Editor, args: Args, onError: ErrorSink, chat: string) => unknown
export class ArtboardReviewError extends Error {}

export class CropPreviewError extends Error {}

function imagePlacement(editor: Editor, args: Args, source: { w: number; h: number }) {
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
      Math.abs(width - height * cropWidth / cropHeight) > 0.5) {
    throw new Error('the destination aspect ratio must match the cropped image')
  }
  const crop = { topLeft: { x: left, y: top }, bottomRight: { x: right, y: bottom } }
  return { frame, x, y, props: { w: width, h: height, crop } }
}

async function placeBundledImage(editor: Editor, args: Args) {
  const { id, path } = args.skill_image ?? {}
  if (args.id !== undefined || typeof id !== 'string' || !id || typeof path !== 'string' || !path) {
    throw new Error('pass either a canvas id or a skill_image with an installed skill id and relative path')
  }
  const frameBefore = typeof args.frame === 'string' ? editor.getShape(args.frame as TLShapeId) : undefined
  if (frameBefore?.type !== 'frame') throw new Error('destination must be a frame')
  const revision = artboardContentRevision(editor, frameBefore)
  const ref = await skillImageSource(id, path)
  const media = await toMedia(ref, 'image')
  const placed = imagePlacement(editor, args, media)
  if (placed.frame !== frameBefore || artboardContentRevision(editor, placed.frame) !== revision) {
    throw new Error('destination frame changed while reading the skill image')
  }
  let shapeId!: TLShapeId
  editor.run(() => {
    shapeId = placeMedia(editor, media, path.split('/').pop() || ref.filename, placed.x, placed.y, placed.props.w, placed.frame.id)
    editor.updateShape<TLImageShape>({ id: shapeId, type: 'image', props: placed.props })
  })
  return { id: shapeId }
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
  return {
    id: shape.id,
    type: shape.type === GENERATOR ? (job ? 'generating' : 'generator') : shape.type,
    name: nameOf(editor, shape) || undefined,
    x: Math.round(b.x), y: Math.round(b.y), width: Math.round(b.w), height: Math.round(b.h),
    ...(parent?.type === 'frame' ? { frame: parent.id } : {}),
    ...(text ? { font_size: text.size, font_weight: text.weight, text_color: text.color } : {}),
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

async function viewArtboardCrop(editor: Editor, args: Args) {
  const { ids } = args
  const frame = Array.isArray(ids) && ids.length === 1 && typeof ids[0] === 'string'
    ? editor.getShape(ids[0] as TLShapeId)
    : undefined
  if (frame?.type !== 'frame') throw new CropPreviewError('crop requires exactly one artboard id')
  const { w, h } = frame.props
  const { x, y, width, height } = args.crop ?? {}
  if (![x, y, width, height].every(Number.isSafeInteger) || x < 0 || y < 0 || width <= 0 ||
      height <= 0 || x + width > w || y + height > h) {
    throw new CropPreviewError('crop must be an integer-pixel rectangle inside the artboard')
  }
  const { a, b, c, d, e, f } = editor.getShapePageTransform(frame)
  const epsilon = 1e-6
  if (Math.abs(a - 1) > epsilon || Math.abs(d - 1) > epsilon || Math.abs(b) > epsilon || Math.abs(c) > epsilon ||
      !Number.isInteger(w) || !Number.isInteger(h) || w <= 0 || h <= 0) {
    throw new CropPreviewError('crop requires an upright artboard with an integer export size')
  }
  if (w * h > CROP_SOURCE_MAX_PIXELS || Math.max(w, h) > 8192) {
    throw new CropPreviewError('1x crop source exceeds the preview limit of 16 megapixels or 8192 pixels on one side')
  }
  const limit = args.max_px === undefined ? VIEW_MAX_PX : args.max_px
  if (!Number.isSafeInteger(limit) || limit <= 0) throw new CropPreviewError('max_px must be a positive integer')
  const { blob } = await exportImage(editor, [frame.id], {
    format: 'png', scale: 1, pixelRatio: 1, background: false,
  })
  const image = await createImageBitmap(blob)
  try {
    if (image.width !== w || image.height !== h) throw new CropPreviewError('crop source does not match the artboard at 1x')
    const scale = Math.min(1, Math.min(2048, limit) / Math.max(width, height))
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(width * scale))
    canvas.height = Math.max(1, Math.round(height * scale))
    const ctx = canvas.getContext('2d')!
    ctx.imageSmoothingQuality = 'high'
    ctx.drawImage(image, x, y, width, height, 0, 0, canvas.width, canvas.height)
    return {
      id: frame.id, width: canvas.width, height: canvas.height,
      source_width: w, source_height: h, crop: { x, y, width, height },
      bounds: { x: Math.round(e + x), y: Math.round(f + y), width, height },
      png: await blobBase64(await canvasBlob(canvas, 'image/png')),
    }
  } finally {
    image.close()
  }
}

function textWeightProps(weight: Args[string]): Partial<TextShape['props']> {
  if (weight !== undefined && (!Number.isInteger(weight) || weight < 1 || weight > 1000)) {
    throw new Error('font_weight must be an integer from 1 to 1000')
  }
  return weight === undefined ? {} : { weight }
}

function textProps(args: Args): Partial<TextShape['props']> {
  return {
    text: String(args.text ?? ''),
    ...(args.font_size ? { size: Number(args.font_size) } : {}),
    ...textWeightProps(args.font_weight),
    ...(args.color ? { color: String(args.color) } : {}),
    ...(args.font ? { font: String(args.font) } : {}),
    ...(args.align ? { align: String(args.align) } : {}),
    ...(args.width ? { w: Number(args.width), autoSize: false } : {}),
  }
}

function addVectorShape(editor: Editor, args: Args) {
  const kinds = ['rect', 'ellipse', 'polygon', 'star', 'path']
  if (!kinds.includes(args.kind)) throw new Error(`kind must be one of ${kinds.join(', ')}`)
  const path = args.kind === 'path' ? segmentsToPath(args.segments) : undefined
  const frame = path && args.frame !== undefined ? shapeOf(editor, args.frame) : undefined
  if (frame && frame.type !== 'frame') throw new Error('destination must be a frame')
  if (path) {
    const cap = MAX_PATH_COORDINATE
    const valid = (value: unknown, low: number, high: number) => value === undefined ||
      (typeof value === 'number' && value >= low && value <= high)
    if (!valid(args.x, -cap, cap) || !valid(args.y, -cap, cap)
      || !valid(args.width, 0, 2 * cap) || !valid(args.height, 0, 2 * cap)
      || args.width === 0 || args.height === 0 || !valid(args.stroke_width, 0, cap)) {
      throw new Error('path geometry must be finite and within the coordinate bounds')
    }
  } else if (args.segments !== undefined || args.stroke_width !== undefined) {
    throw new Error('segments and stroke_width require kind path')
  }
  const id = createShapeId()
  const center = editor.getViewportPageBounds().center
  const { gradient } = args
  const stroke = args.stroke ? String(args.stroke) : path && args.stroke === undefined && !args.fill && !gradient ? '#333333' : ''
  editor.createShape<VectorShape>({
    id, type: VECTOR, ...(frame ? { parentId: frame.id } : {}),
    x: Number(args.x ?? path?.x ?? center.x), y: Number(args.y ?? path?.y ?? center.y),
    props: {
      kind: args.kind, w: Number(args.width) || path?.w || 200, h: Number(args.height) || path?.h || 200,
      ...(args.fill ? { fill: String(args.fill) } : path ? { fill: '#00000000' } : {}),
      ...(gradient ? {
        fillType: gradient.type, stops: gradient.stops,
        ...(gradient.angle !== undefined ? { angle: gradient.angle } : {}),
      } : {}),
      stroke, ...(path ? { d: path.d } : {}),
      ...(path && args.stroke_width !== undefined ? { strokeWidth: args.stroke_width } : {}),
      ...(args.sides ? { sides: Number(args.sides) } : {}),
    },
  })
  if (!path && args.frame) {
    editor.reparentShapes([id], shapeOf(editor, args.frame).id)
    editor.updateShape({ id, type: VECTOR, x: Number(args.x ?? GAP), y: Number(args.y ?? GAP) })
  }
  return { id }
}

type ApprovedArtboardExport = { url: string; revision: string; sha256: string }

async function exportArtboard(editor: Editor, args: Args, review?: ApprovedArtboardExport) {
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
      if (review) throw new ArtboardReviewError('artboard changed during reviewed delivery')
      throw new Error('artboard size changed during export')
    }
    if (hasChanged() || artboardContentRevision(editor, current) !== revision) {
      if (review) throw new ArtboardReviewError('artboard changed during reviewed delivery')
      throw new Error('artboard content changed during export')
    }
    return current
  }
  try {
    if (review && review.revision !== revision) throw new ArtboardReviewError('artboard changed since review')
    const { blob } = await exportImage(editor, [frame.id], {
      format: 'png', scale: 1, pixelRatio: 1, background: args.background === true,
    })
    const image = await createImageBitmap(blob)
    const matches = image.width === width && image.height === height
    image.close()
    if (!matches) throw new Error('exported PNG dimensions do not match the artboard')
    const digest = bytesToHex(sha256(new Uint8Array(await blob.arrayBuffer())))
    if (review && digest !== review.sha256) throw new ArtboardReviewError('rendered PNG differs from the reviewed artboard')
    currentFrame()
    const delivery = { width, height, format: 'png', content_revision: revision, sha256: digest }
    if (review) {
      const saved = await fetch(review.url, {
        cache: 'no-store', credentials: 'same-origin', mode: 'same-origin', redirect: 'error',
      })
      if (!saved.ok || bytesToHex(sha256(new Uint8Array(await saved.arrayBuffer()))) !== digest) {
        throw new ArtboardReviewError('saved PNG differs from the reviewed artboard')
      }
      currentFrame()
      return { id: frame.id, status: 'done', ...delivery, url: review.url }
    }
    const name = frame.props.name.replace(/[\\/:*?"<>|\u0000-\u001f\u007f]/g, '_').trim().replace(/^\.+/, '') || 'artboard'
    const key = frame.id.slice('shape:'.length).replace(/[^a-zA-Z0-9_-]/g, '_')
    const url = viewUrl(await uploadImage(blob, `${name}-${key}-${digest.slice(0, 12)}.png`))
    const current = currentFrame()
    const saved = { ...delivery, url }
    editor.updateShape<TLFrameShape>({ id: frame.id, type: 'frame', meta: { ...current.meta, exported: saved } })
    return { id: frame.id, status: 'done', ...saved }
  } finally {
    dispose()
  }
}

export const LAYOUT_HANDLERS: Record<string, Handler> = {
  get_canvas: (editor, args) => {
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
          if (item.frame_id !== undefined) {
            const frame = typeof item.frame_id === 'string' ? editor.getShape(item.frame_id as TLShapeId) : undefined
            if (frame?.type !== 'frame' || !editor.hasAncestor(shape, frame.id)) return []
          }
          const { text, rich } = (shape as TextShape).props
          return (rich ? plainOf(rich) : text) === item.text ? [shape.id] : []
        }) } : {}),
      }
    }
    const page = pageOf(editor, args.page)
    const ids = [...editor.getPageShapeIds(page.id)]
    const shapes = toPageShapes(editor, ids).filter((s) => s.type !== COMMENT).slice(0, MAX_SHAPES).map((s) => describe(editor, s))
    const kit = linkedKit(editor.getDocumentSettings().meta.brandKit)
    return {
      project: editor.getDocumentSettings().name || undefined,
      pages: editor.getPages().map((p) => ({ id: p.id, name: p.name, current: p.id === editor.getCurrentPageId() })),
      page: page.id,
      shapes,
      truncated: ids.length > MAX_SHAPES || undefined,
      selection: editor.getSelectedShapeIds(),
      brand_kit: kit ? { id: kit.id, name: kit.name } : null,
    }
  },
  view_canvas: async (editor, args) => {
    if (args.crop !== undefined) return viewArtboardCrop(editor, args)
    const ids = Array.isArray(args.ids) && args.ids.length ? args.ids.map((id: string) => shapeOf(editor, id).id) : [...editor.getCurrentPageShapeIds()]
    if (!ids.length) throw new Error('the page is empty')
    const shapes = toPageShapes(editor, ids)
    const bounds = shapes.map((s) => editor.getShapePageBounds(s)!).reduce((a, b) => a.union(b))
    const maxPx = Math.min(2048, Number(args.max_px) || VIEW_MAX_PX)
    const { blob, width, height } = await exportImage(editor, ids, { format: 'png', background: true, scale: Math.min(1, maxPx / Math.max(bounds.w, bounds.h)) })
    return { width, height, bounds: { x: Math.round(bounds.x), y: Math.round(bounds.y), width: Math.round(bounds.w), height: Math.round(bounds.h) }, png: await blobBase64(blob) }
  },
  brand_kits: (editor) => {
    const linked = linkedKit(editor.getDocumentSettings().meta.brandKit)
    return {
      linked: linked?.id ?? null,
      items: libraryAtom.get().map((k) => ({ id: k.id, kind: k.kind, name: k.name, summary: describeItem(k), images: itemImages(k) })),
    }
  },
  place_html: (editor, args, _onError, chat) => {
    const review = args._verified_reviewed_html
    const reviewedHtml = review !== undefined
    if (reviewedHtml) {
      const proofs = Array.isArray(review) ? review : [review]
      const refusal = 'The reviewed image changed. Nothing was placed.'
      if (!proofs.length) throw new Error(refusal)
      for (const proof of proofs) {
        if (!proof || typeof proof !== 'object' || Array.isArray(proof)
          || typeof proof.image_shape_id !== 'string' || typeof proof.source_url !== 'string'
          || typeof proof.sha256 !== 'string' || proof.sha256.length !== 64 || !/^[a-f0-9]{64}$/.test(proof.sha256)) {
          throw new Error(refusal)
        }
        const source = editor.getShape(proof.image_shape_id as TLShapeId)
        const asset = mediaAsset(editor, source)
        if (source?.type !== 'image' || asset?.type !== 'image' || asset.props.src !== proof.source_url) {
          throw new Error(refusal)
        }
      }
    }
    const html = String(args.html)
    const id = placeHtml(editor, html, String(args.name ?? t('botCommands.webPage')), undefined, reviewedHtml)
    editor.updateShape<HtmlShape>({
      id, type: HTML,
      ...(args.x != null ? { x: Number(args.x) } : {}),
      ...(args.y != null ? { y: Number(args.y) } : {}),
      props: { ...(args.width ? { w: Number(args.width) } : {}), ...(args.height ? { h: Number(args.height) } : {}) },
    })
    if (chat && args.x == null && args.y == null) placeInChatFrame(editor, id, chat)
    if (!reviewedHtml) return { id }
    const placed = editor.getShape<HtmlShape>(id)
    if (placed?.props.reviewedHtml !== true || placed.props.html !== html) {
      throw new Error('The reviewed page could not be placed.')
    }
    return { id, reviewed_html_verified: true }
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
  add_shape: addVectorShape,
  add_gradient_shape: (editor, args) => {
    if (args.kind === 'path') throw new Error('use add_shape for paths')
    const frame = typeof args.frame === 'string' ? editor.getShape(args.frame as TLShapeId) : undefined
    if (frame?.type !== 'frame') throw new Error('destination must be a frame')
    return addVectorShape(editor, args)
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
  place_image: (editor, args) => {
    if (args.skill_image !== undefined) return placeBundledImage(editor, args)
    const source = typeof args.id === 'string' ? editor.getShape(args.id as TLShapeId) : undefined
    const asset = source?.type === 'image' && source.props.assetId ? editor.getAsset(source.props.assetId) : undefined
    if (source?.type !== 'image' || asset?.type !== 'image' || !asset.props.src) throw new Error('source must be an image with an available canvas asset')
    const { frame, x, y, props } = imagePlacement(editor, args, asset.props)
    const id = createShapeId()
    editor.createShape<TLImageShape>({
      id, type: 'image', parentId: frame.id, x, y,
      props: { ...props, assetId: asset.id, altText: source.props.altText },
    })
    return { id }
  },
  export_artboard: (editor, args) => {
    if ('_verified_reviewed_artboard' in args) {
      throw new ArtboardReviewError('reviewed delivery requires the updated server')
    }
    return exportArtboard(editor, args)
  },
  deliver_reviewed_artboard: (editor, args) => {
    const review = args._verified_reviewed_artboard
    const digest = /^[a-f0-9]{64}$/
    if (typeof review?.url !== 'string' || !review.url.startsWith('/api/view?') ||
        typeof review.revision !== 'string' || !digest.test(review.revision) ||
        typeof review.sha256 !== 'string' || !digest.test(review.sha256)) {
      throw new ArtboardReviewError('reviewed delivery requires a verified preview')
    }
    return exportArtboard(editor, args, review)
  },
  update_shapes: (editor, args) => {
    if (!Array.isArray(args.updates)) throw new Error('updates must be an array')
    const updates = (args.updates as Args[]).map((u) => {
      const shape = shapeOf(editor, u.id)
      if (shape.type !== TEXT) {
        if (u.text != null) throw new Error(t('err.editableTextRequired'))
        if (u.font_size !== undefined || u.font_weight !== undefined) {
          throw new Error('font_size and font_weight require an editable text shape')
        }
      }
      if (u.font_size !== undefined && (!Number.isFinite(u.font_size) || u.font_size <= 0)) {
        throw new Error('font_size must be a finite positive number')
      }
      const textStyle = {
        ...(u.font_size !== undefined ? { size: u.font_size } : {}),
        ...textWeightProps(u.font_weight),
      }
      return { u, id: shape.id, textStyle }
    })
    const updated: string[] = []
    editor.run(() => {
      for (const { u, id, textStyle } of updates) {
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
