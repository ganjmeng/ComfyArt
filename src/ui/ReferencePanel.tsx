import { useRef, useState } from 'react'
import { createShapeId, useValue, type Editor, type TLImageShape } from 'tldraw'

import { attachProjectReference, availableDraftReferences, looseRefsAtom, srcOf } from '../agent'
import { prepareLibraryReference } from '../assets'
import { imageUrl, refFromUrl, uploadImage, viewUrl } from '../comfy'
import { createGenerator, generate } from '../generate'
import { type ErrorSink, errorText, freeSpot, placeMedia, toMedia } from '../jobs'
import { ask, stripThink } from '../llm'
import { downloadUrl } from '../psd'
import type { GeneratorShape } from '../shapes/GeneratorShape'
import { AssetGrid } from './AssetPicker'
import { Icons } from './icons'
import { Popover } from './Popover'
import { Chips } from './Chips'
import { lang, t } from '../i18n'
import { uuid } from '../id'
import { isEnter } from './keys'
import {
  addProjectReferences, projectReferences, referenceKey, referenceName, referenceNotes, setProjectReferences,
  type ProjectReference, type ReferenceSource,
} from '../projectReferences'

const SOURCES: [ReferenceSource | 'all', string][] = [['all', t('common.all')], ['upload', t('assetPicker.upload')], ['canvas', t('referencePanel.canvas')], ['assets', t('referencePanel.library')]]
const SORTS: [string, string][] = [['time', t('referencePanel.newest')], ['name', t('referencePanel.name')]]

async function copyImage(src: string) {
  if (!navigator.clipboard) throw new Error(t('referencePanel.copyNeedsSecureContext'))
  const blob = await (await fetch(src)).blob()
  const png = blob.type === 'image/png' ? blob : await new Promise<Blob>((resolve) => {
    const img = new Image()
    img.onload = () => {
      const c = document.createElement('canvas')
      c.width = img.naturalWidth
      c.height = img.naturalHeight
      c.getContext('2d')!.drawImage(img, 0, 0)
      c.toBlob((b) => resolve(b!), 'image/png')
    }
    img.src = URL.createObjectURL(blob)
  })
  await navigator.clipboard.write([new ClipboardItem({ 'image/png': png })])
}

const MOOD_GAP = 24
const MOOD_COLS = 3
const MOOD_W = 360
const ANALYSES: [string, string][] = [
  [t('referencePanel.styleAnalysis'), 'Analyze the visual style of this image for a designer: palette (with hex), lighting, texture, typography, mood and medium.'],
  [t('referencePanel.compositionAnalysis'), 'Analyze the composition of this image for a designer: layout grid, focal point, balance, depth, negative space and camera angle.'],
]

async function moodboard(editor: Editor, refs: ProjectReference[]) {
  const media = await Promise.all(refs.map((r) => toMedia(refFromUrl(r.src), 'image')))
  const heights = media.map((m) => MOOD_W * m.h / m.w)
  const cols = Array.from({ length: Math.min(MOOD_COLS, media.length) }, () => MOOD_GAP)
  const spots = media.map((_, i) => {
    const c = cols.indexOf(Math.min(...cols))
    const spot = { x: MOOD_GAP + c * (MOOD_W + MOOD_GAP), y: cols[c] }
    cols[c] += heights[i] + MOOD_GAP
    return spot
  })
  const frameId = createShapeId()
  const center = editor.getViewportPageBounds().center
  const w = cols.length * (MOOD_W + MOOD_GAP) + MOOD_GAP
  const h = Math.max(...cols)
  editor.run(() => {
    editor.createShape({ id: frameId, type: 'frame', x: center.x - w / 2, y: center.y - h / 2, props: { w, h, name: t('referencePanel.moodBoard') } })
    media.forEach((m, i) => placeMedia(editor, m, t('common.reference'), spots[i].x, spots[i].y, MOOD_W,
      frameId, { projectReferenceKey: referenceKey(refs[i]) }))
  })
  editor.select(frameId)
  editor.zoomToSelection({ animation: { duration: 200 } })
}

export function ReferencePanel({ editor, onError, onAttached }: { editor: Editor; onError: ErrorSink; onAttached: () => void }) {
  const refs = useValue('references', () => projectReferences(editor), [editor])
  const attached = availableDraftReferences(useValue(looseRefsAtom), refs)
  const selected = useValue('selected for refs', () => editor.getSelectedShapes().filter((s): s is TLImageShape => s.type === 'image'), [editor])
  const [pick, setPick] = useState(false)
  const [options, setOptions] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [busy, setBusy] = useState<string | null>(null)
  const file = useRef<HTMLInputElement>(null)
  const [source, setSource] = useState<ReferenceSource | 'all'>('all')
  const [sort, setSort] = useState('time')
  const [menu, setMenu] = useState<string | null>(null)
  const [renaming, setRenaming] = useState<string | null>(null)
  const [noting, setNoting] = useState<string | null>(null)
  const add = (items: ProjectReference[]) => {
    addProjectReferences(editor, items)
    setSource('all')
  }
  const update = (key: string, patch: Partial<ProjectReference>) => setProjectReferences(editor, projectReferences(editor).map((r) => (referenceKey(r) === key ? { ...r, ...patch } : r)))
  const removeRef = (key: string) => {
    setProjectReferences(editor, projectReferences(editor).filter((r) => referenceKey(r) !== key))
    looseRefsAtom.update((items) => items.filter((r) => r.referenceKey !== key))
  }
  const shown = refs.filter((r) => source === 'all' || (r.source ?? 'upload') === source)
    .sort((a, b) => (sort === 'name' ? referenceName(a).localeCompare(referenceName(b)) : (b.time ?? 0) - (a.time ?? 0)))
  const act = (fn: () => unknown) => () => { setMenu(null); void Promise.resolve().then(fn).catch((e) => onError(errorText(e))) }
  const upload = async (files: File[]) => {
    for (const f of files) {
      if (f.type.startsWith('image/')) add([{ src: viewUrl(await uploadImage(f, f.name)), name: f.name, source: 'upload' }])
    }
  }
  const analyze = async (r: ProjectReference, [label, prompt]: [string, string]) => {
    setBusy(`${r.src}${label}`)
    try {
      const text = await ask(`${prompt} Answer in concise ${lang === 'zh' ? 'Chinese' : 'English'} bullet points.`, 'You are a senior art director.', [r.src])
      const result = stripThink(text).trim()
      const key = referenceKey(r)
      if (result && projectReferences(editor).some((item) => referenceKey(item) === key && item.src === r.src)) {
        update(key, { analysis: { label, text: result } })
      }
    } catch (e) {
      onError(errorText(e))
    } finally {
      setBusy(null)
    }
  }
  const variant = (r: ProjectReference) => {
    const id = createGenerator(editor, false, { prompt: 'A fresh variation of the reference image: same style, palette and subject, new composition and details.', ratio: '1:1', count: 2 }, true)
    editor.updateShape<GeneratorShape>({ id, type: 'generator', meta: { refs: [r.src] } })
    void generate(editor, editor.getShape<GeneratorShape>(id)!, onError)
  }
  const toCanvas = async (r: ProjectReference) => {
    const m = await toMedia(refFromUrl(r.src), 'image')
    const w = Math.min(400, m.w)
    const [x, y] = freeSpot(editor, w, w * m.h / m.w)
    placeMedia(editor, m, referenceName(r), x, y, w, undefined, { projectReferenceKey: referenceKey(r) })
  }

  return (
    <div className="ca-project-refs" data-testid="project-references" data-drop={dragging || undefined}
      onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDragging(true) } }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDragging(false) }}
      onDrop={(e) => {
        setDragging(false)
        if (!e.dataTransfer.files.length) return
        e.preventDefault()
        void upload(Array.from(e.dataTransfer.files)).catch((err) => onError(errorText(err)))
      }}>
      {refs.length > 0 && <div className="ca-project-refs__toolbar">
        <Popover open={options} onOpenChange={setOptions} align="end"
          trigger={({ toggle, open }) => <button type="button" className="ca-bar__btn" aria-expanded={open} onClick={toggle}>
            <span className="ca-icon">{Icons.more}</span>{t('referencePanel.options')}
          </button>}>
          <div className="ca-menu">
            <div className="ca-style__row"><Chips value={source} options={SOURCES} onPick={setSource} /></div>
            <div className="ca-style__row"><Chips value={sort} options={SORTS} onPick={setSort} /></div>
            <button type="button" className="ca-menu__item" disabled={refs.length < 2}
              onClick={() => { setOptions(false); void moodboard(editor, refs).catch((err) => onError(errorText(err))) }}>
              <span className="ca-icon">{Icons.grid}</span>{t('referencePanel.moodboard')}
            </button>
          </div>
        </Popover>
      </div>}
      <input ref={file} type="file" accept="image/*" multiple hidden data-testid="project-reference-file"
        onChange={(e) => {
          const files = Array.from(e.currentTarget.files ?? [])
          e.currentTarget.value = ''
          void upload(files).catch((err) => onError(errorText(err)))
        }} />
      <div className="ca-project-refs__grid">
        <Popover
          open={pick}
          onOpenChange={setPick}
          trigger={({ toggle, open }) => <button type="button" className="ca-project-refs__add" data-testid="project-reference-add" aria-expanded={open} onClick={toggle}><span className="ca-icon">{Icons.plus}</span>{t('referencePanel.addReference')}</button>}
        >
          <div className="ca-menu ca-assets-pop">
            <button type="button" className="ca-menu__item" onClick={() => { setPick(false); file.current?.click() }}><span className="ca-icon">{Icons.upload}</span><span className="ca-menu__grow">{t('common.uploadFile')}</span></button>
            {selected.length > 0 && (
              <button type="button" className="ca-menu__item" onClick={() => { setPick(false); add(selected.flatMap((s) => {
                const src = srcOf(editor, s)
                return src ? [{ src, source: 'canvas' }] : []
              })) }}>
                <span className="ca-icon">{Icons.select}</span><span className="ca-menu__grow">{t('referencePanel.addSelected', selected.length)}</span>
              </button>
            )}
            <AssetGrid only="image" onPick={(item) => {
              setPick(false)
              try { prepareLibraryReference(editor, item); setSource('all') }
              catch (e) { onError(errorText(e)) }
            }} />
          </div>
        </Popover>
        {shown.map((r) => {
          const key = referenceKey(r)
          const name = referenceName(r)
          const notes = referenceNotes(r)
          const position = attached.findIndex((item) => item.src === r.src && item.referenceKey === key) + 1
          const inDraft = position > 0
          const action = inDraft ? t('referencePanel.removeFromChat') : t('libraryPanel.addToChat')
          const order = inDraft ? ` · ${t('referencePanel.draftPosition', position)}` : ''
          return (
              <div key={key} className="ca-project-refs__card" data-testid="project-reference-card">
                <div className="ca-project-refs__visual">
                  <button type="button" className="ca-project-refs__thumb" data-testid="project-reference-attach"
                    aria-pressed={inDraft} title={`${action}${order}`} aria-label={`${action} · ${name}${order}`}
                    onClick={() => {
                      if (inDraft) looseRefsAtom.update((items) => items.filter((item) => item.src !== r.src))
                      else { attachProjectReference(r); onAttached() }
                    }}>
                    <img src={imageUrl(r.src)} alt="" />
                    {inDraft && <span className="ca-project-refs__order" aria-hidden="true" data-testid="project-reference-draft-position">{position}</span>}
                    {!inDraft && <span className="ca-project-refs__tap" aria-hidden>{t('libraryPanel.addToChat')}</span>}
                  </button>
                  <Popover
                    open={menu === key}
                    onOpenChange={(o) => setMenu(o ? key : null)}
                    align="end"
                    trigger={({ toggle, open }) => <button type="button" className="ca-project-refs__menu" title={t('imageToolbar.more')}
                      aria-label={`${t('imageToolbar.more')} · ${name}`} aria-expanded={open} data-testid="project-reference-menu" onClick={toggle}>{Icons.more}</button>}
                  >
                    <div className="ca-menu">
                      <button type="button" className="ca-menu__item" onClick={act(() => window.open(r.src, '_blank', 'noopener,noreferrer'))}><span className="ca-menu__grow">{t('referencePanel.open')}</span></button>
                      <button type="button" className="ca-menu__item" onClick={act(() => toCanvas(r))}><span className="ca-menu__grow">{t('referencePanel.placeOnCanvas')}</span></button>
                      <button type="button" className="ca-menu__item" onClick={act(() => setRenaming(key))}><span className="ca-menu__grow">{t('batchRename.rename')}</span></button>
                      <button type="button" className="ca-menu__item" onClick={act(() => copyImage(r.src))}><span className="ca-menu__grow">{t('common.copy')}</span></button>
                      <button type="button" className="ca-menu__item" onClick={act(async () => { await copyImage(r.src); removeRef(key) })}><span className="ca-menu__grow">{t('common.cut')}</span></button>
                      <button type="button" className="ca-menu__item" onClick={act(() => setProjectReferences(editor, [...projectReferences(editor), { ...r, key: uuid().slice(0, 8), name: t('referencePanel.copy', name), time: Date.now() }]))}><span className="ca-menu__grow">{t('common.duplicate')}</span></button>
                      <button type="button" className="ca-menu__item" onClick={act(() => downloadUrl(r.src, name))}><span className="ca-menu__grow">{t('common.export')}</span></button>
                      {ANALYSES.map((a) => <button key={a[0]} type="button" className="ca-menu__item" disabled={!!busy}
                        onClick={act(() => analyze(r, a))}>{busy === `${r.src}${a[0]}` ? t('referencePanel.analyzing') : a[0]}</button>)}
                      <button type="button" className="ca-menu__item" onClick={act(() => variant(r))}>{t('referencePanel.generateVariations')}</button>
                      <div className="ca-menu__sep" />
                      <button type="button" className="ca-menu__item" onClick={act(() => removeRef(key))}><span className="ca-menu__grow">{t('common.remove')}</span></button>
                    </div>
                  </Popover>
                </div>
                {renaming === key
                  ? <input autoFocus className="ca-panel__input" aria-label={t('referencePanel.name')} defaultValue={name} onBlur={(e) => { setRenaming(null); if (e.target.value.trim()) update(key, { name: e.target.value.trim() }) }} onKeyDown={(e) => { e.stopPropagation(); if (isEnter(e)) e.currentTarget.blur() }} />
                  : <div className="ca-project-refs__name" title={name} onDoubleClick={() => setRenaming(key)}>{name}</div>}
                {noting === key
                  ? <textarea className="ca-project-refs__input" aria-label={t('referencePanel.purpose')} data-testid="project-reference-note-input"
                      autoFocus maxLength={1000} defaultValue={notes ?? ''} placeholder={t('referencePanel.purposePlaceholder')}
                      onKeyDown={(e) => { e.stopPropagation(); if (isEnter(e) && !e.shiftKey) { e.preventDefault(); e.currentTarget.blur() } }}
                      onBlur={(e) => {
                        const value = e.currentTarget.value.trim()
                        if (value !== (notes ?? '')) update(key, { notes: value })
                        setNoting(null)
                      }} />
                  : <button type="button" className="ca-project-refs__note" data-testid="project-reference-note"
                      aria-label={t('referencePanel.purpose')} title={notes} onClick={() => setNoting(key)}>
                      {notes || t('referencePanel.addPurpose')}
                    </button>}
                {r.notes != null && r.analysis && (
                  <details className="ca-project-refs__analysis">
                    <summary>{r.analysis.label}</summary>
                    <div>{r.analysis.text}</div>
                  </details>
                )}
              </div>
          )
        })}
      </div>
    </div>
  )
}
