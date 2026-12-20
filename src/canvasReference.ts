import type { Editor, TLImageShape, TLShape } from 'tldraw'

import { canvasBlob } from './canvasBlob'
import { uploadImage, viewUrl } from './comfy'
import { t } from './i18n'
import { referenceSourceKey } from './refDedupe'

/** tldraw crops in the flipped coordinate system. Keep the original URL for an untouched image. */
export function referenceWindow(shape: TLShape) {
  if (shape.type !== 'image') return null
  const { crop, flipX, flipY } = shape.props
  const { x: left, y: top } = crop?.topLeft ?? { x: 0, y: 0 }
  const { x: right, y: bottom } = crop?.bottomRight ?? { x: 1, y: 1 }
  const circle = !!crop?.isCircle
  if (!flipX && !flipY && !circle && left === 0 && top === 0 && right === 1 && bottom === 1) return null
  return { left, top, right, bottom, flipX, flipY, circle }
}

export function canvasReferenceKey(shape: TLShape, src: string) {
  const key = referenceSourceKey(src)
  const area = referenceWindow(shape)
  return area ? JSON.stringify([key, area]) : key
}

export class ReferenceScopeChanged extends Error {}

/** Make a local attachment at source resolution. Never substitute uncropped pixels on error. */
export async function snapshotReference(editor: Editor, shape: TLImageShape, src: string, checkScope: () => void) {
  const area = referenceWindow(shape)
  if (!area) return src
  const asset = shape.props.assetId && editor.getAsset(shape.props.assetId)
  const fail = () => new Error(t('agent.referenceCropFailed'))
  if (!asset || asset.type !== 'image' || asset.props.isAnimated || !src) throw fail()
  const { left, top, right, bottom, flipX, flipY, circle } = area
  if (!(0 <= left && left < right && right <= 1 && 0 <= top && top < bottom && bottom <= 1)) throw fail()
  try {
    const res = await fetch(src, { mode: 'same-origin', redirect: 'error' })
    if (!res.ok) throw fail()
    const image = await createImageBitmap(await res.blob())
    const canvas = document.createElement('canvas')
    try {
      const x = Math.round(left * image.width), y = Math.round(top * image.height)
      const w = Math.round(right * image.width) - x, h = Math.round(bottom * image.height) - y
      canvas.width = w
      canvas.height = h
      const ctx = canvas.getContext('2d')
      if (!ctx || !w || !h) throw fail()
      if (circle) {
        ctx.ellipse(w / 2, h / 2, w / 2, h / 2, 0, 0, 2 * Math.PI)
        ctx.clip()
      }
      ctx.setTransform(flipX ? -1 : 1, 0, 0, flipY ? -1 : 1,
        (flipX ? image.width : 0) - x, (flipY ? image.height : 0) - y)
      ctx.drawImage(image, 0, 0)
    } finally {
      image.close()
    }
    const blob = await canvasBlob(canvas)
    checkScope()
    return viewUrl(await uploadImage(blob, 'reference-crop.png'))
  } catch {
    checkScope()
    throw fail()
  }
}
