// Map a source rectangle to a convex quad in a transparent local layer.
type Crop = { left: number; top: number; right: number; bottom: number }
type Cylinder = { sweep_deg: number; bow: number; shade: number }
type Perspective = { quad: number[]; feather_px: number; cylinder?: Cylinder }

// The quad encloses the entire curved patch. Inverse orthographic projection
// recovers the arc length to sample, and the surface depth at that position.
function cylindricalMap({ sweep_deg, bow, shade }: Cylinder) {
  if (!Number.isFinite(sweep_deg) || sweep_deg < 1 || sweep_deg > 180 ||
      !Number.isFinite(bow) || Math.abs(bow) > 0.25 ||
      !Number.isFinite(shade) || shade < 0 || shade > 1) {
    throw new Error('Invalid cylinder sweep_deg, bow or shade')
  }
  const halfAngle = sweep_deg * Math.PI / 360
  const radius = Math.sin(halfAngle)
  const depth = 1 - Math.cos(halfAngle)
  return (x: number, y: number) => {
    const offset = Math.max(-1, Math.min(1, (2 * x - 1) * radius))
    const falloff = (1 - Math.sqrt(1 - offset * offset)) / depth
    const top = Math.max(0, bow) - bow * falloff
    return {
      u: 0.5 + Math.asin(offset) / (2 * halfAngle),
      v: (y - top) / (1 - Math.abs(bow)),
      gain: 1 - shade * falloff,
      height: 1 - Math.abs(bow),
    }
  }
}

export function projection(width: number, height: number, spec: Perspective) {
  const { quad, feather_px: feather } = spec ?? {}
  if (!Number.isInteger(width) || !Number.isInteger(height) ||
      !Array.isArray(quad) || quad.length !== 8 || !quad.every(n => Number.isFinite(n) && n >= 0 && n <= 1) ||
      !Number.isFinite(feather) || feather < 0 || feather > 32) {
    throw new Error('Perspective needs integer dimensions, four normalized xy pairs and feather_px from 0 to 32')
  }
  const wrap = spec.cylinder === undefined ? undefined : cylindricalMap(spec.cylinder)
  const points = [0, 2, 4, 6].map(i => ({ x: quad[i] * width, y: quad[i + 1] * height }))
  const edges = points.map((p, i) => {
    const q = points[(i + 1) % 4]
    const dx = q.x - p.x
    const dy = q.y - p.y
    const length = Math.hypot(dx, dy)
    const distance = (x: number, y: number) => ((y - p.y) * dx - (x - p.x) * dy) / length
    const r = points[(i + 2) % 4]
    if (!(distance(r.x, r.y) > 1e-6)) throw new Error('Quad must be convex and clockwise from top left')
    return distance
  })

  // In the affine basis TL, TR, BL the fourth corner BR is (a,b).
  // Undo the remaining projective distortion with one shared denominator.
  const [top, right, bottom, left] = edges
  const [, tr, br, bl] = points
  const sx = left(tr.x, tr.y)
  const sy = top(bl.x, bl.y)
  const a = left(br.x, br.y) / sx
  const b = top(br.x, br.y) / sy
  const d = a + b - 1
  return async (src: ImageData, crop: Crop, checkPlacement: () => void) => {
    const out = new ImageData(width, height)
    const ox = crop.left * src.width
    const oy = crop.top * src.height
    const w = crop.right * src.width - ox
    const h = crop.bottom * src.height - oy
    // Clamp bilinear taps to pixel centers inside the crop, never adjacent artwork.
    const minX = Math.ceil(ox - 0.5)
    const minY = Math.ceil(oy - 0.5)
    const maxX = Math.ceil(ox + w - 0.5) - 1
    const maxY = Math.ceil(oy + h - 0.5) - 1
    if (minX > maxX || minY > maxY) throw new Error('Perspective crop must contain a pixel center')
    let count = 0
    // Yield between row groups on large layers. A user may edit the frame
    // while we're working, so recheck the source and destination on resume.
    let startTime = performance.now()
    let pending = 0
    for (let y = 0.5; y < height; y++) {
      if (pending >= 65536) {
        pending = 0
        if (performance.now() - startTime >= 10) {
          await new Promise(resolve => setTimeout(resolve, 0))
          checkPlacement()
          startTime = performance.now()
        }
      }
      pending += width
      for (let x = 0.5; x < width; x++) {
        const l = left(x, y)
        const t = top(x, y)
        let distance = Math.min(l, t, right(x, y), bottom(x, y))
        if (distance < 0) continue
        const X = l / sx
        const Y = t / sy
        const factor = d / (1 - (1 - d / a) * X - (1 - d / b) * Y)
        let tx = X * factor / a
        let ty = Y * factor / b
        let gain = 1
        if (wrap) {
          const mapped = wrap(tx, ty)
          if (mapped.v < 0 || mapped.v > 1) continue
          tx = mapped.u
          ty = mapped.v
          gain = mapped.gain
          const span = (t + bottom(x, y)) * mapped.height
          distance = Math.min(distance, span * Math.min(ty, 1 - ty))
        }
        const coverage = Math.min(1, (distance + 0.5) / (1 + feather))
        const u = Math.max(minX, Math.min(maxX, ox + w * tx - 0.5))
        const v = Math.max(minY, Math.min(maxY, oy + h * ty - 0.5))
        const i = Math.floor(u)
        const j = Math.floor(v)
        const du = u - i
        const dv = v - j
        const start = 4 * (j * src.width + i)
        const dx = i < maxX ? 4 : 0
        const dy = j < maxY ? 4 * src.width : 0
        const index = 4 * (Math.floor(y) * width + Math.floor(x))
        let w00 = 1 - du, w10 = du, w01 = 1 - du, w11 = du
        let alpha = 255
        const kAlpha = start + 3
        const a00 = src.data[kAlpha], a10 = src.data[kAlpha + dx]
        const a01 = src.data[kAlpha + dy], a11 = src.data[kAlpha + dy + dx]
        if (a00 !== 255 || a10 !== 255 || a01 !== 255 || a11 !== 255) {
          // Premultiply the horizontal weights so transparent colors cannot bleed.
          w00 *= a00
          w10 *= a10
          w01 *= a01
          w11 *= a11
          alpha = (w00 + w10) * (1 - dv) + (w01 + w11) * dv
          if (!alpha) continue
          gain /= alpha // Return straight RGB before applying edge coverage.
        }
        const outputAlpha = Math.round(alpha * coverage)
        if (!outputAlpha) continue
        for (let c = 0; c < 3; c++) {
          const k = start + c
          const row1 = src.data[k] * w00 + src.data[k + dx] * w10
          const row2 = src.data[k + dy] * w01 + src.data[k + dy + dx] * w11
          out.data[index + c] = (row1 * (1 - dv) + row2 * dv) * gain
        }
        out.data[index + 3] = outputAlpha
        count++
      }
    }
    return { pixels: out, projected_pixels: count }
  }
}
