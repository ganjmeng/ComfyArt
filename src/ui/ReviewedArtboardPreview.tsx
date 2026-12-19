import { type MouseEvent, useId, useLayoutEffect, useRef, useState } from 'react'

import { t } from '../i18n'
import { useEscape } from './escape'
import { Icons } from './icons'

export type ReviewedArtboardImage = { src: string; width: number; height: number }
type ReviewOption = { id: string; label: string; letter: string; image?: ReviewedArtboardImage }

export function ReviewedArtboardPreview({ title, options, active, onPreview, onClose }: {
  title: string
  options: ReviewOption[]
  active: ReviewOption & { image: ReviewedArtboardImage }
  onPreview: (id: string) => void
  onClose: () => void
}) {
  const titleId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const image = useRef<HTMLImageElement>(null)
  const focus = useRef({ x: 0.5, y: 0.5 })
  const [nativeSize, setNativeSize] = useState(false)
  const { src, width, height } = active.image

  useLayoutEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal()
  }, [])
  useEscape(true, () => dialog.current?.close())

  function toggleZoom(event: MouseEvent<HTMLButtonElement>) {
    if (nativeSize) return setNativeSize(false)
    const rect = image.current?.getBoundingClientRect()
    if (rect && event.detail) {
      // object-fit: contain leaves padding inside the image element.
      const scale = Math.min(rect.width / width, rect.height / height)
      const x = 0.5 + (event.clientX - rect.left - rect.width / 2) / (width * scale)
      const y = 0.5 + (event.clientY - rect.top - rect.height / 2) / (height * scale)
      if (x < 0 || x > 1 || y < 0 || y > 1) return
      focus.current = { x, y }
    }
    setNativeSize(true)
  }

  function preview(id: string) {
    const view = viewport.current
    if (nativeSize && view) {
      // Include manual pans, even when the next option has a different resolution.
      focus.current = {
        x: (view.scrollLeft + view.clientWidth / 2) / view.scrollWidth,
        y: (view.scrollTop + view.clientHeight / 2) / view.scrollHeight,
      }
    }
    onPreview(id)
  }

  useLayoutEffect(() => {
    const view = viewport.current
    if (!view) return
    if (!nativeSize) {
      focus.current = { x: 0.5, y: 0.5 }
      return
    }
    view.scrollTo(focus.current.x * width - view.clientWidth / 2, focus.current.y * height - view.clientHeight / 2)
  }, [nativeSize, src, width, height])

  return (
    <dialog ref={dialog} onClose={onClose} className="ca-art-review" aria-labelledby={titleId}>
      <div className="ca-art-review__head">
        <div className="ca-art-review__details">
          <h2 id={titleId}>{title}</h2>
          <span className="ca-art-review__name">{active.label}</span>
          <span className="ca-art-review__size">{width} × {height}</span>
        </div>
        <button type="button" autoFocus className="ca-art-review__button ca-art-review__close"
          aria-label={t('common.close')} onClick={() => dialog.current?.close()}>
          <span className="ca-icon">{Icons.close}</span>
        </button>
      </div>
      <div ref={viewport} className="ca-art-review__viewport" data-native={nativeSize || undefined}
        role="region" tabIndex={nativeSize ? 0 : undefined} aria-label={active.label}
        data-testid="reviewed-artboard-viewport">
        <button type="button" className="ca-art-review__media" onClick={toggleZoom}
          aria-label={`${nativeSize ? t('chatMessage.fitArtboard') : t('common.zoomIn')} · ${active.label}`}>
          <img ref={image} src={src} width={width} height={height} draggable={false} alt={active.label} data-testid="reviewed-artboard-image" />
        </button>
      </div>
      <div className="ca-art-review__controls">
        <div className="ca-art-review__group" role="group" aria-label={title}>
          {options.length > 1 && options.map((option) => (
            <button key={option.id} type="button" className="ca-art-review__button"
              aria-label={`${option.letter}. ${option.label}`} title={option.label}
              disabled={!option.image} aria-pressed={option.id === active.id} onClick={() => preview(option.id)}>
              {option.letter}
            </button>
          ))}
        </div>
        <div className="ca-art-review__group">
          <button type="button" className="ca-art-review__button" aria-pressed={!nativeSize}
            onClick={() => setNativeSize(false)}>{t('chatMessage.fitArtboard')}</button>
          <button type="button" className="ca-art-review__button" aria-pressed={nativeSize}
            onClick={() => setNativeSize(true)}>1:1</button>
        </div>
      </div>
    </dialog>
  )
}
