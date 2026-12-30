// Sanitize before the intermediate SVG is parsed, including HTML-backed text.
export function svgName(raw: unknown) {
  return typeof raw === 'string' ? raw.replace(/[\u0000-\u001f\ud800-\udfff\ufffe\uffff]/gu, ' ').trim() : ''
}

export function labelSvgObject(target: Element, name: string) {
  target.setAttributeNS('http://www.inkscape.org/namespaces/inkscape', 'inkscape:label', name)
}
