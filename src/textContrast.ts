// Limit the estimate to known hex paints. Composite the text in sRGB
// before converting to linear light for WCAG relative luminance.
export function hexPaint(color: string) {
  let hex = color.trim()
  if (!/^#(?:[a-f0-9]{3,4}|[a-f0-9]{6}(?:[a-f0-9]{2})?)$/i.test(hex)) return
  if (hex.length <= 5) hex = hex.replace(/[a-f0-9]/gi, '$&$&')
  const channel = (i: number) => parseInt(hex.slice(i, i + 2), 16) / 255
  return { r: channel(1), g: channel(3), b: channel(5), a: hex.length === 9 ? channel(7) : 1 }
}

function textLuminance(r: number, g: number, b: number) {
  const linear = (c: number) => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4
  return .2126 * linear(r) + .7152 * linear(g) + .0722 * linear(b)
}

// Advisory for simple flat fills, not a measurement of a rendered page.
export function lowTextContrast(ink: ReturnType<typeof hexPaint>, paper: ReturnType<typeof hexPaint>, opacity = 1) {
  if (!ink || paper?.a !== 1) return false
  const alpha = opacity * ink.a
  const mix = (fg: number, bg: number) => fg * alpha + bg * (1 - alpha)
  const front = textLuminance(mix(ink.r, paper.r), mix(ink.g, paper.g), mix(ink.b, paper.b))
  const back = textLuminance(paper.r, paper.g, paper.b)
  return (Math.max(front, back) + .05) / (Math.min(front, back) + .05) < 3
}
