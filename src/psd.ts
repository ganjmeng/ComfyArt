import { t } from './i18n'
import { mediaAsset, type MediaAsset } from './jobs'
import { writePsd, type Layer } from 'ag-psd'
import type { Editor, TLShape } from 'tldraw'

import { exportImage } from './shapes/ArtboardShape'

const MAX_SIDE = 8000

function load(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error(`cannot load ${src}`))
    img.src = src
  })
}

function assetOf(editor: Editor, shape: TLShape) {
  const asset = mediaAsset(editor, shape)
  return asset?.type === 'image' ? asset : null
}

export function download(blob: Blob, name: string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}

export async function originalMedia(asset: MediaAsset) {
  // SVG props.src is only a raster preview. Use the same attachment as ImageToolbar.
  const svg = typeof asset.meta.svgDownload === 'string' ? asset.meta.svgDownload : ''
  const name = (svg && typeof asset.meta.svgName === 'string' && asset.meta.svgName) || asset.props.name || 'download'
  const failed = () => new Error(t('err.requestFailed', name))
  if (svg && !svg.startsWith('/comfyart/svg_download?')) throw failed()
  const response = await fetch(svg || asset.props.src)
  if (!response.ok) throw failed()
  const blob = await response.blob()
  const type = blob.type.split(';')[0]
  if (!blob.size || (svg && type !== 'image/svg+xml')) throw failed()
  const mime = !type || type === 'application/octet-stream' ? asset.props.mimeType || '' : type
  if (!svg && !mime.startsWith(asset.type + '/')) throw failed()
  return { name, blob, mime }
}

export async function downloadUrl(src: string, name: string) {
  download(await (await fetch(src)).blob(), name)
}

export async function exportPsd(editor: Editor, shapes: TLShape[], name: string) {
  const bounds = editor.getSelectionPageBounds()!
  const density = Math.max(1, ...shapes.map((s) => {
    const asset = assetOf(editor, s)
    return asset ? asset.props.w / editor.getShapePageBounds(s)!.w : 1
  }))
  const scale = Math.min(density, MAX_SIDE / Math.max(bounds.w, bounds.h))
  const [w, h] = [Math.round(bounds.w * scale), Math.round(bounds.h * scale)]
  const ordered = editor.getCurrentPageShapesSorted().filter((s) => shapes.some((x) => x.id === s.id))
  const children: Layer[] = []
  for (const shape of ordered) {
    const b = editor.getShapePageBounds(shape)!
    const asset = assetOf(editor, shape)
    const canvas = document.createElement('canvas')
    canvas.width = Math.max(1, Math.round(b.w * scale))
    canvas.height = Math.max(1, Math.round(b.h * scale))
    const ctx = canvas.getContext('2d')!
    // Only a plain page image is identical to its source. A parent can rotate or clip a layer.
    if (asset && shape.type === 'image' && shape.parentId === editor.getCurrentPageId() &&
        !shape.rotation && !shape.props.crop && !shape.props.flipX && !shape.props.flipY && shape.opacity === 1) {
      ctx.drawImage(await load(asset.props.src!), 0, 0, canvas.width, canvas.height)
    } else {
      const { blob } = await exportImage(editor, [shape.id], {
        format: 'png', scale, pixelRatio: 1, bounds: b, background: false, padding: 0,
      })
      const bitmap = await createImageBitmap(blob)
      try {
        ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
      } finally {
        bitmap.close()
      }
    }
    children.push({
      name: asset?.props.name || shape.type,
      left: Math.round((b.x - bounds.x) * scale),
      top: Math.round((b.y - bounds.y) * scale),
      canvas,
    })
  }
  const merged = document.createElement('canvas')
  merged.width = w
  merged.height = h
  const mctx = merged.getContext('2d')!
  for (const l of children) mctx.drawImage(l.canvas!, l.left!, l.top!)
  const buffer = writePsd({ width: w, height: h, children, canvas: merged })
  download(new Blob([buffer], { type: 'image/vnd.adobe.photoshop' }), `${name}.psd`)
}
