import { zipSync } from 'fflate'
import { html, parse, type DefaultTreeAdapterTypes } from 'parse5'
import type { Editor } from 'tldraw'

import { isViewUrl, refFromUrl, viewUrl } from './comfy'
import { t } from './i18n'
import { mediaAsset } from './jobs'
import { htmlDownload } from './ui/HtmlEmbedFrame'

export class HtmlPackageError extends Error {}

function unavailable(): never {
  throw new HtmlPackageError(t('embedToolbar.missingImage'))
}

// Only consider full image originals on this page. Never fetch a URL supplied by the HTML.
function pageImages(editor: Editor) {
  const sources = new Set<string>()
  for (const shape of editor.getCurrentPageShapes()) {
    if (shape.type !== 'image' || !shape.opacity || editor.isShapeHidden(shape)) continue
    const crop = shape.props.crop
    if (crop && (crop.topLeft.x || crop.topLeft.y || crop.bottomRight.x !== 1 || crop.bottomRight.y !== 1)) continue
    if (editor.getShapeAncestors(shape.id).some(p => !p.opacity)) continue
    const asset = mediaAsset(editor, shape)
    if (asset?.type !== 'image' || asset.props.isAnimated) continue
    const src = asset.props.src
    if (!isViewUrl(src)) continue
    const ref = refFromUrl(src)
    if (viewUrl(ref) === src && ['input', 'output', 'temp'].includes(ref.type)
      && /\.(png|jpe?g|webp)$/i.test(ref.filename)) sources.add(src)
  }
  return sources
}

export function htmlPackage(editor: Editor, source: string) {
  const allowed = pageImages(editor)
  const files = new Map<string, string>()
  const edits: { start: number; end: number; path: string }[] = []
  // Avoid loading any subresources while inspecting markup. Keep scripts, comments,
  // text, and fragment links byte-for-byte instead of serializing the DOM.
  const stack: DefaultTreeAdapterTypes.Node[] = [parse(source, { sourceCodeLocationInfo: true })]
  while (stack.length) {
    const node = stack.pop()!
    if ('childNodes' in node) for (let i = node.childNodes.length - 1; i >= 0; i--) stack.push(node.childNodes[i])
    if (!('tagName' in node) || node.namespaceURI !== html.NS.HTML) continue
    if (node.tagName === 'base' || node.tagName === 'picture') unavailable()
    if (node.tagName !== 'img') continue
    const src = node.attrs.find(a => a.name === 'src')?.value
    const loc = node.sourceCodeLocation?.attrs?.src
    if (!src || !loc || node.attrs.some(a => a.name === 'srcset')) unavailable()
    if (src.startsWith('data:image/')) continue
    const local = src.startsWith(location.origin + '/') ? src.slice(location.origin.length) : src
    if (!allowed.has(local)) unavailable()
    const ext = refFromUrl(local).filename.split('.').pop()!.toLowerCase()
    if (!files.has(local)) files.set(local, `assets/${files.size + 1}.${ext}`)
    edits.push({ start: loc.startOffset, end: loc.endOffset, path: files.get(local)! })
  }
  if (!files.size) unavailable()
  const parts: string[] = []
  let i = 0
  for (const { start, end, path } of edits.sort((a, b) => a.start - b.start)) {
    if (start < i) unavailable()
    parts.push(source.slice(i, start), `src="./${path}"`)
    i = end
  }
  parts.push(source.slice(i))
  return { source, files, markup: parts.join('') }
}

export async function packageZip(editor: Editor, plan: ReturnType<typeof htmlPackage>) {
  const entries: Record<string, Uint8Array> = {}
  entries['index.html'] = new Uint8Array(await htmlDownload(plan.markup).arrayBuffer())
  const allowed = pageImages(editor)
  let remaining = 64 * 1024 * 1024
  for (const [src, path] of plan.files) {
    if (!allowed.has(src)) unavailable()
    const response = await fetch(src, { mode: 'same-origin', redirect: 'error' })
    if (!response.ok) unavailable()
    if (Number(response.headers.get('Content-Length')) > remaining) throw new HtmlPackageError(t('embedToolbar.zipSize'))
    const blob = await response.blob()
    if ((remaining -= blob.size) < 0) throw new HtmlPackageError(t('embedToolbar.zipSize'))
    const type = path.endsWith('.jpg') ? 'jpeg' : path.split('.').pop()
    if (blob.type !== `image/${type}` || !blob.size) unavailable()
    entries[path] = new Uint8Array(await blob.arrayBuffer())
  }
  return new Blob([zipSync(entries, { level: 0 }) as BlobPart], { type: 'application/zip' })
}
