import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import { react, type Editor, type TLAssetId, type TLFrameShape, type TLShapeId } from 'tldraw'
import { TEXT } from './shapes/TextShape'

export function artboardContentRevision(editor: Editor, frame: TLFrameShape): string {
  const ids = editor.getShapeAndDescendantIds([frame.id])
  const bindings = [...ids].flatMap((id) => editor.getBindingsFromShape(id, 'arrow'))
  for (const { toId } of bindings) ids.add(toId)
  for (const id of [...ids]) {
    for (const parent of editor.getShapeAncestors(id)) ids.add(parent.id)
  }

  const assetIds = new Set<TLAssetId>()
  const shapes = [...ids].sort().flatMap((id: TLShapeId) => {
    const shape = editor.getShape(id)
    if (!shape) return []
    const assetId = (shape.props as { assetId?: TLAssetId | null }).assetId
    if (assetId) assetIds.add(assetId)
    const meta = { ...shape.meta }
    delete meta.exported
    const props = { ...shape.props }
    if (shape.type === TEXT) {
      // The text component refreshes these cached measurements while rendering.
      // A manually assigned width is part of the wrapping format.
      delete (props as { h?: number }).h
      if (shape.props.autoSize) delete (props as { w?: number }).w
    }
    return [{ ...shape, props, meta }]
  })
  const assets = [...assetIds].sort().map((id) => editor.getAsset(id))
  bindings.sort((a, b) => (a.id < b.id ? -1 : a.id > b.id ? 1 : 0))
  const theme = typeof document === 'undefined' ? undefined : document.documentElement.dataset.theme
  const snapshot = JSON.stringify({ shapes, assets, bindings, colorMode: editor.getColorMode(), theme }, (_, value: unknown) => {
    if (!value || typeof value !== 'object' || Array.isArray(value)) return value
    return Object.fromEntries(Object.keys(value).sort().map((key) => [key, (value as Record<string, unknown>)[key]]))
  })
  return bytesToHex(sha256(new TextEncoder().encode(snapshot)))
}

export function watchArtboardExport(editor: Editor, frame: TLFrameShape) {
  const revision = artboardContentRevision(editor, frame)
  let changed = false
  // SVG export yields before capturing the artwork. Remember intervening edits even if they are undone.
  const dispose = react('watch pending artboard export', () => {
    if (changed) return
    const current = editor.getShape(frame.id)
    changed = current?.type !== 'frame' || artboardContentRevision(editor, current) !== revision
  })
  return { revision, hasChanged: () => changed, dispose }
}
