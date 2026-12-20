import type { Editor } from 'tldraw'

import { refKindOf, srcOf, type RefShape } from '../agent'
import { referenceWindow } from '../canvasReference'
import { imageUrl } from '../comfy'
import { Icons } from './icons'

export function RefThumb({ editor, s }: { editor: Editor; s: RefShape }) {
  const kind = refKindOf(s)
  if (kind === 'audio') return <span className="ca-icon">{Icons.music}</span>
  const src = srcOf(editor, s) ?? ''
  if (kind === 'video') return <video src={src} muted preload="metadata" />
  const area = referenceWindow(s)
  const asset = s.type === 'image' && s.props.assetId && editor.getAsset(s.props.assetId)
  if (!area || !asset || asset.type !== 'image') return <img src={imageUrl(src)} alt="" />
  const { w, h } = asset.props
  const { left, top, right, bottom, flipX, flipY, circle } = area
  const box = [left * w, top * h, (right - left) * w, (bottom - top) * h].join(' ')
  return (
    <svg width="100%" height="100%" viewBox={box} preserveAspectRatio="xMidYMid slice"
      aria-hidden="true" style={{ borderRadius: circle ? '50%' : 4, overflow: 'hidden' }}>
      <image href={imageUrl(src)} width={w} height={h}
        transform={`translate(${flipX ? w : 0} ${flipY ? h : 0}) scale(${flipX ? -1 : 1} ${flipY ? -1 : 1})`} />
    </svg>
  )
}
