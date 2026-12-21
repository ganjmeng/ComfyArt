import type { Editor } from 'tldraw'

import { srcOf, type RefShape } from '../agent'
import { imageUrl } from '../comfy'
import { rotatedSize, transformedRegion } from '../layerReference'
import { Icons } from './icons'

/** Preview the selected region without uploading a temporary file for each hover or edit. */
export function RefThumb({ editor, s }: { editor: Editor; s: RefShape }) {
  if (s.type !== 'image' && s.type !== 'video') return <span className="ca-icon">{Icons.music}</span>
  const src = srcOf(editor, s) ?? ''
  if (s.type === 'video') return <video src={src} muted preload="metadata" />
  const region = transformedRegion(s)
  if (!region) return <img src={imageUrl(src)} alt="" />

  const { crop, flipX, flipY } = region
  const { w, h } = s.props
  const fullW = w / (crop.right - crop.left)
  const fullH = h / (crop.bottom - crop.top)
  const rotation = region.rotation ?? 0
  const { width, height } = rotatedSize(w, h, rotation)
  return (
    <svg aria-hidden width="100%" height="100%" overflow="hidden"
      viewBox={`${-width / 2} ${-height / 2} ${width} ${height}`}
      preserveAspectRatio={rotation ? 'xMidYMid meet' : 'xMidYMid slice'}>
      <g transform={`rotate(${rotation * 180 / Math.PI}) scale(${flipX ? -1 : 1} ${flipY ? -1 : 1})`}>
        <svg x={-w / 2} y={-h / 2} width={w} height={h} overflow="hidden"
          viewBox={`${crop.left * fullW} ${crop.top * fullH} ${w} ${h}`}
          style={{ clipPath: region.circle ? 'ellipse(50% 50% at center)' : undefined }}>
          <image href={imageUrl(src)} width={fullW} height={fullH} preserveAspectRatio="none" />
        </svg>
      </g>
    </svg>
  )
}
