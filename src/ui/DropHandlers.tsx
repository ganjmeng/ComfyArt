import { useEffect } from 'react'
import {
  DEFAULT_MAX_ASSET_SIZE, DEFAULT_MAX_IMAGE_DIMENSION, MediaHelpers, defaultHandleExternalFileAsset, defaultHandleExternalFileContent,
  notifyIfFileNotAllowed, useEditor, useToasts, useTranslation, type Editor, type TLShape,
} from 'tldraw'

import { placeEmbed } from '../embeds'
import { errorText } from '../jobs'
import { isPdf, placePdf } from '../pdf'

const GAP = 20
const RASTER_LIMIT = 20 * 1024 * 1024
const isRaster = (file: File) => ['image/png', 'image/jpeg', 'image/webp'].includes(file.type)
const fileLimit = (file: File) => isRaster(file) ? RASTER_LIMIT : DEFAULT_MAX_ASSET_SIZE

export function importFiles(editor: Editor, accept: string) {
  const input = document.createElement('input')
  input.type = 'file'
  input.accept = accept
  input.multiple = true
  input.onchange = () => {
    const files = Array.from(input.files ?? [])
    if (files.length) void editor.putExternalContent({ type: 'files', files, point: editor.getViewportPageBounds().center })
  }
  input.click()
}

function lineUp(editor: Editor, shapes: TLShape[]) {
  const boxes = shapes.map((s) => ({ s, b: editor.getShapePageBounds(s)! })).sort((a, b) => a.b.x - b.b.x)
  const mid = boxes[0].b.y + Math.max(...boxes.map(({ b }) => b.h)) / 2
  let x = boxes[0].b.x
  editor.run(() => {
    for (const { s, b } of boxes) {
      editor.updateShape({ id: s.id, type: s.type, x: s.x + x - b.x, y: s.y + mid - b.h / 2 - b.y })
      x += b.w + GAP
    }
  }, { history: 'ignore' })
}

export function DropHandlers({ onError }: { onError: (msg: string) => void }) {
  const editor = useEditor()
  const toasts = useToasts()
  const msg = useTranslation()

  useEffect(() => {
    // tldraw checks the whole drop and then checks each file again during upload.
    const options = (file: File) => ({ toasts, msg, maxAssetSize: fileLimit(file) })
    editor.registerExternalAssetHandler('file', async (asset) => {
      const stored = await defaultHandleExternalFileAsset(editor, asset, options(asset.file))
      if (stored.type !== 'image' || stored.props.isAnimated || !isRaster(asset.file)) return stored
      // tldraw fits the placement to 5000 and honors PNG density. ComfyArt uploads the
      // original file, so the persisted asset used by crop tools needs physical pixels.
      const { w, h, pixelRatio } = stored.props
      if (!pixelRatio && Math.round(Math.max(w, h)) < DEFAULT_MAX_IMAGE_DIMENSION) return stored
      const size = await MediaHelpers.usingObjectURL(asset.file, (src) =>
        MediaHelpers.getImageAndDimensions(src, editor.getContainer().ownerDocument))
      return { ...stored, props: { ...stored.props, w: size.w, h: size.h, pixelRatio: 1 } }
    })
    editor.registerExternalContentHandler('files', async ({ point, files }) => {
      const rest: File[] = []
      for (const file of files) {
        try {
          if (isPdf(file)) await placePdf(editor, file, point)
          else if (!(await placeEmbed(editor, file, point))) rest.push(file)
        } catch (e) {
          onError(errorText(e))
        }
      }
      // Keep the original file count for tldraw's batch limit. For mixed drops,
      // reject oversized files with their own limit before passing one ordered batch.
      const accepted = rest.length > editor.options.maxFilesAtOnce ? rest
        : rest.filter((file) => file.size <= DEFAULT_MAX_ASSET_SIZE || notifyIfFileNotAllowed(editor, file, options(file)))
      if (!accepted.length) return
      const before = new Set(editor.getCurrentPageShapeIds())
      await defaultHandleExternalFileContent(editor, { point, files: accepted }, { toasts, msg, maxAssetSize: RASTER_LIMIT })
      const added = editor.getCurrentPageShapes().filter((s) => !before.has(s.id) && s.parentId === editor.getCurrentPageId())
      if (added.length > 1) lineUp(editor, added)
    })
  }, [editor, toasts, msg, onError])

  return null
}
