import { useId, useLayoutEffect, useRef, useState } from 'react'

import { t } from '../i18n'
import { useEscape } from './escape'
import { Icons } from './icons'

export type ReviewedArtboardImage = { src: string; width: number; height: number }
type ReviewOption = { id: string; label: string; letter: string; image?: ReviewedArtboardImage }

export function ReviewedArtboardPreview({ options, active, onPreview, onClose }: {
  options: ReviewOption[]
  active: ReviewOption & { image: ReviewedArtboardImage }
  onPreview: (id: string) => void
  onClose: () => void
}) {
  const titleId = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const viewport = useRef<HTMLDivElement>(null)
  const [nativeSize, setNativeSize] = useState(false)
  const { src, width, height } = active.image

  useLayoutEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal()
  }, [])
  useEscape(true, () => dialog.current?.close())

  useLayoutEffect(() => {
    const view = viewport.current
    if (!nativeSize || !view) return
    view.scrollTo((view.scrollWidth - view.clientWidth) / 2, (view.scrollHeight - view.clientHeight) / 2)
  }, [nativeSize])

  return (
    <dialog ref={dialog} onClose={onClose} className="ca-art-review" aria-labelledby={titleId}>
      <div className="ca-art-review__head">
        <div className="ca-art-review__details">
          <h2 id={titleId}>{t('chatMessage.reviewArtboards')}</h2>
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
        <div className="ca-art-review__media">
          <img src={src} width={width} height={height} draggable={false} alt={active.label} data-testid="reviewed-artboard-image" />
        </div>
      </div>
      <div className="ca-art-review__controls">
        <div className="ca-art-review__group" role="group" aria-label={t('chatMessage.reviewArtboards')}>
          {options.map((option) => (
            <button key={option.id} type="button" className="ca-art-review__button"
              aria-label={`${option.letter}. ${option.label}`} title={option.label}
              disabled={!option.image} aria-pressed={option.id === active.id} onClick={() => onPreview(option.id)}>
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
