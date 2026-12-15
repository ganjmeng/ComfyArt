import type { Editor, TLShapeId } from 'tldraw'

// Canvas premultiplies alpha. For an unchanged RGBA image, keep the compressed
// scanlines instead. Export no source annotations, profiles or trailing bytes.
function pixelData(bytes: ArrayBuffer, w: number, h: number): Blob | null {
  const view = new DataView(bytes)
  if (bytes.byteLength < 45 || view.getBigUint64(0) !== 0x89504e470d0a1a0an ||
      view.getUint32(8) !== 13 || view.getUint32(12) !== 0x49484452 || // IHDR
      view.getUint32(16) !== w || view.getUint32(20) !== h ||
      view.getUint32(24) !== 0x08060000 || view.getUint8(28) > 1) return null

  // The signature and fixed-size header occupy the first 33 bytes.
  let start = 0, end = 0
  for (let pos = 33; pos + 12 <= bytes.byteLength;) {
    const size = view.getUint32(pos)
    const next = pos + size + 12
    if (next > bytes.byteLength) return null
    const type = String.fromCharCode(...new Uint8Array(bytes, pos + 4, 4))
    if (type === 'IDAT') {
      if (end && pos !== end) return null
      if (!start) start = pos
      end = next
    } else if (type === 'IEND') {
      if (!start || size !== 0 || next !== bytes.byteLength) return null
      return new Blob([
        new Uint8Array(bytes, 0, 33), new Uint8Array(bytes, start, end - start),
        new Uint8Array(bytes, pos, 12),
      ], { type: 'image/png' })
    } else if (!['tEXt', 'iTXt', 'zTXt', 'caBX', 'tIME', 'pHYs'].includes(type)) {
      // Unknown rendering semantics, animation, orientation or colour management.
      return null
    }
    pos = next
  }
  return null
}

/** Only for a 1x, transparent PNG download of one top-level image. */
export async function nativePng(editor: Editor, id: TLShapeId): Promise<Blob | null> {
  const shape = editor.getShape(id)
  if (shape?.type !== 'image' || shape.parentId !== editor.getCurrentPageId() ||
      shape.rotation !== 0 || shape.opacity !== 1 || editor.isShapeHidden(shape)) return null
  const { w, h, assetId, crop, flipX, flipY } = shape.props
  if (!assetId || crop || flipX || flipY) return null
  const asset = editor.getAsset(assetId)
  if (asset?.type !== 'image' || asset.meta.svgState) return null
  const { src, mimeType, isAnimated } = asset.props
  if (!src?.startsWith('/api/view?') || mimeType !== 'image/png' || isAnimated ||
      w !== asset.props.w || h !== asset.props.h) return null
  const query = new URLSearchParams(src.slice(src.indexOf('?') + 1))
  if (!query.get('filename') || query.has('preview') || query.has('channel')) return null
  try {
    const response = await fetch(src, { mode: 'same-origin', redirect: 'error' })
    if (response.ok) return pixelData(await response.arrayBuffer(), w, h)
  } catch {
    // Cached canvas rendering can still work if the original is offline.
  }
  return null
}
