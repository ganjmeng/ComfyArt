// Resolve RichView sizes in canvas pixels before thumbnail or slide scaling.
// Context-dependent lengths need a rendered preview. Older decks also used bare px strings.
export function inlinePixels(size: unknown, base: number, allowUnitless = false) {
  if (size == null) return base
  if (typeof size === 'number') return size
  if (typeof size !== 'string') return NaN
  const match = /^(\+?\d*\.?\d+)(px|em|%|pt|pc|in|cm|mm|q)?$/i.exec(size.trim())
  if (!match || (!match[2] && !allowUnitless)) return NaN
  const n = Number(match[1])
  switch (match[2]?.toLowerCase()) {
    case 'em': return n * base
    case '%': return n * base / 100
    case 'pt': return n * 96 / 72
    case 'pc': return n * 16
    case 'in': return n * 96
    case 'cm': return n * 96 / 2.54
    case 'mm': return n * 96 / 25.4
    case 'q': return n * 96 / 101.6
    default: return n
  }
}
