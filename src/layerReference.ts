import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import type { Editor, TLImageShape, TLShape } from 'tldraw'

import { canvasBlob } from './canvasBlob'
import { isViewUrl, uploadImage, viewUrl } from './comfy'
import { mediaAsset } from './jobs'
import { referenceSourceKey } from './refDedupe'

export class CanvasInputError extends Error {}

const CROP_SOURCE_MAX_PIXELS = 4096 * 4096

// tldraw stores the crop in mirrored space. Both get_canvas and image generation
// need the same bounds in the original asset's coordinate system.
export function originalCrop({ crop, flipX, flipY }: TLImageShape['props']) {
  if (!crop) return null
  return {
    left: flipX ? 1 - crop.bottomRight.x : crop.topLeft.x,
    top: flipY ? 1 - crop.bottomRight.y : crop.topLeft.y,
    right: flipX ? 1 - crop.topLeft.x : crop.bottomRight.x,
    bottom: flipY ? 1 - crop.topLeft.y : crop.bottomRight.y,
  }
}

export function layerPixelBounds(shape: TLImageShape, w: number, h: number) {
  const crop = originalCrop(shape.props)
  if (!crop) return { x: 0, y: 0, width: w, height: h }
  // Keep whole source pixels only. The epsilon compensates for normalized integer edges.
  const x = Math.ceil(crop.left * w - 1e-7)
  const y = Math.ceil(crop.top * h - 1e-7)
  const width = Math.floor(crop.right * w + 1e-7) - x
  const height = Math.floor(crop.bottom * h + 1e-7) - y
  return { x, y, width, height }
}

export function validateCrop(x: number, y: number, width: number, height: number, w: number, h: number) {
  if (![x, y, width, height].every(Number.isSafeInteger) || x < 0 || y < 0 || width <= 0 ||
      height <= 0 || x + width > w || y + height > h) {
    throw new CanvasInputError('crop must be an integer-pixel rectangle inside the artboard or image')
  }
}

export function checkSourceSize(w: number, h: number, mime?: string | null) {
  // A frame requires a full 1x render. A static raster can be sampled directly.
  if (mime === 'image/jpeg' || mime === 'image/png') {
    if (w * h > 8192 * 8192 || Math.max(w, h) > 16384) {
      throw new CanvasInputError('image exceeds the crop source limit of 8192² pixels or 16384 pixels on one side')
    }
  } else {
    checkCropSize(w, h)
  }
}

export function checkCropSize(w: number, h: number) {
  if (w * h > CROP_SOURCE_MAX_PIXELS || Math.max(w, h) > 8192) {
    throw new CanvasInputError('1x crop source exceeds the preview limit of 16 megapixels or 8192 pixels on one side')
  }
}

export async function decodeRaster(src: string, w: number, h: number) {
  const source = new Image()
  source.src = src
  await source.decode()
  if (source.naturalWidth !== w || source.naturalHeight !== h) throw new CanvasInputError('image dimensions changed')
  return source
}

export function transformedRegion(shape: TLImageShape) {
  const { flipX, flipY } = shape.props
  const crop = originalCrop(shape.props) ?? { left: 0, top: 0, right: 1, bottom: 1 }
  if (!flipX && !flipY && crop.left === 0 && crop.top === 0 && crop.right === 1 && crop.bottom === 1) return null
  return { crop, flipX, flipY }
}

/** Canvas copies share the file, but only identical views can share a prepared card. */
export function layerKey(shape: TLShape, src: string) {
  const region = shape.type === 'image' && transformedRegion(shape)
  const source = referenceSourceKey(src)
  return region ? 'layer:' + bytesToHex(sha256(new TextEncoder().encode(JSON.stringify([source, region])))) : source
}

// placedFile conservatively flags every WebP as animated. Decode the same local bytes
// we inspected, so static skill assets work without silently sampling an animation.
async function decodeWebp(src: string, w: number, h: number) {
  const response = await fetch(src, { mode: 'same-origin', redirect: 'error' })
  if (!response.ok) throw new CanvasInputError('cannot read the WebP reference')
  const blob = await response.blob()
  const header = new Uint8Array(await blob.slice(0, 21).arrayBuffer())
  const tag = (i: number) => String.fromCharCode(...header.subarray(i, i + 4))
  const kind = tag(12)
  if (header.length < 21 || tag(0) !== 'RIFF' || tag(8) !== 'WEBP' ||
      !(kind === 'VP8 ' || kind === 'VP8L' || (kind === 'VP8X' && !(header[20] & 2)))) {
    throw new CanvasInputError('cropped or flipped references require a static WebP')
  }
  const url = URL.createObjectURL(blob)
  try {
    return await decodeRaster(url, w, h)
  } finally {
    URL.revokeObjectURL(url)
  }
}

/** Resolve an image layer for an edit without exposing adjacent panels from its source sheet. */
export async function layerFile(editor: Editor, shape: TLImageShape, slot?: number) {
  const region = transformedRegion(shape)
  if (!region) return null
  const { flipX, flipY } = region
  const asset = mediaAsset(editor, shape)
  if (asset?.type !== 'image' || !isViewUrl(asset.props.src) ||
      (asset.props.isAnimated && asset.props.mimeType !== 'image/webp')) {
    throw new CanvasInputError('cropped or flipped references require a static project image')
  }
  const { w, h, src, mimeType } = asset.props
  checkSourceSize(w, h, mimeType)
  const { x, y, width, height } = layerPixelBounds(shape, w, h)
  validateCrop(x, y, width, height, w, h)
  checkCropSize(width, height)
  const image = mimeType === 'image/webp' ? await decodeWebp(src, w, h) : await decodeRaster(src, w, h)
  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const ctx = canvas.getContext('2d')!
  ctx.setTransform(flipX ? -1 : 1, 0, 0, flipY ? -1 : 1, flipX ? width : 0, flipY ? height : 0)
  ctx.imageSmoothingEnabled = false
  ctx.drawImage(image, x, y, width, height, 0, 0, width, height)
  const blob = await canvasBlob(canvas)
  const digest = bytesToHex(sha256(new Uint8Array(await blob.arrayBuffer())))
  // Modes are keyed by URL. Keep slots distinct even when the two panels look identical.
  const key = slot ?? layerKey(shape, src).slice('layer:'.length)
  return { src: viewUrl(await uploadImage(blob, `reference-${key}-${digest}.png`)), w: width, h: height }
}

export async function layerReference(editor: Editor, shape: TLImageShape, slot?: number) {
  return (await layerFile(editor, shape, slot))?.src ?? null
}

/** Resolve transformed images once per batch before the chat or direct job can start. */
export async function prepareLayers(editor: Editor, shapes: TLShape[]) {
  const layers = [...new Set(shapes)].filter((s): s is TLImageShape => s.type === 'image' && !!transformedRegion(s))
    .map(shape => ({ shape, asset: mediaAsset(editor, shape) }))
  const results = new Map<TLShape, string>()
  for (const { shape } of layers) {
    const src = await layerReference(editor, shape)
    if (!src) throw new CanvasInputError('cannot prepare the selected image')
    results.set(shape, src)
  }
  for (const { shape, asset } of layers) {
    if (editor.isDisposed || editor.getShape(shape.id) !== shape || mediaAsset(editor, shape) !== asset) {
      throw new CanvasInputError('reference changed while preparing the image')
    }
  }
  return results
}
