import type { Editor } from 'tldraw'

type Bounds = { x: number; y: number; w: number; h: number }

// tldraw splits inset equally between opposing edges. The floating controls need more room below.
export function deliveryView(bounds: Bounds, width: number, height: number, controls: number) {
  const side = Math.min(56, width / 6)
  const top = Math.min(56, height / 6)
  const bottom = Math.max(top, Math.min(controls + 12, height * 0.45))
  const zoom = Math.min(1, (width - 2 * side) / bounds.w, (height - top - bottom) / bounds.h)
  // Keep a short or wide board centered when it already clears the controls.
  const lift = Math.max(0, bottom - (height - bounds.h * zoom) / 2)
  return { target: { x: bounds.x, y: bounds.y + lift / zoom, w: bounds.w, h: bounds.h }, zoom }
}

export function fitDelivery(editor: Editor, bounds: Bounds) {
  const canvas = editor.getContainer().closest('.ca-canvas')
  const tools = canvas?.querySelector('.ca-tools')?.getBoundingClientRect()
  const { w, h } = editor.getViewportScreenBounds()
  if (!canvas || !tools?.height || w <= 0 || h <= 0 || bounds.w <= 0 || bounds.h <= 0) {
    editor.zoomToBounds(bounds, { inset: 112, targetZoom: 1 })
    return
  }
  const { target, zoom } = deliveryView(bounds, w, h, canvas.getBoundingClientRect().bottom - tools.top)
  editor.zoomToBounds(target, { inset: 0, targetZoom: zoom })
}
