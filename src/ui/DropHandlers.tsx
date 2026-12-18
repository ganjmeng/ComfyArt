import { useEffect, useRef } from 'react'
import {
  DEFAULT_MAX_ASSET_SIZE, DEFAULT_MAX_IMAGE_DIMENSION, MediaHelpers, defaultHandleExternalFileAsset, defaultHandleExternalFileContent,
  notifyIfFileNotAllowed, useEditor, useToasts, useTranslation, type Editor, type TLShape,
} from 'tldraw'

import { api } from '../comfy'
import { placeEmbed } from '../embeds'
import { errorText } from '../jobs'
import { isPdf, placePdf } from '../pdf'

const GAP = 20
const RASTER_LIMIT = 20 * 1024 * 1024
const isRaster = (file: File) => ['image/png', 'image/jpeg', 'image/webp'].includes(file.type)
const isVideo = (file: File) => file.type.startsWith('video/')

async function loadVideoLimit(): Promise<number | undefined> {
  // ComfyUI advertises --max-upload-size in bytes. Older hosts may omit /features.
  try {
    const response = await api('/features', { signal: AbortSignal.timeout(2500) })
    if (response.status === 404) return DEFAULT_MAX_ASSET_SIZE
    if (response.ok) {
      const bytes = (await response.json())?.max_upload_size
      if (typeof bytes === 'number' && bytes >= 1 && bytes <= Number.MAX_SAFE_INTEGER) return Math.floor(bytes)
    }
  } catch {
    // A failed capability request must not prevent ordinary imports.
  }
}

function fileLimit(file: File, videoLimit: number) {
  if (isVideo(file)) return videoLimit
  return isRaster(file) ? RASTER_LIMIT : DEFAULT_MAX_ASSET_SIZE
}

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
  const hostLimit = useRef<Promise<number> | null>(null)

  useEffect(() => {
    // tldraw checks the whole drop and then checks each file again during upload.
    const videoLimit = () => hostLimit.current ??= loadVideoLimit().then((limit) => {
      // Share a single lookup, but don't pin a temporary failure for the whole session.
      if (limit === undefined) hostLimit.current = null
      return limit ?? DEFAULT_MAX_ASSET_SIZE
    })
    editor.registerExternalAssetHandler('file', async (asset) => {
      const limit = isVideo(asset.file) ? await videoLimit() : DEFAULT_MAX_ASSET_SIZE
      const stored = await defaultHandleExternalFileAsset(editor, asset, { toasts, msg, maxAssetSize: fileLimit(asset.file, limit) })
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
      const tooMany = rest.length > editor.options.maxFilesAtOnce
      const limit = !tooMany && rest.some(isVideo) ? await videoLimit() : DEFAULT_MAX_ASSET_SIZE
      const accepted = tooMany ? rest : rest.filter((file) => {
        const maxAssetSize = fileLimit(file, limit)
        return file.size <= maxAssetSize || notifyIfFileNotAllowed(editor, file, { toasts, msg, maxAssetSize })
      })
      if (!accepted.length) return
      const before = new Set(editor.getCurrentPageShapeIds())
      await defaultHandleExternalFileContent(editor, { point, files: accepted }, {
        toasts, msg, maxAssetSize: Math.max(RASTER_LIMIT, limit),
      })
      const added = editor.getCurrentPageShapes().filter((s) => !before.has(s.id) && s.parentId === editor.getCurrentPageId())
      if (added.length > 1) lineUp(editor, added)
    })
  }, [editor, toasts, msg, onError])

  return null
}
