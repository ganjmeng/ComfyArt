/** CSS generic families stay unquoted. Every other name is quoted so a leading digit or a comma stays one family. */
const GENERIC_FAMILIES = new Set([
  'serif', 'sans-serif', 'monospace', 'cursive', 'fantasy', 'system-ui',
  'ui-serif', 'ui-sans-serif', 'ui-monospace', 'ui-rounded', 'emoji', 'math',
])

/** Keep quoted family names together, including embedded commas. */
function families(font: string): string[] {
  const out: string[] = []
  let name = '', quote = ''
  for (const ch of font) {
    if (quote) {
      if (ch === quote) quote = ''
      else name += ch
    } else if (ch === ',') {
      if (name.trim()) out.push(name.trim())
      name = ''
    } else if ((ch === '"' || ch === "'") && !name.trim()) quote = ch
    else name += ch
  }
  if (name.trim()) out.push(name.trim())
  return out
}

export function cssFamily(font: string): string {
  return families(font).map(f => GENERIC_FAMILIES.has(f.toLowerCase()) ? f : `"${f.replace(/["\\\r\n]/g, '')}"`).join(', ')
}

// The editor and exported SVG can inherit different platform defaults. Supply
// substitutes only for known standalone faces. Never replace a chosen stack.
const SUBSTITUTES = new Map([
  ['"georgia"', '"Noto Serif", "Liberation Serif", serif'],
  ['"times new roman"', '"Liberation Serif", serif'],
  ['"courier new"', '"Liberation Mono", monospace'],
  ['"arial"', '"Liberation Sans", sans-serif'],
  ['"helvetica"', '"Arial", "Liberation Sans", sans-serif'],
  ['"inter"', '"Arial", "Liberation Sans", sans-serif'],
])

export function withFontFallback(css: string): string {
  const fallback = SUBSTITUTES.get(css.toLowerCase())
  return fallback ? `${css}, ${fallback}` : css
}

// DrawingML accepts a single typeface, not a CSS list. Preserve a named
// family for machines where it is installed, even when ours lacks it.
export function pptxFontFace(font: string): string {
  const [face = 'Arial'] = families(font)
  switch (face.toLowerCase()) {
    case 'serif': case 'ui-serif': return 'Times New Roman'
    case 'monospace': case 'ui-monospace': return 'Courier New'
    default: return GENERIC_FAMILIES.has(face.toLowerCase()) ? 'Arial' : face
  }
}

/** Family stored for an uploaded font file: drop the extension and characters that split a CSS font stack. */
export function fontFamilyFromFilename(name: string): string {
  return name.replace(/\.(ttf|otf|woff2?)$/i, '').replace(/[,"']+/g, ' ').trim()
}
