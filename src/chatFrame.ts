import { createShapeId, isShapeId, react, type Editor, type TLFrameShape, type TLShape, type TLShapeId } from 'tldraw'

import { chatIdAtom, chatsAtom, messagesAtom, type BotBlock } from './bot'
import { clearAgentSelection, fileSrc, freeSpot } from './jobs'
import { TEXT, type TextShape } from './shapes/TextShape'
import { onComfyEvent } from './ws'
import { t } from './i18n'

const FRAME_W = 1200
const FRAME_H = 800

const frames = (editor: Editor, anyPage = false) => (anyPage ? editor.store.query.records('shape').get() : editor.getCurrentPageShapes()).filter((s): s is TLFrameShape => s.type === 'frame')

export const chatFrameOf = (editor: Editor, chatId: string, anyPage = false) => frames(editor, anyPage).find((f) => f.meta.chatId === chatId) ?? null

const chatTitle = (chatId: string) => chatsAtom.get().find((c) => c.id === chatId)?.title || t('chatFrame.untitled')

function createFrame(editor: Editor, name: string, meta: Record<string, string | boolean>): TLFrameShape {
  const id = createShapeId()
  const [x, y] = freeSpot(editor, FRAME_W, FRAME_H)
  editor.createShape<TLFrameShape>({ id, type: 'frame', x, y, props: { w: FRAME_W, h: FRAME_H, name }, meta: { layout: 'auto', wMode: 'hug', hMode: 'hug', ...meta } })
  return editor.getShape<TLFrameShape>(id)!
}

function ensureChatFrame(editor: Editor, chatId: string): TLFrameShape {
  return chatFrameOf(editor, chatId, true) ?? createFrame(editor, chatTitle(chatId), { chatId })
}

export function placeInChatFrame(editor: Editor, id: TLShapeId, chatId: string) {
  const frame = ensureChatFrame(editor, chatId)
  editor.reparentShapes([id], frame.id)
  const shape = editor.getShape(id)!
  editor.updateShape({ id, type: shape.type, x: 0, y: frame.props.h })
}

export function locateChatFrame(editor: Editor, chatId: string) {
  const frame = chatFrameOf(editor, chatId, true)
  if (!frame) return
  if (editor.getAncestorPageId(frame) !== editor.getCurrentPageId()) editor.setCurrentPage(editor.getAncestorPageId(frame)!)
  editor.select(frame.id)
  editor.zoomToSelection({ animation: { duration: 200 } })
}

export const refFrameOf = (editor: Editor) => frames(editor).find((f) => f.meta.refFrame) ?? null

export function createRefFrame(editor: Editor): TLFrameShape {
  const frame = createFrame(editor, t('chatFrame.refFrame'), { refFrame: true })
  editor.select(frame.id)
  editor.zoomToSelectionIfOffscreen(64, { animation: { duration: 200 } })
  return frame
}

export function refFrameContents(editor: Editor, frame: TLFrameShape) {
  const shapes = editor.getSortedChildIdsForParent(frame.id).map((id) => editor.getShape(id)).filter((s): s is TLShape => !!s)
  return {
    media: shapes.filter((s) => fileSrc(editor, s)),
    notes: shapes.filter((s): s is TextShape => s.type === TEXT).map((s) => s.props.text.trim()).filter(Boolean),
  }
}

export const refLinkedOf = (editor: Editor) => !!editor.getDocumentSettings().meta.refLinked

export function setRefLinked(editor: Editor, linked: boolean) {
  const doc = editor.getDocumentSettings()
  editor.updateDocumentSettings({ meta: { ...doc.meta, refLinked: linked } })
}

function fitImageChoices(editor: Editor, ask: BotBlock) {
  if (ask.kind && ask.kind !== 'question') return
  const questions = ask.questions?.length ? ask.questions : [ask]
  const options = questions.flatMap(q => (q.page ?? 1) === 1 ? q.options ?? [] : []).filter(o => o.image_url)
  if (options.length < 2 || editor.getCameraState() !== 'idle' || editor.inputs.getIsPointing() ||
      editor.inputs.getIsPanning() || editor.inputs.isPinching) return

  const ids = new Set<TLShapeId>()
  for (const { id, image_url } of options) {
    if (!isShapeId(id)) return
    const shape = editor.getShape(id)
    if (shape?.type !== 'image' || editor.getAncestorPageId(shape) !== editor.getCurrentPageId() ||
        editor.isShapeHidden(shape) || !shape.opacity || fileSrc(editor, shape) !== image_url) return
    ids.add(id)
  }
  if (ids.size < 2) return
  const candidates = [...ids]
  const bounds = editor.getShapesPageBounds(candidates)
  if (!bounds) return

  // Side panels already reduce the editor viewport. Leave room for floating tools.
  let fitted = false
  const fit = () => {
    const viewport = editor.getViewportScreenBounds()
    const inset = Math.min(224, viewport.w * 0.28, viewport.h * 0.4)
    if (fitted || !editor.getViewportPageBounds().contains(bounds.clone().expandBy(inset / 2 / editor.getZoomLevel()))) {
      editor.zoomToBounds(bounds, { inset, targetZoom: 1 })
      fitted = true
    }
  }
  clearAgentSelection(editor, candidates)
  fit()

  // Only follow resizes while this question owns the same page and camera.
  const chat = chatIdAtom.get()
  const page = editor.getCurrentPageId()
  let camera = editor.getCamera()
  let size = editor.getViewportScreenBounds()
  let frame = 0
  let active = true
  const stop = react('resize image choices', () => {
    if (!active) return
    if (chatIdAtom.get() !== chat || editor.getCurrentPageId() !== page ||
        !messagesAtom.get().at(-1)?.blocks.some(b => b.ask_id === ask.ask_id && b.status === 'pending')) {
      active = false
      cancelAnimationFrame(frame)
      return
    }
    const next = editor.getViewportScreenBounds()
    if (next.w === size.w && next.h === size.h) return
    size = next
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(() => {
      if (!active || editor.getCamera() !== camera || editor.inputs.getIsPointing() ||
          editor.inputs.getIsPanning() || editor.inputs.isPinching) return
      if (!editor.getShapesPageBounds(candidates)?.equals(bounds)) return
      fit()
      camera = editor.getCamera()
    })
  })
  return () => { stop(); cancelAnimationFrame(frame) }
}

export function startChatFrames(editor: Editor) {
  let lastAsk: string | undefined
  let stopFit: (() => void) | undefined
  const unsubscribe = onComfyEvent('comfyart-bot', (e: { event: string; chat_id: string; title?: string; ask_id?: string }) => {
    if (e.event === 'turn_ask_resolved' && e.ask_id === lastAsk) stopFit?.()
    if (e.event === 'turn_ask' && e.chat_id === chatIdAtom.get() && e.ask_id && e.ask_id !== lastAsk) {
      const message = messagesAtom.get().at(-1)
      if (message?.chat_id !== e.chat_id || message.role !== 'assistant') return
      const ask = message.blocks.find(b => b.type === 'ask' && b.ask_id === e.ask_id && b.status === 'pending')
      if (!ask) return
      lastAsk = e.ask_id
      stopFit?.()
      stopFit = fitImageChoices(editor, ask)
      return
    }
    if (e.event !== 'turn_done' || !e.title) return
    const frame = chatFrameOf(editor, e.chat_id, true)
    if (frame && frame.props.name === t('chatFrame.untitled')) editor.updateShape<TLFrameShape>({ id: frame.id, type: 'frame', props: { name: e.title } })
  })
  return () => { unsubscribe(); stopFit?.() }
}
