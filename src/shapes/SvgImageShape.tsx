import { getUncroppedSize, HTMLContainer, uniqueId, ImageShapeUtil, MediaHelpers, type SvgExportContext, type TLImageShape } from 'tldraw'

import { isViewUrl } from '../comfy'
import { t } from '../i18n'

function svgMeta(asset: { meta?: Record<string, unknown> } | null | undefined) {
  const meta = asset?.meta
  return {
    state: typeof meta?.svgState === 'string' ? meta.svgState : '',
    message: typeof meta?.svgMessage === 'string' ? meta.svgMessage : '',
  }
}

// Share the encoded source inside a single export. Repeated crops can otherwise
// put hundreds of megabytes of identical data URLs into the intermediate SVG.
const exportIds = new WeakMap<SvgExportContext, Map<string, string>>()

/** Canvas face for an admitted SVG. The download stays the original file. */
export class ComfyImageShapeUtil extends ImageShapeUtil {
  override async toSvg(shape: TLImageShape, context: SvgExportContext) {
    const asset = shape.props.assetId ? this.editor.getAsset(shape.props.assetId) : null
    if (asset?.type !== 'image' || asset.props.isAnimated || MediaHelpers.isAnimatedImageType(asset.props.mimeType) ||
        asset.props.mimeType === 'image/svg+xml' ||
        !isViewUrl(asset.props.src ?? '')) {
      return super.toSvg(shape, context)
    }
    // tldraw caches exported bytes per asset. A display thumbnail makes later exports of a
    // shared photo depend on which placement size in the project was exported first.
    const original: SvgExportContext = {
      ...context,
      resolveAssetUrl: (assetId) => this.editor.resolveAssetUrl(assetId, { shouldResolveToOriginal: true }),
    }
    const { crop, flipX, flipY, altText, w, h } = shape.props
    if (!crop || crop.isCircle || flipX || flipY) return super.toSvg(shape, original)

    const size = getUncroppedSize(shape.props, crop)
    const { w: width, h: height } = asset.props
    if (!(width > 0 && height > 0)) return super.toSvg(shape, original)
    const standalone = context.pixelRatio === null
    const key = asset.id
    let ids = exportIds.get(context)
    if (!ids) exportIds.set(context, ids = new Map())
    let id = ids.get(key)
    if (!id) {
      id = 'ca-raster-' + uniqueId()
      ids.set(key, id)
      const full = { ...shape, props: { ...shape.props, w: width, h: height, crop: null, altText: '' } }
      context.addExportDef({
        key: id,
        // Browser rasterization sizes the shared image per placement.
        getElement: async () => (
          <g id={id}>
            {!standalone && <style>{`#${id} > image { width: var(--ca-w); height: var(--ca-h) }`}</style>}
            {await super.toSvg(full, original)}
          </g>
        ),
      })
    }
    if (standalone) {
      // Desktop SVG readers may ignore CSS variables, CSS transforms and
      // nested viewport clipping. Match the image's default xMidYMid meet.
      const scale = Math.min(size.w / width, size.h / height)
      const x = (size.w - width * scale) / 2 - crop.topLeft.x * size.w
      const y = (size.h - height * scale) / 2 - crop.topLeft.y * size.h
      // Keep the browser's CSS placement and give non-CSS readers the same
      // presentation attribute. CSS overrides the attribute, it does not add to it.
      const transform = `matrix(${scale},0,0,${scale},${x},${y})`
      const clip = 'ca-crop-' + uniqueId()
      return (
        <g aria-label={altText}>
          <defs><clipPath id={clip}><rect width={w} height={h} /></clipPath></defs>
          <g clipPath={`url(#${clip})`}>
            <use href={`#${id}`} transform={transform} style={{ transform }} />
          </g>
        </g>
      )
    }
    return (
      <svg width={w} height={h} overflow="hidden" aria-label={altText}>
        {/* Match tldraw's CSS translation so fractional crops sample the same pixels. */}
        <use
          href={`#${id}`}
          style={{
            '--ca-w': `${size.w}px`,
            '--ca-h': `${size.h}px`,
            transform: `translate(${-crop.topLeft.x * size.w}px, ${-crop.topLeft.y * size.h}px)`,
          } as React.CSSProperties}
        />
      </svg>
    )
  }

  override component(shape: TLImageShape) {
    const asset = shape.props.assetId ? this.editor.getAsset(shape.props.assetId) : null
    const { state, message } = svgMeta(asset)
    if (state === 'preview_failed') {
      return (
        <HTMLContainer
          id={shape.id}
          className="ca-svg-fail"
          data-testid="svg-preview-failed"
          style={{ width: shape.props.w, height: shape.props.h, overflow: 'hidden' }}
        >
          <div className="ca-svg-fail__body">
            <svg className="ca-svg-fail__icon" viewBox="0 0 24 24" aria-hidden="true">
              <rect x="3.5" y="5" width="17" height="14" rx="2" fill="none" stroke="currentColor" strokeWidth="1.6" />
              <path d="M7 15.5l3.2-3.2 2.3 2.3 2-2L18 16" fill="none" stroke="currentColor" strokeWidth="1.6" />
              <path d="M5 5l14 14" fill="none" stroke="currentColor" strokeWidth="1.6" />
            </svg>
            <span className="ca-svg-fail__text">{message || t('wsErr.svgPreviewFailed')}</span>
          </div>
        </HTMLContainer>
      )
    }
    const image = super.component(shape)
    if (state !== 'transparent') return image
    return (
      <div className="ca-svg-checker" data-testid="svg-checker" style={{ width: shape.props.w, height: shape.props.h }}>
        {image}
      </div>
    )
  }
}
