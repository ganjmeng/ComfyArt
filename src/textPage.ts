// The MCP result has a 4000-character cap. Keep room for the cached-read prefix.
const TEXT_WIRE_LIMIT = 3650
export function textPageFits(result: Record<string, unknown>) {
  // Indented JSON is a conservative bound on the MCP serializer's whitespace.
  return JSON.stringify(result, null, 1).length <= TEXT_WIRE_LIMIT
}

export function textBoundary(text: string, offset: number) {
  const here = text.charCodeAt(offset)
  const previous = text.charCodeAt(offset - 1)
  return here >= 0xdc00 && here <= 0xdfff && previous >= 0xd800 && previous <= 0xdbff ? offset - 1 : offset
}

// The envelope and escaped text both count toward the tool result budget.
// Offsets use UTF-16 units. Callers supply a start on a code point boundary.
export function fitTextPage<T extends Record<string, unknown>>(
  text: string, offset: number, limit: number, at: (end: number) => T, metadataError: string,
): T {
  const total = text.length
  const smallestEnd = Math.min(total, offset + ((text.codePointAt(offset) ?? 0) > 0xffff ? 2 : 1))
  const largestEnd = Math.max(smallestEnd, textBoundary(text, Math.min(total, offset + limit)))
  const fullPage = at(largestEnd)
  if (textPageFits(fullPage)) return fullPage
  if (!textPageFits(at(smallestEnd))) {
    throw new Error(metadataError)
  }
  let low = smallestEnd
  let high = largestEnd - 1
  while (low < high) {
    const mid = Math.ceil((low + high) / 2)
    if (textPageFits(at(textBoundary(text, mid)))) low = mid
    else high = mid - 1
  }
  return at(textBoundary(text, low))
}
