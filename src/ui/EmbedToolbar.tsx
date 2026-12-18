import { useLayoutEffect, useRef } from 'react'
import { atom, useEditor, useValue, type TLShape } from 'tldraw'

import { uploadImage } from '../comfy'
import { errorText, placeMedia, toMedia } from '../jobs'
import { download, downloadUrl } from '../psd'
import { AUDIO, HTML, LOTTIE, MODEL, snapshots, type HtmlShape, type ModelShape } from '../shapes/EmbedShapes'
import { ColorPicker } from './ColorPicker'
import { useEscape } from './escape'
import { htmlDownload, HtmlEmbedFrame } from './HtmlEmbedFrame'
import { HtmlPackageButton } from './HtmlPackageButton'
import { Icons } from './icons'
import { selectionToolbarPosition } from './panelPlace'
import { useElementSize, useSelectionRect } from './selection'
import { t } from '../i18n'

const EMBEDS = [LOTTIE, MODEL, HTML, AUDIO]

export const htmlPreviewAtom = atom<string | null>('html preview', null)

export function HtmlPreview() {
  const html = useValue(htmlPreviewAtom)
  const dialog = useRef<HTMLDialogElement>(null)
  const close = () => dialog.current?.close()
  useEscape(html !== null, close)
  useLayoutEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal()
  }, [html])
  if (html === null) return null
  return (
    <dialog ref={dialog} className="ca-modal ca-htmlpreview" aria-label={t('embedToolbar.preview')}
      onClose={() => htmlPreviewAtom.set(null)}
      onPointerDown={(e) => {
        e.stopPropagation()
        if (e.target !== e.currentTarget) return
        e.preventDefault() // Keep pointer focus from overriding the dialog's return focus.
        close()
      }}>
      <span className="ca-htmlpreview__title">{t('embedToolbar.preview')}</span>
      <button type="button" className="ca-panel__icon ca-htmlpreview__close"
        title={t('embedToolbar.closePreview')} aria-label={t('embedToolbar.closePreview')} onClick={close}>{Icons.close}</button>
      <HtmlEmbedFrame title={t('embedToolbar.preview')} source={html} />
    </dialog>
  )
}

export function EmbedToolbar({ onError }: { onError: (msg: string) => void }) {
  const editor = useEditor()
  const shape = useValue('embed', () => {
    const s = editor.getOnlySelectedShape()
    return s && EMBEDS.includes(s.type) ? s : null
  }, [editor]) as TLShape | null
  const editing = useValue('embed editing', () => !!shape && editor.getEditingShapeId() === shape.id, [editor, shape?.id])
  const rect = useSelectionRect()
  const bar = useRef<HTMLDivElement>(null)
  const size = useElementSize(bar, { w: 0, h: 44 })
  if (!shape || !rect) return null
  const { left, top } = selectionToolbarPosition(editor.getContainer(), rect, size)
  const p = shape.props as { name: string; src?: string }
  const fail = (e: unknown) => onError(errorText(e))

  const exportView = async () => {
    const snap = snapshots.get(shape.id)
    if (!snap) return
    const ref = await uploadImage(await snap(), `${p.name}-view.png`)
    const b = editor.getShapePageBounds(shape)!
    editor.select(placeMedia(editor, await toMedia(ref, 'image'), t('embedToolbar.snapshot', p.name), b.maxX + 40, b.y, b.w))
  }

  return (
    <div ref={bar} className="ca-bar ca-toolbar" style={{ left, top }} onPointerDown={(e) => e.stopPropagation()}>
      <span className="ca-bar__label">{p.name}</span>
      <div className="ca-bar__sep" />
      {shape.type === MODEL && (
        <>
          <button type="button" className="ca-bar__btn" onClick={() => editor.updateShape<ModelShape>({ id: shape.id as ModelShape['id'], type: MODEL, props: { spin: !(shape as ModelShape).props.spin } })}>
            <span className="ca-icon">{Icons.rotate}</span><span>{(shape as ModelShape).props.spin ? t('embedToolbar.stopRotating') : t('embedToolbar.startRotating')}</span>
          </button>
          <ColorPicker value={(shape as ModelShape).props.bg} title={t('library.background')} allowNone onChange={(v) => editor.updateShape<ModelShape>({ id: shape.id as ModelShape['id'], type: MODEL, props: { bg: v } })} />
          <button type="button" className="ca-bar__btn" onClick={() => void exportView().catch(fail)}><span className="ca-icon">{Icons.image}</span><span>{t('embedToolbar.exportCurrentView')}</span></button>
        </>
      )}
      {shape.type === HTML && (
        <button type="button" className="ca-bar__btn" onClick={() => htmlPreviewAtom.set((shape as HtmlShape).props.html)}><span className="ca-icon">{Icons.preview}</span><span>{t('embedToolbar.preview')}</span></button>
      )}
      {shape.type !== LOTTIE && shape.type !== AUDIO && (
        <button type="button" className="ca-bar__btn" data-on={editing || undefined} onClick={() => (editing ? editor.setEditingShape(null) : editor.setEditingShape(shape.id))}>
          <span className="ca-icon">{Icons.hand}</span><span>{editing ? t('embedToolbar.exitInteraction') : t('embedToolbar.interact')}</span>
        </button>
      )}
      <div className="ca-bar__sep" />
      {shape.type === HTML && <HtmlPackageButton key={shape.id} shape={shape as HtmlShape} onError={onError} />}
      <button
        type="button"
        className="ca-bar__btn ca-bar__btn--icon"
        aria-label={t('common.download')}
        title={t('common.download')}
        onClick={() => (shape.type === HTML
          ? download(htmlDownload((shape as HtmlShape).props.html), p.name.endsWith('.html') ? p.name : `${p.name}.html`)
          : void downloadUrl(p.src!, p.name).catch(fail))}
      >
        <span className="ca-icon">{Icons.download}</span>
      </button>
    </div>
  )
}
