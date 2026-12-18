// Work in original pixel coordinates. Matching details inside a closed silhouette
// must survive even when they are the exact same color as the backdrop.
export type EdgeKey = { color: string; tolerance: number; softness: number }

export function clearEdgeColor({ width, height, data }: ImageData, key: EdgeKey) {
  const rgb = Number.parseInt(key.color.slice(1), 16)
  const bg = [rgb >> 16, (rgb >> 8) & 255, rgb & 255]
  const size = width * height
  const seen = new Uint8Array(size)
  const queue = new Uint32Array(size)
  let count = 0
  let cleared = 0

  function visit(i: number) {
    if (seen[i]) return
    seen[i] = 1
    const p = 4 * i
    const distance = Math.max(Math.abs(data[p] - bg[0]), Math.abs(data[p + 1] - bg[1]), Math.abs(data[p + 2] - bg[2]))
    if (distance <= key.tolerance) {
      data[p + 3] = 0
      cleared++
    } else if (distance < key.tolerance + key.softness) {
      const alpha = (distance - key.tolerance) / key.softness
      // Undo the backdrop contribution at antialiased edges before compositing.
      for (let c = 0; c < 3; c++) data[p + c] = bg[c] + (data[p + c] - bg[c]) / alpha
      data[p + 3] = 255 * alpha
    } else {
      return
    }
    queue[count++] = i
  }

  for (let x = 0; x < width; x++) {
    visit(x)
    visit(size - width + x)
  }
  for (let y = 0; y < size; y += width) {
    visit(y)
    visit(y + width - 1)
  }
  // Four-way connectivity prevents leaking through diagonally touching edges.
  for (let head = 0; head < count; head++) {
    const i = queue[head]
    if (i >= width) visit(i - width)
    if (i + width < size) visit(i + width)
    if (i % width) visit(i - 1)
    if ((i + 1) % width) visit(i + 1)
  }
  return { cleared_pixels: cleared, softened_pixels: count - cleared }
}
