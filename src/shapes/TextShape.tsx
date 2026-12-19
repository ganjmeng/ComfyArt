import { useLayoutEffect, useRef } from 'react'
import {
  BaseBoxShapeUtil,
  createShapeId,
  createShapePropsMigrationIds,
  createShapePropsMigrationSequence,
  HTMLContainer,
  resizeBox,
  StateNode,
  T,
  useEditor,
  useValue,
  type Editor,
  type JsonObject,
  type RecordProps,
  type TLResizeInfo,
  type TLShape,
} from 'tldraw'
import { cssFamily } from '../fontName'
import { docFromText, hasMarks, plainOf, RichInput, RichView } from '../richText'
import { t } from '../i18n'

export const TEXT = 'ca-text'

declare module 'tldraw' {
  export interface TLGlobalShapePropsMap {
    [TEXT]: {
      w: number
      h: number
      text: string
      font: string
      weight: number
      size: number
      color: string
      stroke: string
      align: string
      letter: number
      line: number
      autoSize: boolean
      decoration: string
      transform: string
      rich: JsonObject | null
    }
  }
}

export type TextShape = TLShape<typeof TEXT>

const versions = createShapePropsMigrationIds(TEXT, { AddDecoration: 1, AddRich: 2 })

export function textStyle(p: TextShape['props']): React.CSSProperties {
  return {
    fontFamily: cssFamily(p.font),
    fontWeight: p.weight,
    fontSize: p.size,
    color: readableTextColor(p.color),
    textAlign: p.align as React.CSSProperties['textAlign'],
    letterSpacing: `${p.letter}px`,
    lineHeight: p.line,
    textDecoration: p.decoration === 'none' ? undefined : p.decoration,
    textTransform: p.transform as React.CSSProperties['textTransform'],
    WebkitTextStroke: p.stroke ? `${Math.max(1, p.size / 24)}px ${p.stroke}` : undefined,
    paintOrder: 'stroke fill',
  }
}

function textBoxStyle(p: TextShape['props']): React.CSSProperties {
  return {
    ...textStyle(p),
    fontSize: `${p.size}px`,
    width: p.autoSize ? 'max-content' : `${p.w}px`,
    whiteSpace: p.autoSize ? 'pre' : 'pre-wrap',
    wordBreak: 'break-word',
  }
}

function displayText(text: string) {
  return text.endsWith('\n') || !text ? `${text}\u200b` : text
}

// Approximate glyph edges, not the advance width. Use the same face and tracking
// as the hidden layout box. Tabs and display transformations need DOM layout.
function canMeasureInk(p: TextShape['props']) {
  return !p.stroke && p.transform === 'none' && p.text.trim().length > 0 && !/[\t\n\r]/.test(p.text)
}

// The 16px line-count strut doesn't have the label's real leading. A zero-height
// inline block sits on the alphabetic baseline of the actual font and line height.
function baselineMarker(host: HTMLElement, box: HTMLElement, p: TextShape['props']) {
  const probe = box.cloneNode(true) as HTMLDivElement
  Object.assign(probe.style, { width: 'max-content', whiteSpace: 'pre', lineHeight: String(p.line) })
  const marker = document.createElement('span')
  marker.style.cssText = 'display:inline-block;width:0;height:0;vertical-align:baseline'
  probe.prepend(marker)
  host.appendChild(probe)
  return marker
}

function inkBounds(ctx: CanvasRenderingContext2D, p: TextShape['props'], marker?: HTMLElement) {
  if (!canMeasureInk(p) || (p.letter && !('letterSpacing' in ctx))) return
  ctx.font = `${p.weight} ${p.size}px ${cssFamily(p.font)}`
  ctx.letterSpacing = `${p.letter}px`
  ctx.direction = 'ltr'
  ctx.textAlign = 'left'
  ctx.textBaseline = 'alphabetic'
  const m = ctx.measureText(p.text)
  const slack = p.autoSize ? 0 : p.w - m.width
  const x = p.align === 'right' ? slack : p.align === 'center' ? slack / 2 : 0
  const left = Math.round(x - m.actualBoundingBoxLeft)
  const right = Math.round(x + m.actualBoundingBoxRight)
  if (!(left < right)) return
  const ink_x = [left, right]
  if (!marker) return { ink_x }
  const baseline = marker.offsetTop
  const top = Math.round(baseline - m.actualBoundingBoxAscent)
  const bottom = Math.round(baseline + m.actualBoundingBoxDescent)
  if (!Number.isFinite(top) || !Number.isFinite(bottom) || top >= bottom) return { ink_x }
  return { ink_x, ink_y: [top, bottom] }
}

let graphemes: Intl.Segmenter | undefined

// Only check a soft break before the final visible grapheme.
function singleOnLastLine(box: HTMLElement, intrinsic: HTMLElement, text: string, lines: number) {
  if (typeof Intl.Segmenter !== 'function') return false
  graphemes ??= new Intl.Segmenter(undefined, { granularity: 'grapheme' })
  const start = Math.max(text.lastIndexOf('\n'), text.lastIndexOf('\r')) + 1
  const tail = text.slice(start).trimEnd()
  if (!tail) return false
  const parts = graphemes.segment(tail)
  const last = parts.containing(tail.length - 1)
  if (!last || !/[\p{L}\p{N}\p{S}\p{P}]/u.test(last.segment)) return false
  const prev = parts.containing(tail.slice(0, last.index).trimEnd().length - 1)
  if (!prev) return false

  return wrapsBetween(box, intrinsic, lines, start + prev.index, start + last.index)
}

// Compare against the same glyphs with only hard breaks to cancel font fallback offsets.
function wrapsBetween(box: HTMLElement, intrinsic: HTMLElement, lines: number, before: number, after: number) {
  const range = document.createRange()
  function top(el: HTMLElement, offset: number) {
    const node = el.firstChild!
    range.setStart(node, offset)
    range.setEnd(node, offset + 1)
    return range.getBoundingClientRect().top
  }
  const step = box.getBoundingClientRect().height / lines
  const delta = top(box, after) - top(box, before) - (top(intrinsic, after) - top(intrinsic, before))
  return step > 0 && delta > step / 2
}

// A title can be split across layers, explicit lines or browser wraps. Do not
// treat a standalone mark or a leading list bullet as a trailing separator.
function hasTrailingSeparator(box: HTMLElement, intrinsic: HTMLElement | undefined, text: string, lines: number) {
  const wrapped = intrinsic && box.offsetHeight > intrinsic.offsetHeight
  let checks = 0
  for (const match of text.matchAll(/[^\s·•・][^\S\r\n]*([·•・])[^\S\r\n]*/gu)) {
    const next = match.index + match[0].length
    if (next === text.length || /[\r\n]/.test(text[next])) return true
    // Bound extra DOM reads on long documents.
    if (wrapped && checks++ < 16 && wrapsBetween(box, intrinsic, lines, match.index + match[0].indexOf(match[1]), next)) return true
  }
  return false
}

// Targeted reads and edited labels only. Culled layers have no DOM box, and page bounds may be
// rotated or still awaiting layout. Measure the same plain text in one batch.
export function measureTextLayout(editor: Editor, shapes: TLShape[], { ink = true } = {}) {
  const host = document.createElement('div')
  host.style.cssText = 'position:absolute;visibility:hidden;pointer-events:none;contain:strict'
  const boxes = new Map<TextShape['id'], {
    box: HTMLDivElement
    intrinsic?: HTMLDivElement
    marker?: HTMLElement
    props: TextShape['props']
  }>()
  for (const shape of shapes) {
    if (shape.type !== TEXT || shape.props.rich) continue
    const box = document.createElement('div')
    // A fixed strut keeps the count independent of fractional leading and ink overflow.
    Object.assign(box.style, textBoxStyle(shape.props), { position: 'absolute', lineHeight: '16px' })
    box.textContent = displayText(shape.props.text)
    host.appendChild(box)
    // A second box uses the same hard breaks and font, without the width
    // constraint. Batch both before any layout reads, even for offscreen text.
    let intrinsic: HTMLDivElement | undefined
    if (!shape.props.autoSize) {
      intrinsic = box.cloneNode(true) as HTMLDivElement
      intrinsic.style.width = 'max-content'
      intrinsic.style.whiteSpace = 'pre'
      host.appendChild(intrinsic)
    }
    const marker = ink && canMeasureInk(shape.props) && shape.props.decoration === 'none'
      ? baselineMarker(host, box, shape.props) : undefined
    boxes.set(shape.id, { box, intrinsic, marker, props: shape.props })
  }
  const layout = new Map<TextShape['id'], {
    line_count: number
    ink_x?: number[]
    ink_y?: number[]
    unwrapped_width?: number
    last_line_single?: boolean
    line_end_separator?: boolean
  }>()
  if (boxes.size) {
    editor.getContainer().appendChild(host)
    try {
      const ctx = ink && document.createElement('canvas').getContext('2d')
      for (const [id, { box, intrinsic, marker, props }] of boxes) {
        const lines = box.offsetHeight / 16
        if (lines > 0 && Number.isInteger(lines)) {
          const row = {
            line_count: lines,
            ...(lines === 1 && ctx ? inkBounds(ctx, props, marker) : undefined),
            ...(hasTrailingSeparator(box, intrinsic, props.text, lines) && { line_end_separator: true }),
          }
          if (intrinsic && box.offsetHeight > intrinsic.offsetHeight) {
            // Computed width is independent of zoom and retains fractional pixels.
            const width = Math.ceil(parseFloat(getComputedStyle(intrinsic).width))
            if (width > props.w) {
              const single = props.transform === 'none' && singleOnLastLine(box, intrinsic, props.text, lines)
              layout.set(id, { ...row, unwrapped_width: width, ...(single && { last_line_single: true }) })
              continue
            }
          }
          layout.set(id, row)
        }
      }
    } finally {
      host.remove()
    }
  }
  return layout
}

function Text({ shape }: { shape: TextShape }) {
  const editor = useEditor()
  const editing = useValue('editing', () => editor.getEditingShapeId() === shape.id, [editor, shape.id])
  const culled = useValue('culled', () => editor.getCulledShapes().has(shape.id), [editor, shape.id])
  const box = useRef<HTMLDivElement>(null)
  const p = shape.props

  useLayoutEffect(() => {
    const el = box.current
    if (!el || culled) return
    const w = p.autoSize ? Math.ceil(el.scrollWidth) : p.w
    const h = Math.ceil(el.scrollHeight)
    if (Math.abs(w - p.w) > 0.5 || Math.abs(h - p.h) > 0.5) {
      editor.run(() => editor.updateShape<TextShape>({ id: shape.id, type: TEXT, props: { w, h } }), { history: 'ignore' })
    }
  })

  const style = textBoxStyle(p)

  return (
    <HTMLContainer className="ca-text" style={{ overflow: 'visible', pointerEvents: editing ? 'all' : undefined }}>
      <div ref={box} className="ca-text__box" style={{ ...style, visibility: editing ? 'hidden' : undefined }}>
        {p.rich ? <RichView doc={p.rich} /> : displayText(p.text)}
      </div>
      {editing && (
        <RichInput
          doc={p.rich ?? docFromText(p.text)}
          style={style}
          onChange={(doc) => editor.updateShape<TextShape>({ id: shape.id, type: TEXT, props: { text: plainOf(doc), rich: hasMarks(doc) ? doc as JsonObject : null } })}
          onExit={() => editor.setEditingShape(null)}
        />
      )}
    </HTMLContainer>
  )
}

/** #307: theme-aware readable default — never bake near-black onto a dark canvas. */
export function defaultTextColor(): string {
  if (typeof document === 'undefined') return '#f2f2f2'
  const theme = document.documentElement.dataset.theme
  if (theme === 'light') return '#000000'
  if (theme === 'dark') return '#f2f2f2'
  // theme unset: prefer computed --ca-text, else app default (dark)
  const css = getComputedStyle(document.documentElement).getPropertyValue('--ca-text').trim()
  return css || '#f2f2f2'
}

function isNearBlack(color: string): boolean {
  const c = color.trim().toLowerCase()
  if (!c || c === 'black' || c === '#000' || c === '#000000') return true
  const m = c.match(/^rgba?\((\d+)\s*,\s*(\d+)\s*,\s*(\d+)/)
  if (m) return +m[1] + +m[2] + +m[3] < 40
  return false
}

/** Display/edit color: lift near-black defaults when the app theme is dark. */
export function readableTextColor(color: string): string {
  const theme = typeof document !== 'undefined' ? document.documentElement.dataset.theme : 'dark'
  if (theme === 'light') return color || '#000000'
  if (!color || isNearBlack(color)) return '#f2f2f2'
  return color
}

export class TextShapeUtil extends BaseBoxShapeUtil<TextShape> {
  static override type = TEXT
  static override props: RecordProps<TextShape> = {
    w: T.number,
    h: T.number,
    text: T.string,
    font: T.string,
    weight: T.number,
    size: T.number,
    color: T.string,
    stroke: T.string,
    align: T.string,
    letter: T.number,
    line: T.number,
    autoSize: T.boolean,
    decoration: T.string,
    transform: T.string,
    rich: T.jsonValue.nullable() as T.Validator<JsonObject | null>,
  }

  static override migrations = createShapePropsMigrationSequence({
    sequence: [
      { id: versions.AddDecoration, up: (props) => Object.assign(props, { decoration: 'none', transform: 'none' }) },
      { id: versions.AddRich, up: (props) => { props.rich = null } },
    ],
  })

  override getDefaultProps(): TextShape['props'] {
    return { w: 1, h: 1, text: '', font: 'Arial', weight: 400, size: 80, color: defaultTextColor(), stroke: '', align: 'left', letter: 0, line: 1.3, autoSize: true, decoration: 'none', transform: 'none', rich: null }
  }

  override canCull(shape: TextShape) {
    // Allow one layout pass for unmeasured text, even outside the viewport.
    return shape.props.h > 1
  }

  override canEdit() {
    return true
  }

  override onEditEnd(shape: TextShape) {
    if (!shape.props.text.trim()) this.editor.deleteShape(shape.id)
  }

  override onResize(shape: TextShape, info: TLResizeInfo<TextShape>) {
    const next = resizeBox(shape, info)
    return { ...next, props: { ...next.props, autoSize: false } }
  }

  override component(shape: TextShape) {
    return <Text shape={shape} />
  }

  override getIndicatorPath(shape: TextShape) {
    const path = new Path2D()
    path.rect(0, 0, shape.props.w, shape.props.h)
    return path
  }
}

export class TextTool extends StateNode {
  static override id = TEXT

  override onEnter() {
    this.editor.setCursor({ type: 'cross', rotation: 0 })
  }

  override onCancel() {
    this.editor.setCurrentTool('select')
  }

  override onPointerDown() {
    const editor = this.editor
    const p = editor.inputs.getCurrentPagePoint()
    const id = createShapeId()
    editor.createShape<TextShape>({ id, type: TEXT, x: p.x, y: p.y, props: { text: t('common.text'), color: defaultTextColor() } })
    editor.setCurrentTool('select')
    editor.select(id)
    editor.setEditingShape(id)
  }
}
