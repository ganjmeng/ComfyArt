import type { JSONContent } from '@tiptap/core'
import { Color, FontFamily, FontSize, TextStyle } from '@tiptap/extension-text-style'
import { EditorContent, useEditor, type Editor as RichEditor } from '@tiptap/react'
import StarterKit from '@tiptap/starter-kit'
import { useEffect, type CSSProperties } from 'react'
import { atom } from 'tldraw'

import { cssFamily, withFontFallback } from './fontName'

export type RichDoc = JSONContent

export const richEditorAtom = atom<RichEditor | null>('rich text editor', null)
export const richVersionAtom = atom('rich text version', 0)

// Only change the rendered style. A fallback must never become the user's
// stored font selection just because a different machine opened the file.
const DisplayFontFamily = FontFamily.extend({
  addGlobalAttributes() {
    const groups = this.parent?.() ?? []
    for (const { attributes } of groups) {
      const family = attributes.fontFamily
      const render = family?.renderHTML
      if (!family || !render) continue
      family.renderHTML = attrs => {
        const css = typeof attrs.fontFamily === 'string' ? cssFamily(attrs.fontFamily) : ''
        return render({ ...attrs, fontFamily: withFontFallback(css) })
      }
    }
    return groups
  },
})

const EXTENSIONS = [
  StarterKit.configure({ heading: false, blockquote: false, codeBlock: false, code: false, horizontalRule: false, bulletList: false, orderedList: false, listItem: false, listKeymap: false, link: false, trailingNode: false }),
  TextStyle,
  Color,
  DisplayFontFamily,
  FontSize,
]

export function docFromText(text: string): RichDoc {
  return { type: 'doc', content: text.split('\n').map((line) => ({ type: 'paragraph', ...(line ? { content: [{ type: 'text', text: line }] } : {}) })) }
}

export function plainOf(doc: RichDoc): string {
  return (doc.content ?? []).map((p) => (p.content ?? []).map((n) => (n.type === 'hardBreak' ? '\n' : n.text ?? '')).join('')).join('\n')
}

/** Agent updates send the entire plain string, even for a one-character edit.
 * Preserve the document for a resend or a correction within one styled run.
 * A rewrite spanning different runs or new lines has no reliable style mapping. */
export function reviseRichText(doc: RichDoc | null, text: string): RichDoc | null {
  if (!doc) return null
  const old = plainOf(doc)
  if (text === old) return doc

  let start = 0
  while (start < old.length && old[start] === text[start]) start++
  let end = old.length, nextEnd = text.length
  while (end > start && nextEnd > start && old[end - 1] === text[nextEnd - 1]) {
    end--
    nextEnd--
  }
  const replacement = text.slice(start, nextEnd)
  if (replacement.includes('\n')) return null

  let offset = 0
  for (const [i, paragraph] of (doc.content ?? []).entries()) {
    const content = paragraph.content ?? []
    for (const [j, run] of content.entries()) {
      if (run.type === 'hardBreak') {
        offset++
        continue
      }
      const value = run.text ?? ''
      if (value && start >= offset && end <= offset + value.length) {
        const updated = value.slice(0, start - offset) + replacement + value.slice(end - offset)
        const children = content.slice()
        children.splice(j, 1, ...(updated ? [{ ...run, text: updated }] : []))
        const paragraphs = doc.content!.slice()
        paragraphs[i] = { ...paragraph, content: children }
        return { ...doc, content: paragraphs }
      }
      offset += value.length
    }
    offset++ // Paragraph boundary, as in plainOf.
  }
  return null
}

/** A whole-layer style edit supersedes only the corresponding inline attributes.
 * Keep other marks so a size change preserves emphasis, accents and typefaces. */
export function inheritTextStyle(doc: RichDoc, patch: { size?: number; font?: string; color?: string; weight?: number }): RichDoc {
  if (patch.size == null && patch.font == null && patch.color == null && patch.weight == null) return doc

  function restyle(run: JSONContent): JSONContent {
    if (!run.marks?.length) return run
    const marks = run.marks.flatMap(mark => {
      if (mark.type === 'bold' && patch.weight != null) return []
      if (mark.type !== 'textStyle' || !mark.attrs) return [mark]
      const attrs = { ...mark.attrs }
      if (patch.size != null) delete attrs.fontSize
      if (patch.font != null) delete attrs.fontFamily
      if (patch.color != null) delete attrs.color
      return Object.values(attrs).some(value => value != null) ? [{ ...mark, attrs }] : []
    })
    return { ...run, marks }
  }

  return {
    ...doc,
    content: doc.content?.map(p => p.content ? { ...p, content: p.content.map(restyle) } : p),
  }
}

export const hasMarks = (doc: RichDoc) => (doc.content ?? []).some((p) => (p.content ?? []).some((n) => n.marks?.some((m) => m.type !== 'textStyle' || Object.values(m.attrs ?? {}).some((v) => v != null))))

function markStyle(marks: JSONContent['marks']): CSSProperties {
  const style: CSSProperties = {}
  for (const m of marks ?? []) {
    if (m.type === 'bold') style.fontWeight = 700
    if (m.type === 'italic') style.fontStyle = 'italic'
    if (m.type === 'underline') style.textDecoration = [style.textDecoration, 'underline'].filter(Boolean).join(' ')
    if (m.type === 'strike') style.textDecoration = [style.textDecoration, 'line-through'].filter(Boolean).join(' ')
    if (m.type === 'textStyle') {
      if (m.attrs?.color) style.color = m.attrs.color
      if (m.attrs?.fontFamily) style.fontFamily = withFontFallback(cssFamily(m.attrs.fontFamily))
      if (m.attrs?.fontSize) style.fontSize = m.attrs.fontSize
    }
  }
  return style
}

export function RichView({ doc }: { doc: RichDoc }) {
  return (
    <>
      {(doc.content ?? []).map((p, i) => (
        <div key={i}>
          {p.content?.length
            ? p.content.map((n, j) => (n.type === 'hardBreak' ? <br key={j} /> : <span key={j} style={markStyle(n.marks)}>{n.text}</span>))
            : '​'}
        </div>
      ))}
    </>
  )
}

export function RichInput({ doc, style, onChange, onExit }: { doc: RichDoc; style: CSSProperties; onChange: (doc: RichDoc) => void; onExit: () => void }) {
  const rich = useEditor({
    extensions: EXTENSIONS,
    content: doc,
    autofocus: 'all',
    onUpdate: ({ editor }) => onChange(editor.getJSON()),
    onTransaction: () => richVersionAtom.update((v) => v + 1),
    editorProps: {
      handleKeyDown: (_, e) => {
        e.stopPropagation()
        if (e.key === 'Escape' || (e.key === 'Enter' && (e.ctrlKey || e.metaKey))) {
          onExit()
          return true
        }
        return false
      },
    },
  })
  useEffect(() => {
    richEditorAtom.set(rich)
    return () => { richEditorAtom.set(null) }
  }, [rich])
  return <EditorContent editor={rich} className="ca-text__input ca-text__rich" style={style} onPointerDown={(e) => e.stopPropagation()} />
}
