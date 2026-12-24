import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import { ErrorCodes, html, parse, type DefaultTreeAdapterTypes } from 'parse5'
import { useMemo } from 'react'

import { hexPaint, lowTextContrast } from '../textContrast'

// A saved Blob loses its MIME headers. Keep an early UTF-8 declaration
// byte-identical, otherwise mark the download only, never the canvas source.
export function htmlDownload(source: string) {
  const type = 'text/html;charset=utf-8'
  if (source.startsWith('\uFEFF') || !/[^\x00-\x7f]/.test(source)) return new Blob([source], { type })

  const prefix = new TextEncoder().encode(source.slice(0, 1024)).subarray(0, 1024)
  const root = parse(new TextDecoder().decode(prefix)).childNodes.find(node => node.nodeName === 'html')
  const head = root && 'childNodes' in root && root.childNodes.find(node => node.nodeName === 'head')
  if (head && 'childNodes' in head) {
    for (const node of head.childNodes) {
      if (!('tagName' in node) || node.tagName !== 'meta') continue
      const charset = node.attrs.find(attr => attr.name === 'charset')
      if (charset) {
        if (/^utf-?8$/i.test(charset.value.trim())) return new Blob([source], { type })
        break
      }
      if (node.attrs.some(attr => attr.name === 'http-equiv' && attr.value.toLowerCase() === 'content-type')) break
    }
  }
  return new Blob(['\uFEFF', source], { type })
}

function anchorLink(node: DefaultTreeAdapterTypes.Element) {
  if (node.attrs.some(({ name, value }) => name === 'download' || name === 'onclick'
    || (name === 'target' && value.toLowerCase() !== '_self'))) return
  // SVG 2 href wins over the legacy xlink:href regardless of attribute order.
  return node.attrs.find(attr => attr.name === 'href' && !attr.namespace)
    ?? (node.namespaceURI === html.NS.SVG
      ? node.attrs.find(attr => attr.name === 'href' && attr.namespace === html.NS.XLINK) : undefined)
}

// Strip only the leading HTML whitespace also handled by the preview.
// In particular a leading non-breaking space makes this a different URL.
function fragmentHref(value?: string) {
  return value?.replace(/^[ \t\r\n\f]+/, '')
}

type RequiredNavigation = { nav_ids: string[]; target_ids: string[]; link_ids?: string[][] }

function validIds(ids: unknown): ids is string[] {
  return Array.isArray(ids) && ids.length > 0 && ids.length <= 12 && new Set(ids).size === ids.length
    && ids.every(id => typeof id === 'string' && /^\S{1,128}$/u.test(id))
}

// Pasted HTML can still start with a UTF-8 byte order mark. The parser
// consumes a string, so it would treat the mark as body text before <head>.
// A space keeps image and link offsets aligned with the original source.
function parserInput(source: string) {
  return source.replace(/^\uFEFF/, ' ')
}

// HTML recovery can silently split translated copy or discard the second value.
// Limit diagnostics to checked placements. Opening a saved page stays permissive.
export function parseCheckedPage(source: string, sourceCodeLocationInfo = false) {
  return parse(parserInput(source), {
    sourceCodeLocationInfo,
    onParseError({ code, startLine, startCol, startOffset }) {
      const at = `${startLine}:${startCol}`
      if (code === ErrorCodes.duplicateAttribute) {
        throw new Error(`Duplicate HTML attribute at ${at}. Keep one value per attribute.`)
      }
      if (code === ErrorCodes.eofInTag || code === ErrorCodes.missingAttributeValue
        || code === ErrorCodes.unexpectedCharacterInAttributeName
        || (code === ErrorCodes.unexpectedCharacterInUnquotedAttributeValue && /["']/.test(source[startOffset]))) {
        throw new Error(`Check HTML attributes at ${at}. Close the tag and escape embedded quotes as &quot; or &#39;.`)
      }
    },
  })
}

// Only replace attributes on parsed HTML images. Text, templates and script
// strings that look like placeholders must never receive the package bytes.
export function pageImageSlots(source: string, count: number, elementIds?: (string | undefined)[]) {
  if (!Number.isInteger(count) || count < 1 || count > 12) throw new Error('Use 1–12 skill_images')
  if (elementIds !== undefined && (!validIds(elementIds) || elementIds.length !== count)) {
    throw new Error('Use a distinct element_id for every skill image or omit all of them')
  }
  const seen = new Set<string>()
  const doc = parseCheckedPage(source, true)
  const pending: DefaultTreeAdapterTypes.Node[] = [doc]
  const slots: { start: number; end: number }[] = []
  let head: number | undefined
  while (pending.length) {
    const node = pending.pop()!
    if ('childNodes' in node) for (const child of node.childNodes) pending.push(child)
    if (!('tagName' in node)) continue
    if (node.tagName === 'head' && node.parentNode?.nodeName === 'html') {
      head = node.sourceCodeLocation?.startTag?.endOffset
    }
    const id = elementIds && node.attrs.find(a => !a.namespace && a.name === 'id')?.value
    if (id && elementIds?.includes(id)) {
      if (seen.has(id)) throw new Error('Duplicate element_id for a skill image')
      seen.add(id)
    }
    const key = 'data-skill-image'
    const marker = node.attrs.find(a => !a.namespace && a.name === key)
    if (!marker) continue
    const location = node.sourceCodeLocation?.attrs?.[key]
    const index = Number(marker.value) - 1
    if (node.namespaceURI !== html.NS.HTML || node.tagName !== 'img' || !location
        || node.parentNode?.nodeName === 'picture' || node.attrs.some(a => a.name === 'src' || a.name === 'srcset')) {
      throw new Error('Use data-skill-image on a standalone img without src or srcset')
    }
    if (!node.attrs.some(a => a.name === 'alt' && !a.namespace)) {
      throw new Error('Give each skill image alt text or alt="" for decoration')
    }
    if (!/^[1-9]\d*$/.test(marker.value) || index >= count || slots[index]) {
      throw new Error('Match each skill_images entry to one unique data-skill-image number starting at 1')
    }
    if (elementIds && id !== elementIds[index]) {
      throw new Error(`Image ${index + 1} does not match its element_id. Check the chosen reference and img id.`)
    }
    slots[index] = { start: location.startOffset, end: location.endOffset }
  }
  if (head === undefined) throw new Error('Include an explicit head for a static page with skill_images')
  for (let i = 0; i < count; i++) {
    if (!slots[i]) throw new Error(`Missing img with data-skill-image="${i + 1}"`)
  }
  return { head, slots }
}

type PageSource = string | DefaultTreeAdapterTypes.Document

// A fragment can reveal folded details, but cannot open these overlays.
function closedOverlay(node: PageElement) {
  return node.namespaceURI === html.NS.HTML && (
    node.attrs.some(a => !a.namespace && a.name === 'popover')
    || (node.tagName === 'dialog' && !node.attrs.some(a => !a.namespace && a.name === 'open')))
}

// Source state only. A matching label can require an extra interaction.
// In a closed details only the first direct HTML summary stays exposed.
function behindDisclosure(element: PageElement) {
  let branch: PageElement | undefined
  let node: DefaultTreeAdapterTypes.ParentNode | null = element
  while (node && 'tagName' in node) {
    if (closedOverlay(node)) return true
    if (node.namespaceURI === html.NS.HTML && node.tagName === 'details'
      && !node.attrs.some(a => !a.namespace && a.name === 'open')) {
      const first = node.childNodes.find(child => 'tagName' in child
        && child.namespaceURI === html.NS.HTML && child.tagName === 'summary')
      if (!branch || first !== branch) return true
    }
    branch = node
    node = node.parentNode
  }
  return false
}

// Bind each translation to its element, independent of layout order. A match in
// script source, a template or another label cannot stand in for the fallback.
export function checkPageCopy(source: PageSource, languages: string[], rows: [string, string][]) {
  if (!validIds(languages) || !Array.isArray(rows) || !rows.length || rows.length > 128) {
    throw new Error('Use copy_languages with expected_csv')
  }
  const expected = new Map(rows.map(([id, digest], i) => [id, { digest, row: i + 1 }] as const))
  const found = new Set<string>()
  const folded: number[] = []
  const unpainted: number[] = []
  const styles = new Map<string, ReturnType<typeof inlineStyles>>()
  const pending: DefaultTreeAdapterTypes.Node[] = [typeof source === 'string' ? parseCheckedPage(source) : source]
  const encoder = new TextEncoder()
  while (pending.length) {
    const node = pending.pop()!
    if ('childNodes' in node) for (const child of node.childNodes) pending.push(child)
    if (!('tagName' in node)) continue
    const attr = (key: string) => node.attrs.find(a => !a.namespace && a.name === key)?.value
    const id = attr('id')
    if (!id) continue
    const entry = expected.get(id)
    if (!entry) continue
    const label = `Copy row ${entry.row}`
    if (found.has(id)) throw new Error(`${label} has a duplicate id`)
    found.add(id)
    const hidden = hidingAttribute(node)
    if (hidden) throw new Error(`${label} needs exposed copy. Check ${hidden} on the element and its ancestors.`)
    if (behindDisclosure(node)) folded.push(entry.row)
    // A translation can match exactly while a transition or layout hides it.
    if (inlineBarrier(node, false, { styles })) unpainted.push(entry.row)
    const values = languages.map(lang => attr(`data-${lang}`))
    if (node.namespaceURI === html.NS.HTML && node.tagName === 'img') {
      // A localized caption elsewhere cannot stand in for this image's own fallback.
      const alt = attr('alt')
      if (!alt?.trim() || alt !== values[0]) throw new Error(`${label} needs alt in the first language`)
      const role = attr('role')?.trim().toLowerCase()
      const name = attr('aria-label')
      if ((role && role !== 'img') || attr('aria-labelledby')?.trim()
          || (name?.trim() && name !== alt)) {
        throw new Error(`${label} needs an exposed image without a conflicting accessible name`)
      }
    } else {
      if (node.namespaceURI !== html.NS.HTML || ['script', 'style', 'noscript', 'title', 'template'].includes(node.tagName)
          || node.childNodes.length !== 1 || !('value' in node.childNodes[0])) {
        throw new Error(`${label} needs one plain text element or an image with alt`)
      }
      if (node.childNodes[0].value !== values[0]) throw new Error(`${label} must display the first language by default`)
    }
    if (bytesToHex(sha256(encoder.encode(JSON.stringify([id, ...values])))) !== entry.digest) {
      throw new Error(`${label} differs from the CSV. Check each data attribute against its language column.`)
    }
  }
  for (const [id, entry] of expected) {
    if (!found.has(id)) throw new Error(`Missing element for copy row ${entry.row}`)
  }
  folded.sort((a, b) => a - b)
  unpainted.sort((a, b) => a - b)
  return {
    checked_languages: languages, checked_copy_rows: found.size,
    ...(unpainted.length > 0 && { copy_style_review: { row_count: unpainted.length, rows: unpainted.slice(0, 8) } }),
    ...(folded.length > 0 && { disclosure_review: { row_count: folded.length, rows: folded.slice(0, 8) } }),
  }
}

// Table checks stop at the table because responsive layouts can switch containers.
// A matching translation is insufficient if its subtree excludes it from readers.
function hidingAttribute(element: PageElement, boundary?: PageElement, fragment = false) {
  let node: DefaultTreeAdapterTypes.ParentNode | null = element
  while (node && 'tagName' in node) {
    if (node.namespaceURI === html.NS.HTML && node.tagName === 'datalist') return 'datalist'
    if (node.attrs.some(a => a.name === 'inert' && !a.namespace)) return 'inert'
    if (node.attrs.some(a => a.name === 'hidden' && !a.namespace
      && !(fragment && a.value.toLowerCase() === 'until-found'))) return 'hidden'
    if (node.attrs.some(a => a.name === 'aria-hidden' && !a.namespace && a.value.trim().toLowerCase() === 'true')) {
      return 'aria-hidden'
    }
    if (node === boundary) break
    node = node.parentNode
  }
}

// Compare the parsed fallback, not markup found in scripts or template content.
export function checkPageTables(source: PageSource, ids: string[], rows: string[], header?: string) {
  if (!validIds(ids) || !Array.isArray(rows) || !rows.length || rows.length > 128) {
    throw new Error('Use table_ids with expected_csv')
  }
  type Element = DefaultTreeAdapterTypes.Element
  const tables = new Map<string, Element>()
  const pending: DefaultTreeAdapterTypes.Node[] = [typeof source === 'string' ? parseCheckedPage(source) : source]
  while (pending.length) {
    const node = pending.pop()!
    if ('childNodes' in node) for (const child of node.childNodes) pending.push(child)
    if (!('tagName' in node)) continue
    const id = node.attrs.find(a => !a.namespace && a.name === 'id')?.value
    if (!id || !ids.includes(id)) continue
    if (node.namespaceURI !== html.NS.HTML || node.tagName !== 'table' || tables.has(id)) {
      throw new Error(`Expected exactly one table with id "${id}"`)
    }
    tables.set(id, node)
  }
  const children = (node: Element) => node.childNodes.filter((child): child is Element => 'tagName' in child)
  const encode = new TextEncoder()
  let hiddenCount = 0
  const hidden: { table_id: string; row: 'header' | number; column: number; attribute: string }[] = []
  for (const id of ids) {
    const table = tables.get(id)
    if (!table) throw new Error(`Missing table "${id}"`)
    // A table or row can supply the same inline style to many cells.
    // A transparent table may sit on an explicitly colored content block.
    // Resolve that backdrop once, not once per cell.
    const outer: TextPaint = {}
    let parent = table.parentNode
    while (parent && 'tagName' in parent && !(outer.color && outer.background)) {
      const style = parent.attrs.find(a => a.name === 'style' && !a.namespace)?.value
      if (style) collectPaint(outer, inlineStyles(style))
      parent = parent.parentNode
    }
    const scope = { table, outer, styles: new Map<string, ReturnType<typeof inlineStyles>>() }
    const checkRow = (row: Element, digest: string, position: 'header' | number) => {
      const heading = position === 'header'
      const label = heading ? 'header' : `row ${position}`
      const cells = children(row).map((cell, index) => {
        if (!(heading ? cell.tagName === 'th' : ['th', 'td'].includes(cell.tagName))
            || cell.attrs.some(a => ['rowspan', 'colspan'].includes(a.name))
            || cell.childNodes.some(n => !('value' in n))) {
          throw new Error(`Use plain text cells without spans in table "${id}" ${label}`)
        }
        const attribute = hidingAttribute(cell, table) ?? (inlineBarrier(cell, false, scope) ? 'style' : undefined)
        if (attribute) {
          hiddenCount++
          if (hidden.length < 8) hidden.push({ table_id: id, row: position, column: index + 1, attribute })
        }
        return cell.childNodes.map(n => 'value' in n ? n.value : '').join('')
      })
      if (row.tagName !== 'tr' || bytesToHex(sha256(encode.encode(JSON.stringify(cells)))) !== digest) {
        throw new Error(`Table "${id}" ${label} differs from the CSV. Check cell text and order.`)
      }
    }
    if (header !== undefined) {
      const heads = children(table).filter(el => el.tagName === 'thead')
      if (heads.length !== 1 || children(heads[0]).length !== 1) {
        throw new Error(`Table "${id}" needs one thead with one header row of th cells`)
      }
      checkRow(children(heads[0])[0], header, 'header')
    }
    const body = children(table).filter(el => el.tagName === 'tbody').flatMap(children)
    if (body.length !== rows.length) throw new Error(`Table "${id}" needs ${rows.length} body rows`)
    body.forEach((row, i) => checkRow(row, rows[i], i + 1))
  }
  return {
    checked_tables: ids, rows_per_table: rows.length,
    ...(header !== undefined && { table_header_checked: true }),
    ...(hiddenCount > 0 && { table_hidden_cell_count: hiddenCount, table_hidden_cells: hidden }),
  }
}

type PageElement = DefaultTreeAdapterTypes.Element

// Look for an authored name, not a computed accessibility tree. In particular,
// an SVG path or a decorative glyph hidden from readers isn't a text label.
const named = (text?: string) => !!text && /[^\s\u200b-\u200f\u2060]/u.test(text)

function hasLinkName(link: PageElement, byId: Map<string, PageElement | null>) {
  const attr = (el: PageElement, key: string) => el.attrs.find(a => !a.namespace && a.name === key)?.value

  if (hidingAttribute(link)) return false

  const hasContent = (root: PageElement) => {
    const todo: DefaultTreeAdapterTypes.Node[] = [root]
    while (todo.length) {
      const node = todo.pop()!
      if ('value' in node && named(node.value)) return true
      if (!('tagName' in node) || (node !== root && hidingAttribute(node, node))
        || ['script', 'style', 'template', 'noscript', 'desc', 'metadata'].includes(node.tagName)) continue
      if (named(attr(node, 'aria-label')) || (node.tagName === 'img' && named(attr(node, 'alt')))) return true
      for (const child of node.childNodes) todo.push(child)
    }
    return named(attr(root, 'title'))
  }

  // A directly referenced label may itself be hidden. Resolve after traversal
  // so forward references work and duplicate IDs don't pick a random element.
  for (const id of attr(link, 'aria-labelledby')?.split(/\s+/) ?? []) {
    const label = byId.get(id)
    if (label && hasContent(label)) return true
  }
  return hasContent(link)
}

// Validate the brief's destinations without visiting a URL or launching a handler.
function publicDestination(value: unknown) {
  if (typeof value !== 'string' || value.length > 2048 || /[\s\\\x00-\x1f\x7f]/u.test(value)) return false
  if (/^mailto:[^@?#]+@[^@?#]+(?:\?[^#]*)?$/i.test(value)) return !/%0[ad]/i.test(value)
  if (/^tel:\+?[0-9][0-9().-]*$/i.test(value)) return true
  if (!/^https:\/\/[^/?#]/i.test(value)) return false
  try {
    const url = new URL(value)
    return !!url.hostname && !url.username && !url.password
  } catch {
    return false
  }
}

const alphaValue = /^[+-]?(?:\d*\.)?\d+(?:e[+-]?\d+)?%?$/i
const cssWide = /^(?:initial|inherit|unset|revert|revert-layer)$/

// Track only literal inline sizes. A percentage or em on a zero-size
// parent still resolves to zero. Do not treat invalid declarations as resets.
function fontSizeEffect(value: string) {
  if (/^(?:inherit|unset|larger|smaller)$/.test(value)) return 'relative'
  if (/^(?:initial|xx?-small|small|medium|large|x{1,3}-large)$/.test(value)) return 'reset'
  const size = /^([+-]?(?:\d*\.)?\d+(?:e[+-]?\d+)?)(px|pt|pc|in|cm|mm|q|em|rem|%|vw|vh|vmin|vmax)?$/.exec(value)
  if (!size) return
  const n = Number(size[1])
  if (n === 0) return 'zero'
  if (n > 0 && size[2]) return size[2] === 'em' || size[2] === '%' ? 'relative' : 'reset'
}

// Source evidence only. A media query or a scripted menu can change the
// computed style. Withhold confirmation on a suspect route, keeping the page.
function inlineStyles(style: string) {
  const values = new Map<string, string>()
  const important = new Set<string>()
  const set = (key: string, value: string, priority?: string) => {
    if (priority) important.add(key)
    else if (important.has(key)) return
    values.set(key, value)
  }
  // A CSS comment can separate tokens. Semicolons inside quoted text
  // must not introduce declarations such as opacity:0.
  const declarations = style.toLowerCase().replace(
    /"(?:[^"\\]|\\[\s\S])*"|'(?:[^'\\]|\\[\s\S])*'|\/\*[\s\S]*?(?:\*\/|$)/g,
    token => token.startsWith('/') ? ' ' : '?',
  )
  for (const part of declarations.split(';')) {
    // Unknown paints must stop the lookup, not reveal a superseded flat color.
    const paint = /^\s*(color|background(?:-color|-image)?)\s*:([^!]+)(!\s*important\s*)?$/.exec(part)
    if (paint) {
      const [, key, raw, priority] = paint
      const value = raw.trim()
      if (key === 'background') {
        set('background-color', value, priority)
        const flat = hexPaint(value) || ['none', 'transparent', 'initial', 'unset'].includes(value)
        set('background-image', flat ? 'none' : 'unknown', priority)
      } else set(key, value, priority)
      continue
    }
    const match = /^\s*(display|visibility|pointer-events|opacity|content-visibility|font-size)\s*:\s*([+\w.%-]+)\s*(!\s*important)?\s*$/.exec(part)
    if (!match) continue
    const [, key, value, priority] = match
    if (key === 'opacity' && !alphaValue.test(value) && !cssWide.test(value)) continue
    if (key === 'visibility' && !/^(?:visible|hidden|collapse)$/.test(value) && !cssWide.test(value)) continue
    if (key === 'content-visibility' && !/^(?:visible|hidden|auto)$/.test(value) && !cssWide.test(value)) continue
    const effect = key === 'font-size' ? fontSizeEffect(value) : value
    if (!effect) continue
    set(key, effect, priority)
  }
  return values
}

function unpaintedContent(node: PageElement, values?: Map<string, string>) {
  if (values?.get('content-visibility') === 'hidden') return true
  // On SVG artwork opacity can be a presentation attribute as well.
  const opacity = values?.get('opacity') ?? (node.namespaceURI === html.NS.SVG
    ? node.attrs.find(a => !a.namespace && a.name === 'opacity')?.value.trim() : undefined)
  return !!opacity && alphaValue.test(opacity) && Number.parseFloat(opacity) <= 0
}

type TextPaint = { color?: string; background?: string }

// Work outwards from the label. A transparent layer shows its parent.
// Gradients, variables and translucent backgrounds need a visual check.
function collectPaint(paint: TextPaint, values: Map<string, string>) {
  const ink = values.get('color')
  if (ink && !['inherit', 'unset', 'currentcolor'].includes(ink)) paint.color ??= ink
  const image = values.get('background-image')
  if (image && image !== 'none') paint.background ??= 'unknown'
  const paper = values.get('background-color')
  if (!paint.background && paper && !['transparent', 'unset', 'initial', 'none'].includes(paper)
    && hexPaint(paper)?.a !== 0) paint.background = paper
}

function inlineBarrier(element: PageElement, link = true,
  scope?: { table?: PageElement; outer?: TextPaint; styles: Map<string, ReturnType<typeof inlineStyles>> }) {
  let visibility: string | undefined
  let pointer: string | undefined
  let zeroSize: boolean | undefined
  const paint: TextPaint = {}
  let unpainted = false
  let node: DefaultTreeAdapterTypes.ParentNode | null = element
  while (node && 'tagName' in node) {
    if (link && node.attrs.some(a => a.name === 'aria-disabled' && a.value.trim().toLowerCase() === 'true')) {
      return 'disabled'
    }
    const style = node.attrs.find(a => a.name === 'style' && !a.namespace)?.value
    const values = style ? scope?.styles.get(style) ?? inlineStyles(style) : undefined
    if (unpaintedContent(node, values)) unpainted = true
    if (style && values) {
      scope?.styles.set(style, values)
      if (scope) collectPaint(paint, values)
      // A descendant can restore visibility or pointer events, but not display.
      if (values.get('display') === 'none') return 'hidden'
      const visible = values.get('visibility')
      // Collapsing a row removes its cells even when a cell requests visibility.
      if (scope && visible === 'collapse' && ['tr', 'thead', 'tbody', 'tfoot'].includes(node.tagName)) return 'hidden'
      if (visible === 'initial') visibility ??= 'visible'
      if (visible === 'visible' || visible === 'hidden' || visible === 'collapse') visibility ??= visible
      // For plain CSV copy the closest absolute size wins. Percentages and em
      // still inherit a zero size. Link labels have their own descendant walk.
      const size = values.get('font-size')
      if (size === 'zero' || size === 'reset') zeroSize ??= size === 'zero'
      const events = values.get('pointer-events')
      if (events === 'none' || events === 'auto') pointer ??= events
    }
    if (node === scope?.table) break
    node = node.parentNode
  }
  if (visibility === 'hidden' || visibility === 'collapse') return 'hidden'
  if (link && pointer === 'none') return 'pointer'
  if (scope && element.childNodes.some(child => 'value' in child && named(child.value))) {
    const color = paint.color ?? scope.outer?.color
    const background = paint.background ?? scope.outer?.background
    if (zeroSize || (color && background && lowTextContrast(hexPaint(color), hexPaint(background)))) return 'paint'
  }
  if (unpainted) return 'paint'
}

function inheritsZeroSize(link: PageElement) {
  let parent = link.parentNode
  while (parent && 'tagName' in parent) {
    const style = parent.attrs.find(a => !a.namespace && a.name === 'style')?.value
    if (style && /font-size/i.test(style)) {
      const size = inlineStyles(style).get('font-size')
      if (size === 'zero' || size === 'reset') return size === 'zero'
    }
    parent = parent.parentNode
  }
  return false
}

// A named anchor may still render as an empty button. Walk its labels once,
// separately from accessible-name resolution (which can use hidden references).
function linkBarrier(link: PageElement) {
  const barrier = inlineBarrier(link)
  if (barrier) return barrier
  const pending = [{ node: link, blocked: false, invisible: false, zeroSize: inheritsZeroSize(link) }]
  let obscured = false
  while (pending.length) {
    const { node, blocked, invisible, zeroSize } = pending.pop()!
    const style = node.attrs.find(a => !a.namespace && a.name === 'style')?.value
    const values = style ? inlineStyles(style) : undefined
    const suppressed = blocked || values?.get('display') === 'none' || unpaintedContent(node, values)
    const visibility = values?.get('visibility')
    const hidden = visibility === 'hidden' || visibility === 'collapse'
      || (invisible && visibility !== 'visible' && visibility !== 'initial')
    const size = values?.get('font-size')
    const zero = size === 'zero' || (zeroSize && size !== 'reset')
    const imageLabel = node.tagName === 'img' && node.attrs.some(a => a.name === 'alt' && named(a.value))
    if (imageLabel || node.childNodes.some(child => 'value' in child && named(child.value))) {
      if (!suppressed && !hidden && (imageLabel || !zero)) return
      obscured = true
    }
    for (const child of node.childNodes) {
      if (!('tagName' in child) || hidingAttribute(child, child)
        || ['script', 'style', 'template', 'noscript', 'title', 'desc', 'metadata'].includes(child.tagName)) continue
      pending.push({ node: child, blocked: suppressed, invisible: hidden, zeroSize: zero })
    }
  }
  if (obscured) return 'paint'
}

export function checkPageActions(source: PageSource, actions: { id: string; href: string }[]) {
  if (!Array.isArray(actions) || !validIds(actions.map(item => item?.id))
    || actions.some(item => !publicDestination(item.href))) {
    throw new Error('Use distinct link ids and confirmed HTTPS, mailto or tel destinations')
  }
  const ids = new Map<string, PageElement | null>()
  const pending: DefaultTreeAdapterTypes.Node[] = [typeof source === 'string' ? parseCheckedPage(source) : source]
  while (pending.length) {
    const node = pending.pop()!
    if ('childNodes' in node) for (const child of node.childNodes) pending.push(child)
    if (!('tagName' in node)) continue
    const id = node.attrs.find(a => a.name === 'id' && !a.namespace)?.value
    if (id) ids.set(id, ids.has(id) ? null : node)
  }
  let review = false
  for (const [index, { id, href }] of actions.entries()) {
    const link = ids.get(id)
    const barrier = link && linkBarrier(link)
    if (!link || link.namespaceURI !== html.NS.HTML || link.tagName !== 'a' || anchorLink(link)?.value !== href
      || !hasLinkName(link, ids) || behindDisclosure(link) || barrier === 'hidden' || barrier === 'disabled') {
      throw new Error('Required action ' + (index + 1) + ' needs one exposed, named link to the confirmed destination')
    }
    if (barrier === 'pointer' || barrier === 'paint') review = true
  }
  return review ? undefined : actions.length
}

// Check the authored fallback, without executing scripts or treating template contents as live.
export function checkPageNavigation(source: PageSource, required?: RequiredNavigation): number | undefined {
  if (required !== undefined && (!validIds(required?.nav_ids) || !validIds(required?.target_ids))) {
    throw new Error('Use distinct nav_ids and target_ids for required_navigation')
  }
  const bindings = required?.link_ids
  if (required && bindings !== undefined && (!Array.isArray(bindings)
    || bindings.length !== required.nav_ids.length
    || !bindings.every(row => validIds(row) && row.length === required.target_ids.length)
    || new Set(bindings.flat()).size !== bindings.length * required.target_ids.length)) {
    throw new Error('Use distinct link_ids with one row per nav in target_ids order')
  }
  type Menu = Map<string, PageElement[]>
  const menus = new Map<string, Menu>()
  const obscured = new Set<PageElement>()
  const pending: { node: DefaultTreeAdapterTypes.Node; menu?: Menu; overlay?: boolean }[] = [
    { node: typeof source === 'string' ? parseCheckedPage(source) : source },
  ]
  const ids = new Map<string, PageElement | null>()
  const targets: { raw: string; target: string }[] = []
  const namedAnchors = new Map<string, PageElement>()
  const viewports: string[] = []
  while (pending.length) {
    const entry = pending.pop()!
    const { node } = entry
    const overlay = entry.overlay || ('tagName' in node && closedOverlay(node))
    let menu = entry.menu
    if (required && 'tagName' in node && node.namespaceURI === html.NS.HTML && node.tagName === 'nav') {
      // A nested nav owns its links, even if it isn't one of the requested menus.
      const id = node.attrs.find(a => !a.namespace && a.name === 'id')?.value
      menu = undefined
      if (id && required.nav_ids.includes(id)) {
        menu = new Map()
        menus.set(id, menu)
      }
    }
    if ('childNodes' in node) {
      for (let i = node.childNodes.length - 1; i >= 0; i--) pending.push({ node: node.childNodes[i], menu, overlay })
    }
    if (!('tagName' in node)) continue
    const { attrs } = node
    const attr = (key: string) => attrs.find(a => !a.namespace && a.name === key)?.value
    const id = attr('id')
    if (overlay && (id || node.tagName === 'a')) obscured.add(node)
    if (id) ids.set(id, ids.has(id) ? null : node)
    if (node.namespaceURI === html.NS.HTML) {
      const name = node.tagName === 'a' && attr('name')
      if (name && !namedAnchors.has(name)) namedAnchors.set(name, node)
      if (node.tagName === 'base') throw new Error('Remove base for same-page preview navigation')
      if (node.tagName === 'meta' && node.parentNode?.nodeName === 'head' && attr('name')?.toLowerCase() === 'viewport') {
        viewports.push(attr('content') ?? '')
      }
    }
    if (node.tagName !== 'a' || attr('data-nav') === undefined
      || (node.namespaceURI !== html.NS.HTML && node.namespaceURI !== html.NS.SVG)) continue
    const href = fragmentHref(anchorLink(node)?.value)
    const index = targets.length + 1
    if (!href?.startsWith('#') || href.length === 1) {
      throw new Error(`Use a local href="#id" on a[data-nav] link ${index} without onclick, download or other targets`)
    }
    try {
      const raw = new URL(href, 'about:srcdoc').hash.slice(1)
      const target = decodeURIComponent(raw)
      targets.push({ raw, target })
      if (menu) {
        const links = menu.get(target) ?? []
        links.push(node)
        menu.set(target, links)
      }
    } catch {
      throw new Error(`Invalid fragment encoding on a[data-nav] link ${index}`)
    }
  }
  const widths = viewports[0]?.split(',').filter(field => /^\s*width\s*=/i.test(field))
  if (viewports.length !== 1 || widths?.length !== 1 || !/^\s*width\s*=\s*device-width\s*$/i.test(widths[0])) {
    throw new Error('Use one viewport meta in head with width=device-width')
  }
  if (!targets.length) throw new Error('Mark same-page links with a[data-nav] and href="#id"')
  let review = false
  for (const [i, { raw, target }] of targets.entries()) {
    // A literal percent-encoded id or legacy anchor can win before UTF-8 decoding.
    const anchor = namedAnchors.get(raw)
    if (raw !== target && (ids.has(raw) || (anchor && anchor !== ids.get(target)))) {
      throw new Error(`Ambiguous encoded destination for a[data-nav] link ${i + 1}`)
    }
    const destination = ids.get(target)
    if (!destination) throw new Error(`Expected exactly one target id for a[data-nav] link ${i + 1}`)
    if (obscured.has(destination)) review = true
  }
  if (required) {
    for (const [row, id] of required.nav_ids.entries()) {
      const links = menus.get(id)
      if (!links || !ids.get(id)) throw new Error(`Expected one nav with id "${id}"`)
      for (const [col, target] of required.target_ids.entries()) {
        const entries = links.get(target)
        if (!entries) throw new Error(`Missing a[data-nav] link to "#${target}" in nav "${id}"`)
        const destination = ids.get(target)
        if (destination && (['template', 'script', 'style'].includes(destination.tagName)
          || hidingAttribute(destination, undefined, true))) {
          throw new Error(`Expose the required destination "#${target}" in the static page`)
        }
        if (destination && inlineBarrier(destination, false)) review = true
        // Coverage alone cannot distinguish two labels whose destinations were swapped.
        const linkId = bindings?.[row][col]
        const candidates = entries.filter(link =>
          (linkId === undefined || ids.get(linkId) === link) && hasLinkName(link, ids))
        const barriers = candidates.map(linkBarrier)
        if (!barriers.some(reason => reason !== 'disabled')) {
          if (linkId !== undefined) {
            throw new Error('Expected a unique, enabled, named link "' + linkId + '" to "#' + target + '" in nav "' + id + '"')
          }
          throw new Error('Add a text label or aria-label to an enabled, exposed link to "#' + target + '" in nav "' + id + '"')
        }
        if (!barriers.some((reason, i) => !reason && !obscured.has(candidates[i]))) review = true
      }
    }
  }
  return review ? undefined : targets.length
}

function embeddedHtml(source: string) {
  source = parserInput(source)
  const pending: { node: DefaultTreeAdapterTypes.Node; inTemplate: boolean }[] = [
    { node: parse(source, { sourceCodeLocationInfo: true }), inTemplate: false },
  ]
  const replacements: { start: number; end: number; attribute: string }[] = []

  for (let item = pending.pop(); item; item = pending.pop()) {
    const { node, inTemplate } = item
    if ('childNodes' in node) for (const child of node.childNodes) pending.push({ node: child, inTemplate })
    // Template links become live when cloned into the page. The fragment is
    // separate from childNodes, and its inert <base> cannot set the page URL.
    if ('content' in node) pending.push({ node: node.content, inTemplate: true })
    if (!('tagName' in node)) continue
    const isHtml = node.namespaceURI === html.NS.HTML
    const isSvg = node.namespaceURI === html.NS.SVG
    if (!inTemplate && isHtml && node.tagName === 'base') return source
    const anchor = (isHtml || isSvg) && node.tagName === 'a'
    if (!anchor && !(isHtml && node.tagName === 'area')) continue
    const link = anchorLink(node)
    const key = link?.namespace === html.NS.XLINK ? 'xlink:href' : 'href'
    const href = fragmentHref(link?.value)
    const location = node.sourceCodeLocation?.attrs?.[key]
    if (!href?.startsWith('#') || !location) continue

    // A srcdoc frame resolves bare fragments against the embedding page. Keep the
    // iframe on its own document and preserve all other bytes of the authored HTML.
    const fragment = href.replaceAll('&', '&amp;').replaceAll('"', '&quot;')
    replacements.push({ start: location.startOffset, end: location.endOffset,
      attribute: `${key}="about:srcdoc${fragment}"` })
  }

  if (!replacements.length) return source
  const parts: string[] = []
  let offset = 0
  for (const { start, end, attribute } of replacements.sort((a, b) => a.start - b.start)) {
    if (start < offset) continue
    parts.push(source.slice(offset, start), attribute)
    offset = end
  }
  parts.push(source.slice(offset))
  return parts.join('')
}

export function HtmlEmbedFrame({ source, title, className }: { source: string; title: string; className?: string }) {
  const srcDoc = useMemo(() => embeddedHtml(source), [source])
  return <iframe className={className} title={title} sandbox="allow-scripts" srcDoc={srcDoc} />
}
