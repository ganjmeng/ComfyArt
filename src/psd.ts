import { mediaAsset } from './jobs'
import { writePsd, type Layer } from 'ag-psd'
import { Box, isShapeId, type Editor, type TLShape } from 'tldraw'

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

export async function downloadUrl(src: string, name: string) {
  download(await (await fetch(src)).blob(), name)
}

// A full-bleed selection can contain decoration outside the artboard. Keep the
// layer canvases intact and move the document origin, including negative offsets.
function documentBounds(editor: Editor, shapes: TLShape[], selection: Box) {
  const parent = shapes[0]?.parentId
  if (!isShapeId(parent) || !shapes.every(s => s.parentId === parent)) return selection
  const frame = editor.getShape(parent)
  if (frame?.type !== 'frame' || frame.rotation || frame.parentId !== editor.getCurrentPageId()) return selection
  if (editor.getSortedChildIdsForParent(parent).length !== shapes.length) return selection
  const bounds = editor.getShapePageBounds(frame)
  return bounds && Box.ContainsApproximately(selection, bounds) ? bounds : selection
}

export async function exportPsd(editor: Editor, shapes: TLShape[], name: string) {
  const selection = editor.getSelectionPageBounds()!
  const bounds = documentBounds(editor, shapes, selection)
  const density = Math.max(1, ...shapes.map((s) => {
    const asset = assetOf(editor, s)
    if (!asset) return 1
    // Compare widths along the same axis. Page bounds change under rotation
    // (including a parent's rotation), but the image's source density does not.
    const width = s.type === 'image' ? s.props.w : editor.getShapePageBounds(s)!.w
    return asset.props.w / width
  }))
  // Limit the uncropped layers as well as the document.
  const scale = Math.min(density, MAX_SIDE / Math.max(selection.w, selection.h))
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
    // Batch rename writes meta.name even on frames. Single-frame rename uses props.name.
    const customName = typeof shape.meta.name === 'string' && shape.meta.name
    const frameName = shape.type === 'frame' && shape.props.name
    children.push({
      name: customName || frameName || asset?.props.name || shape.type,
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
