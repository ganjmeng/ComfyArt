// Endpoint counts flag places to inspect. A pure color alone isn't evidence of lost detail.
type Placement = {
  x: number; y: number; width: number; height: number
  crop: { left: number; top: number; right: number; bottom: number }
}

function patch(cx: number, cy: number, left: number, top: number, right: number, bottom: number) {
  const width = Math.min(160, right - left)
  const height = Math.min(160, bottom - top)
  const x = Math.max(left, Math.min(right - width, Math.floor(cx - width / 2)))
  const y = Math.max(top, Math.min(bottom - height, Math.floor(cy - height / 2)))
  return { x, y, width, height }
}

export function toneReview(image: HTMLImageElement, result: ImageData, placement: Placement,
                           frame?: { w: number; h: number }) {
  const { data, width: w, height: h } = result
  const { crop } = placement
  // Sample source pixel centers inside the placement, before canvas scaling or occlusion.
  const left = Math.ceil(crop.left * w - 0.5), right = Math.ceil(crop.right * w - 0.5)
  const top = Math.ceil(crop.top * h - 0.5), bottom = Math.ceil(crop.bottom * h - 0.5)
  const counts = { sampled_px: 0, new_low_px: 0, new_high_px: 0, new_black_px: 0, new_white_px: 0 }
  if (left >= right || top >= bottom) return counts

  // Read one tile row at a time instead of keeping a second full-size pixel buffer.
  const size = 64
  const width = right - left
  const strip = Object.assign(document.createElement('canvas'), { width, height: size })
  const ctx = strip.getContext('2d', { willReadFrequently: true })!
  const tiles = new Uint16Array(Math.ceil(width / size))
  let peak = 0, px = 0, py = 0
  for (let y = top; y < bottom; y += size) {
    const rows = Math.min(size, bottom - y)
    ctx.clearRect(0, 0, width, rows)
    ctx.drawImage(image, left, y, width, rows, 0, 0, width, rows)
    const prev = ctx.getImageData(0, 0, width, rows).data
    tiles.fill(0)
    for (let row = 0; row < rows; row++) {
      let i = 4 * ((y + row) * w + left), j = 4 * row * width
      for (let col = 0; col < width; col++, i += 4, j += 4) {
        if (!data[i + 3]) continue
        counts.sampled_px++
        const r = data[i], g = data[i + 1], b = data[i + 2]
        const low = (r === 0 && prev[j] !== 0) || (g === 0 && prev[j + 1] !== 0) || (b === 0 && prev[j + 2] !== 0)
        const high = (r === 255 && prev[j] !== 255) || (g === 255 && prev[j + 1] !== 255) || (b === 255 && prev[j + 2] !== 255)
        if (!low && !high) continue
        if (low) counts.new_low_px++
        if (high) counts.new_high_px++
        if (r + g + b === 0) counts.new_black_px++
        if (r + g + b === 765) counts.new_white_px++
        // Anchor both coordinate systems on an actual changed pixel in the busiest tile.
        const hits = ++tiles[Math.floor(col / size)]
        if (hits > peak) {
          peak = hits
          px = left + col + 0.5
          py = y + row + 0.5
        }
      }
    }
  }
  if (!peak) return counts
  const source = patch(px, py, left, top, right, bottom)
  if (!frame) return { ...counts, crop: source }
  const x = placement.x + (px / w - crop.left) / (crop.right - crop.left) * placement.width
  const y = placement.y + (py / h - crop.top) / (crop.bottom - crop.top) * placement.height
  return { ...counts, crop: source, frame_crop: patch(x, y, 0, 0, frame.w, frame.h) }
}
