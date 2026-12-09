import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent } from 'react'
import { atom, useValue, type Editor, type TLShapeId } from 'tldraw'

import { imageUrl } from '../comfy'
import { mediaAsset } from '../jobs'
import { Icons } from './icons'
import { useEscape } from './escape'
import { t } from '../i18n'

export const lightboxAtom = atom<TLShapeId | null>('lightbox', null)

interface Item { id: TLShapeId; src: string; name: string; video: boolean }
interface Point { x: number; y: number }
const origin: Point = { x: 0, y: 0 }

function clampPan(pan: Point, image: HTMLImageElement, zoom: number, turn: number): Point {
  const viewport = image.parentElement!
  const vertical = turn % 180 !== 0
  const width = vertical ? image.offsetHeight : image.offsetWidth
  const height = vertical ? image.offsetWidth : image.offsetHeight
  const limitX = Math.max(0, (width * zoom - viewport.clientWidth) / 2)
  const limitY = Math.max(0, (height * zoom - viewport.clientHeight) / 2)
  const x = Math.min(limitX, Math.max(-limitX, pan.x))
  const y = Math.min(limitY, Math.max(-limitY, pan.y))
  return x === pan.x && y === pan.y ? pan : { x, y }
}

function mediaItems(editor: Editor): Item[] {
  return editor.getCurrentPageShapesSorted().flatMap((s) => {
    const asset = mediaAsset(editor, s)
    if (!asset) return []
    return [{ id: s.id, src: asset.props.src, name: asset.props.name, video: asset.type === 'video' }]
  })
}

export function Lightbox({ editor }: { editor: Editor }) {
  const id = useValue(lightboxAtom)
  const items = useValue('lightbox items', () => (id ? mediaItems(editor) : []), [editor, id])
  const [zoom, setZoom] = useState(1)
  const [muted, setMuted] = useState(false)
  const [turn, setTurn] = useState(0)
  const [pan, setPan] = useState(origin)
  const [dragging, setDragging] = useState(false)
  const imageRef = useRef<HTMLImageElement>(null)
  const drag = useRef<{ pointer: number; start: Point; pan: Point }>(null)
  const index = items.findIndex((i) => i.id === id)
  useEscape(!!id, () => lightboxAtom.set(null))
  const item = items[index]

  useLayoutEffect(() => {
    setZoom(1)
    setTurn(0)
    setPan(origin)
    setDragging(false)
    drag.current = null
  }, [id])

  useLayoutEffect(() => {
    const image = imageRef.current
    if (!image) return
    const constrain = () => setPan((position) => clampPan(position, image, zoom, turn))
    constrain()
    const observer = new ResizeObserver(constrain)
    observer.observe(image)
    observer.observe(image.parentElement!)
    return () => observer.disconnect()
  }, [id, item?.video, zoom, turn])

  useEffect(() => {
    if (!id) return
    const go = (d: number) => items.length && lightboxAtom.set(items[(index + d + items.length) % items.length].id)
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'ArrowLeft') go(-1)
      else if (e.key === 'ArrowRight') go(1)
      else return
      e.stopPropagation()
      e.preventDefault()
    }
    document.addEventListener('keydown', onKey, true)
    return () => document.removeEventListener('keydown', onKey, true)
  }, [id, items, index])

  if (!item) return null
  const go = (d: number) => lightboxAtom.set(items[(index + d + items.length) % items.length].id)
  const style = { transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom}) rotate(${turn}deg)` }
  const startPan = (e: PointerEvent<HTMLImageElement>) => {
    if (zoom <= 1 || e.button !== 0 || drag.current) return
    e.currentTarget.setPointerCapture(e.pointerId)
    drag.current = { pointer: e.pointerId, start: { x: e.clientX, y: e.clientY }, pan }
    setDragging(true)
  }
  const movePan = (e: PointerEvent<HTMLImageElement>) => {
    const active = drag.current
    if (active?.pointer !== e.pointerId) return
    const next = { x: active.pan.x + e.clientX - active.start.x, y: active.pan.y + e.clientY - active.start.y }
    setPan(clampPan(next, e.currentTarget, zoom, turn))
  }
  const endPan = (e: PointerEvent<HTMLImageElement>) => {
    if (drag.current?.pointer !== e.pointerId) return
    drag.current = null
    setDragging(false)
  }

  return (
    <div className="ca-lightbox" onPointerDown={(e) => { e.stopPropagation(); if (e.target === e.currentTarget) lightboxAtom.set(null) }} onWheel={(e) => setZoom((z) => Math.min(8, Math.max(0.2, z * (e.deltaY < 0 ? 1.1 : 0.9))))}>
      {item.video ? <video src={item.src} controls autoPlay muted={muted} style={style} /> : (
        <img key={item.id} ref={imageRef} src={imageUrl(item.src)} alt="" style={style} draggable={false}
          data-zoomed={zoom > 1 || undefined} data-dragging={dragging || undefined}
          onPointerDown={startPan} onPointerMove={movePan} onPointerUp={endPan}
          onPointerCancel={endPan} onLostPointerCapture={endPan} />
      )}
      <button type="button" className="ca-lightbox__nav" data-side="left" title={t('lightbox.previous')} onClick={() => go(-1)}><span className="ca-icon">{Icons.next}</span></button>
      <button type="button" className="ca-lightbox__nav" data-side="right" title={t('lightbox.next')} onClick={() => go(1)}><span className="ca-icon">{Icons.next}</span></button>
      <div className="ca-bar ca-lightbox__bar">
        <button type="button" className="ca-bar__btn ca-bar__btn--icon" title={t('lightbox.rotateLeft')} onClick={() => setTurn(turn - 90)}><span className="ca-icon" style={{ transform: 'scaleX(-1)' }}>{Icons.replace}</span></button>
        <button type="button" className="ca-bar__btn ca-bar__btn--icon" title={t('lightbox.rotateRight')} onClick={() => setTurn(turn + 90)}><span className="ca-icon">{Icons.replace}</span></button>
        <button type="button" className="ca-bar__btn ca-bar__btn--icon" title={t('common.zoomOut')} onClick={() => setZoom((value) => Math.max(0.2, value / 1.25))}><span className="ca-icon">{Icons.minus}</span></button>
        <span className="ca-lightbox__zoom">{Math.round(zoom * 100)}%</span>
        <button type="button" className="ca-bar__btn ca-bar__btn--icon" title={t('common.zoomIn')} onClick={() => setZoom((value) => Math.min(8, value * 1.25))}><span className="ca-icon">{Icons.plus}</span></button>
        {item.video && <button type="button" className="ca-bar__btn ca-bar__btn--icon" title={muted ? t('lightbox.unmute') : t('lightbox.mute')} onClick={() => setMuted(!muted)}><span className="ca-icon">{muted ? Icons.soundOff : Icons.sound}</span></button>}
        <div className="ca-bar__sep" />
        <a className="ca-bar__btn ca-bar__btn--icon" href={item.src} download={item.name} title={t('common.download')}><span className="ca-icon">{Icons.download}</span></a>
        <button type="button" className="ca-bar__btn ca-bar__btn--icon" title={t('common.close')} onClick={() => lightboxAtom.set(null)}><span className="ca-icon">{Icons.close}</span></button>
      </div>
      <div className="ca-lightbox__count">{index + 1} / {items.length}</div>
    </div>
  )
}
