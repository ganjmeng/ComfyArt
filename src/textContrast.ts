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

type Paint = NonNullable<ReturnType<typeof hexPaint>>

function overOpaque(ink: Paint, paper: Paint, opacity = 1): Paint {
  const alpha = opacity * ink.a
  const mix = (fg: number, bg: number) => fg * alpha + bg * (1 - alpha)
  return { r: mix(ink.r, paper.r), g: mix(ink.g, paper.g), b: mix(ink.b, paper.b), a: 1 }
}

// Callers discover overlays from the text down. Paint back to front, keeping
// fractional channels until both background and text are fully composited.
export function lowTextContrast(ink: Paint | undefined, paper: Paint | undefined, opacity = 1,
  overlays: readonly Paint[] = [], tints: readonly Paint[] = []) {
  if (!ink) return false
  const luminances = (base: Paint) => {
    let background = base
    for (let i = overlays.length - 1; i >= 0; i--) background = overOpaque(overlays[i], background)
    let foreground = overOpaque(ink, background, opacity)
    // Above the text each tint affects both the glyph and its surroundings.
    for (const tint of tints) {
      foreground = overOpaque(tint, foreground)
      background = overOpaque(tint, background)
    }
    return {
      front: textLuminance(foreground.r, foreground.g, foreground.b),
      back: textLuminance(background.r, background.g, background.b),
    }
  }
  if (paper?.a === 1) {
    const { front, back } = luminances(paper)
    return (Math.max(front, back) + .05) / (Math.min(front, back) + .05) < 3
  }
  if (!overlays.length && !tints.length) return false
  // With normal blending, each luminance increases monotonically with
  // every base channel. Bound the two luminances independently: the ratio
  // itself can peak on a midtone. Warn only if neither polarity can reach 3.
  const dark = luminances({ r: 0, g: 0, b: 0, a: 1 })
  const light = luminances({ r: 1, g: 1, b: 1, a: 1 })
  return (light.front + .05) / (dark.back + .05) < 3 &&
    (light.back + .05) / (dark.front + .05) < 3
}
