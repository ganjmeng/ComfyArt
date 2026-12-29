import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'
import { atom, createShapeId, type Editor, type TLImageShape, type TLShape, type TLShapeId, type TLVideoShape } from 'tldraw'

import { commentTarget } from './actions'
import { botEnabledAtom, captureChatDestination, chatIdAtom, logDirect, sendMessage, settingsAtom, type BotBlock, type BotMessage, type SendInput } from './bot'
import { capRefs, createGenerator, generate, genInfoOf, nearestRatio } from './generate'
import { DURATIONS, VIDEO_RATIOS } from './genOptions'
import { uploadImage, viewUrl, type RefKind } from './comfy'
import { fileSrc, placeMedia, toMedia, type ErrorSink } from './jobs'
import { describeItem, itemImages, linkedKit, type LibraryItem } from './library'
import { ask, ocrLines, parseJson, transcribeFile } from './llm'
import { readLocal } from './localPrefs'
import { currentProject } from './notices'
import { AUDIO, AUDIO_SIZE, type AudioShape } from './shapes/EmbedShapes'
import { refFrameContents, refFrameOf, refLinkedOf } from './chatFrame'
import { memoryPrompt } from './memory'
import { formatCanvasSnapshot, packUnifiedContext, type SnapshotNode } from './canvasSnapshot'
import { OWNER_DEFAULT, WORKSPACE_DEFAULT } from './memoryStore'
import { directSettings, modelOf } from './models'
import { COMMENT, type CommentShape } from './shapes/CommentShape'
import { GENERATOR, type GeneratorShape } from './shapes/GeneratorShape'
import { blockHiddenSkill, selectedPresetPrompt, type Skill } from './skills'
import { t } from './i18n'
import { addProjectReferences, projectReferences, referenceKey, referenceName, type ProjectReference } from './projectReferences'
import { referenceSourceKey } from './refDedupe'

export type AgentMode = 'agent' | 'image' | 'video'

export const draftAtom = atom('agent draft', '')
export const extraRefsAtom = atom<TLShapeId[]>('agent refs', [])
/** #644/#725: composer-only reference images (no canvas shape) — an old ?skill= link (visible or hidden) restores its refs here. */
export interface LooseRef { src: string; name: string; notes?: string; referenceKey?: string }
export const looseRefsAtom = atom<LooseRef[]>('composer loose refs', [])
export const agentModeAtom = atom<AgentMode>('agent mode', 'agent')
export const kitsAtom = atom<LibraryItem[]>('agent kits', [])

/** Bind the library entry and design inputs, independent of UI language, cover and default status.
 * Image references are addresses, not a guarantee about bytes overwritten at the same URL. */
export function kitRevision(kit: LibraryItem): string {
  const { id, kind, name, description, colors, roles, fonts, logos, images } = kit
  const snapshot = JSON.stringify([id, kind, name, description, colors, roles ?? [], fonts, logos ?? [], images])
  return bytesToHex(sha256(new TextEncoder().encode(snapshot)))
}

export function availableDraftReferences(draft: LooseRef[], prepared: ProjectReference[]) {
  return draft.flatMap((ref) => {
    const matches = prepared.filter((item) => item.src === ref.src
      && (!ref.referenceKey || referenceKey(item) === ref.referenceKey))
    if (ref.referenceKey) return matches.length ? [ref] : []
    // Old skill links only know the source. A unique card can supply its purpose,
    // while copies with distinct purposes require an explicit choice.
    if (matches.length !== 1) return [ref]
    const [item] = matches
    return [{ ...ref, name: referenceName(item), referenceKey: referenceKey(item) }]
  })
}

export function attachProjectReference(ref: ProjectReference, { keepExistingPurposeFrom }: {
  keepExistingPurposeFrom?: ProjectReference[]
} = {}) {
  const item = {
    src: ref.src, name: referenceName(ref), referenceKey: referenceKey(ref),
  }
  const source = referenceSourceKey(ref.src)
  looseRefsAtom.update((refs) => {
    const index = refs.findIndex((entry) => referenceSourceKey(entry.src) === source)
    if (index < 0) return [...refs, item]
    if (keepExistingPurposeFrom && availableDraftReferences([refs[index]], keepExistingPurposeFrom).length) return refs
    return refs.map((entry, position) => position === index ? item : entry)
  })
}

export type RefShape = TLImageShape | TLVideoShape | AudioShape
export interface ChatDoc { src: string; name: string }

export const docsAtom = atom<ChatDoc[]>('agent docs', [])
export const DOC_ACCEPT = '.pdf,.docx,.md,.markdown,.txt,.json'
export const isRefShape = (s: TLShape): s is RefShape => s.type === 'image' || s.type === 'video' || s.type === AUDIO

export const srcOf = (editor: Editor, shape: RefShape): string | null => fileSrc(editor, shape)

export function refKindOf(shape: RefShape): RefKind {
  return shape.type === AUDIO ? 'audio' : shape.type
}

function mediaName(editor: Editor, shape: RefShape): string {
  if (shape.type === AUDIO) return shape.props.name
  const asset = shape.props.assetId ? editor.getAsset(shape.props.assetId) : null
  return (asset?.type === shape.type && asset.props.name) || ''
}

const REF_LONG = 512
const isDoc = (f: File) => DOC_ACCEPT.split(',').some((ext) => f.name.toLowerCase().endsWith(ext))

export async function uploadRefs(editor: Editor, files: File[]) {
  const prepareImages = agentModeAtom.get() === 'agent'
  const project = currentProject()
  const user = readLocal('Comfy.userId')
  const chat = chatIdAtom.get()
  const sameProject = () => !editor.isDisposed && currentProject() === project && readLocal('Comfy.userId') === user
  let prepared = false
  for (const f of files) {
    const kind = f.type.startsWith('video/') ? 'video' : f.type.startsWith('image/') ? 'image' : f.type.startsWith('audio/') ? 'audio' : null
    if (!kind && !isDoc(f)) continue
    const ref = await uploadImage(f, f.name)
    if (!sameProject()) return false
    if (!kind) {
      if (chatIdAtom.get() === chat) docsAtom.set([...docsAtom.get(), { src: viewUrl(ref), name: f.name }])
      continue
    }
    if (kind === 'image' && prepareImages) {
      const [item] = addProjectReferences(editor, [{ src: viewUrl(ref), name: f.name, source: 'upload' }])
      if (chatIdAtom.get() === chat) attachProjectReference(item)
      prepared = true
      continue
    }
    const center = editor.getViewportPageBounds().center
    let id: TLShapeId
    if (kind === 'audio') {
      id = createShapeId()
      editor.createShape({ id, type: AUDIO, x: center.x - AUDIO_SIZE[0] / 2, y: center.y - AUDIO_SIZE[1] / 2, props: { src: viewUrl(ref), name: f.name } })
    } else {
      const m = await toMedia(ref, kind)
      if (!sameProject()) return false
      const w = Math.min(m.w, REF_LONG)
      id = placeMedia(editor, m, f.name, center.x - w / 2, center.y - w * m.h / m.w / 2, w)
    }
    if (chatIdAtom.get() === chat) extraRefsAtom.set([...extraRefsAtom.get().filter((x) => x !== id), id])
  }
  return prepared
}


/** #384: compact per-turn canvas snapshot for the agent request body (shares #382 budget). */
export function canvasNodesFromEditor(editor: Editor): { nodes: SnapshotNode[]; selection: string[] } {
  const ids = [...editor.getCurrentPageShapeIds()]
  const selection = [...editor.getSelectedShapeIds()].map(String)
  const nodes: SnapshotNode[] = []
  for (const id of ids) {
    const shape = editor.getShape(id)
    if (!shape || shape.type === COMMENT) continue
    const gen = genInfoOf(shape)
    const workflow = gen?.workflow
      || (shape.type === GENERATOR ? (shape as GeneratorShape).props.workflow : undefined)
    const model = workflow ? (modelOf(workflow)?.label || workflow) : undefined
    let name: string | undefined
    if (shape.type === 'frame') name = (shape as { props: { name?: string } }).props.name
    else if ('props' in shape && typeof (shape as { props: { text?: string } }).props.text === 'string') {
      name = (shape as { props: { text: string } }).props.text.slice(0, 80)
    }
    nodes.push({ id: String(shape.id), type: String(shape.type), ...(name ? { name } : {}), ...(model ? { model } : {}) })
  }
  return { nodes, selection }
}

// The saved message owns reference order and purpose. A reused shape ID can now
// point to different pixels. Detached images/videos use the same loose:N path
// as uploads, so the planner and generation tools resolve the same originals.
function replayReferences(editor: Editor, blocks: BotBlock[]): SendInput['refs'] {
  const refs: SendInput['refs'] = []
  const reserved = new Set(blocks.map((b) => b.shape))
  const used = new Set<string>()
  let next = 0
  for (const { type, shape, url, name, notes, note_source } of blocks) {
    if (type !== 'image' && type !== 'video' && type !== 'audio') continue
    const live = shape?.startsWith('shape:') ? editor.getShape(shape as TLShapeId) : undefined
    const media = live && isRefShape(live) && refKindOf(live) === type ? live : null
    const src = media && srcOf(editor, media)
    const matches = media && src && url && referenceSourceKey(src) === referenceSourceKey(url)
    // Never start a transcription for detached audio or fetch an untrusted URL from history.
    if (!url || (!matches && (type === 'audio' || !/^\/(?:api\/)?view\?/.test(url)))) {
      throw new Error(t('agentPanel.referenceUnavailable'))
    }
    let id = matches || (shape && /^loose:\d+$/.test(shape)) ? shape : undefined
    if (!id || used.has(id)) {
      while (reserved.has(`loose:${next}`)) next++
      id = `loose:${next++}`
    }
    used.add(id)
    // Identical originals and note text can come from different authors.
    refs.push({
      id, src: url, kind: type, name: name || (matches ? mediaName(editor, media) : ''),
      ...(notes ? { notes } : {}),
      ...(type === 'image' && notes && note_source === 'analysis' ? { note_source } : {}),
    })
  }
  return refs
}

export async function sendToAgent(editor: Editor, text: string, refs: RefShape[], skill: Skill | null, kits: LibraryItem[] = [], docs: ChatDoc[] = [], context = '', opts?: { runMode?: 'interactive' | 'unattended'; chip?: string; loose?: LooseRef[]; onCreated?: (id: string) => void; replay?: Pick<BotMessage, 'chat_id' | 'blocks'> }) {
  // #673 safety net: a hidden (deferred) skill never starts a run — no request at all; the composer shows the notice.
  if (blockHiddenSkill(skill)) return
  const replay = opts?.replay
  const linked = replay ? null : linkedKit(editor.getDocumentSettings().meta.brandKit)
  if (linked && !kits.some((k) => k.id === linked.id)) kits = [...kits, linked]
  // Snapshot the matched kit before any asynchronous transcription.
  const selectedKits = kits.map((k) => ({
    name: k.name, description: describeItem(k), images: itemImages(k), kit_revision: kitRevision(k),
  }))
  const prepared = replay ? [] : projectReferences(editor)
  const looseDraft = availableDraftReferences(opts?.loose ?? [], prepared)
  const resolveCanvasRef = (shape: RefShape) => {
    const src = srcOf(editor, shape)
    return src ? [{ shape, src, kind: refKindOf(shape) }] : []
  }
  const canvas = refs.flatMap(resolveCanvasRef)
  // Only replay the linked frame's original brief. Its live ID may now
  // identify a different board, and the canvas snapshot must stay current.
  let frameBrief = replay?.blocks[0]?.frame_brief
  const frame = !replay && refLinkedOf(editor) ? refFrameOf(editor) : null
  if (frame) {
    const { media, notes } = refFrameContents(editor, frame)
    const attached = looseDraft.length + canvas.length
    const originalPositions = new Map(looseDraft.map((ref, index) => [referenceSourceKey(ref.src), index + 1]))
    const chosenPositions = new Map(canvas.map(({ shape }, index) => [shape.id, looseDraft.length + index + 1]))
    for (const [index, { src, kind }] of canvas.entries()) {
      if (kind !== 'image') continue
      const source = referenceSourceKey(src)
      if (!originalPositions.has(source)) originalPositions.set(source, looseDraft.length + index + 1)
    }
    const reused = new Set<number>()
    for (const item of media.filter(isRefShape).flatMap(resolveCanvasRef)) {
      // Chosen items keep their order. Only images added by the linked frame are deduplicated.
      const { shape, src, kind } = item
      const source = kind === 'image' ? referenceSourceKey(src) : null
      const position = chosenPositions.get(shape.id) ?? (source !== null ? originalPositions.get(source) : undefined)
      if (position !== undefined) {
        if (position <= attached) reused.add(position)
        continue
      }
      canvas.push(item)
      if (source !== null) originalPositions.set(source, looseDraft.length + canvas.length)
    }
    const first = attached + 1
    const last = looseDraft.length + canvas.length
    const items = last >= first ? ` Attached ${first === last ? `item ${first} comes` : `items ${first}-${last} come`} from it.` : ''
    const existing = reused.size ? ` Already attached reference items from it: ${[...reused].sort((a, b) => a - b).join(', ')}.` : ''
    const said = notes.length ? ` Notes in it: ${notes.map((n) => JSON.stringify(n)).join('; ')}.` : ''
    if (items || existing || said) {
      frameBrief = `${JSON.stringify(frame.props.name)}: follow it as the reference for this work.${items}${existing}${said}`
    }
  }
  if (frameBrief) {
    const origin = frame ? `(${frame.id})` : '(original instructions at send time, independent of the current canvas)'
    context = [context, `[Linked reference frame ${origin} ${frameBrief}]`].filter(Boolean).join('\n')
  }
  const canvasRefs = canvas.map(({ shape, src, kind }) => ({ id: shape.id, src, name: mediaName(editor, shape), kind }))
  const loose = looseDraft.map((l, i) => {
    const ref = l.referenceKey ? prepared.find((item) => referenceKey(item) === l.referenceKey && item.src === l.src) : undefined
    const notes = ref?.notes ?? l.notes
    return { id: `loose:${i}` as TLShapeId, src: l.src, name: ref ? referenceName(ref) : l.name,
      kind: 'image' as const, ...(notes ? { notes } : {}) }
  })
  // #911-A2/#971: composer-only (loose) refs are numbered image-1..N before canvas refs (refChipLabel),
  // so they must be sent first too. Appending them swapped image-1/image-2 for the server and the model.
  const sent: SendInput['refs'] = replay ? replayReferences(editor, replay.blocks) : [...loose, ...canvasRefs]
  const audio = sent.filter(ref => ref.kind === 'audio')
  if (audio.length) {
    const currentDestination = captureChatDestination()
    await Promise.all(audio.map(async ref => {
      const transcript = await transcribeFile(ref.src).catch(() => '')
      if (transcript) ref.transcript = transcript
    }))
    // Do not combine the previous brief with another chat's canvas or memory.
    if (editor.isDisposed || !currentDestination()) throw new Error(t('chatMessage.canceled'))
  }
  const mem = settingsAtom.get()['memory-enabled'] === false ? '' : memoryPrompt(text)
  // #384: every turn attaches a fresh canvas snapshot; pack against the shared #382 window budget.
  const { nodes, selection } = canvasNodesFromEditor(editor)
  const snap = formatCanvasSnapshot({
    nodes,
    selection,
    owner_id: OWNER_DEFAULT,
    workspace_id: WORKSPACE_DEFAULT,
    project_id: String(editor.getDocumentSettings().meta?.projectId || 'local'),
  })
  const packed = packUnifiedContext({
    memoryPrompt: mem,
    snapshot: snap.text,
    text,
    imageCount: sent.length,
  })
  const ctx = [packed.snapshot, context].filter(Boolean).join('\n')
  // #978: the selected template's prompt travels with the skill in the message body — one boundary for every
  // skill, and the agent is guaranteed to read it (unlike a UI-only selection). No template → payload unchanged.
  const preset = skill ? selectedPresetPrompt(skill, text) : null
  await sendMessage({
    text,
    refs: sent,
    docs,
    kits: selectedKits,
    ...(skill ? { skill: skill.name, skill_id: skill.id } : {}),
    ...(preset ? { preset } : {}),
    memory: packed.memoryPrompt,
    ...(ctx ? { context: ctx } : {}),
    ...(frameBrief ? { frame_brief: frameBrief } : {}),
    ...(opts?.runMode ? { run_mode: opts.runMode } : {}),
    ...(opts?.chip ? { chip: opts.chip } : {}),
  }, replay?.chat_id, { disposed: () => editor.isDisposed, onCreated: opts?.onCreated })
}

export function commentNotes(editor: Editor, comments: CommentShape[]) {
  const images: TLImageShape[] = []
  const lines = comments.map((c) => {
    const text = `- ${c.props.text.trim()}`
    const target = commentTarget(editor, c)
    if (!target) return text
    if (!images.some((s) => s.id === target.shape.id)) images.push(target.shape)
    const r = target.region
    return `${text} [on ${target.shape.id}, region x=${Math.round(r.x)} y=${Math.round(r.y)} w=${Math.round(r.w)} h=${Math.round(r.h)} of ${target.src.w}×${target.src.h} px]`
  })
  return { text: lines.join('\n'), images }
}

export function commentsToChat(editor: Editor, comments: CommentShape[]) {
  const { text, images } = commentNotes(editor, comments)
  draftAtom.set([draftAtom.get(), text].filter(Boolean).join('\n'))
  extraRefsAtom.set([...new Set([...extraRefsAtom.get(), ...images.map((s) => s.id)])])
}

export type { DirectSettings } from './models'

export interface DirectRun { refs: RefShape[]; prompt: string; near?: TLShapeId; loose?: string[] }

const RESULT_GAP = 40

function startDirect(editor: Editor, run: DirectRun, video: boolean, onError: ErrorSink): BotBlock {
  const refs = run.refs.filter((r): r is TLImageShape => r.type === 'image')
  const settings = directSettings(video ? 'video' : 'image')
  const picked = settings.ratio ?? (video ? VIDEO_RATIOS[0] : '1:1')
  const ratio = video && refs[0] ? nearestRatio(refs[0].props.w / refs[0].props.h, VIDEO_RATIOS) : picked
  const media = video && run.refs.some((r) => r.type !== 'image')
  const own = run.refs.flatMap((r) => srcOf(editor, r) ?? [])
  const srcs = media ? capRefs([...own, ...(run.loose ?? [])]) : [...refs.flatMap((r) => srcOf(editor, r) ?? []), ...(run.loose ?? [])].slice(0, video ? 1 : undefined)
  const near = run.near && editor.getShapePageBounds(run.near)
  const holder = createGenerator(editor, video, { ...settings, prompt: run.prompt, ratio }, false, near ? [near.x, near.maxY + RESULT_GAP] : undefined)
  if (srcs.length) editor.updateShape<GeneratorShape>({ id: holder, type: GENERATOR, meta: { refs: srcs, ...(media ? { videoMode: 'refs' } : {}) } })
  void generate(editor, editor.getShape<GeneratorShape>(holder)!, onError)
  const model = modelOf(editor.getShape<GeneratorShape>(holder)!.props.workflow)?.label
  return {
    type: 'task',
    label: t('agent.directLabel', video ? t('dock.videoGeneration') : t('dock.imageGeneration'), ratio),
    holder,
    detail: { tool: video ? 'generate_video' : 'generate_image', prompt: run.prompt, ...(model ? { model } : {}), params: { aspect_ratio: ratio, ...(srcs.length ? { references: srcs.length } : {}) } },
  }
}

export function eachRuns(refs: RefShape[], targets: RefShape[], promptFor: (runRefs: RefShape[]) => string): DirectRun[] {
  if (!targets.length) return [{ refs, prompt: promptFor(refs) }]
  return targets.map((target) => {
    const runRefs = refs.filter((r) => r === target || !targets.includes(r))
    return { refs: runRefs, prompt: promptFor(runRefs), near: target.id }
  })
}

export async function generateDirect(editor: Editor, text: string, runs: DirectRun[], video: boolean, onError: ErrorSink) {
  const blocks = runs.map((run) => startDirect(editor, run, video, onError))
  if (botEnabledAtom.get()) await logDirect(text, blocks)
}

export function eachLine(refs: RefShape[], targets: RefShape[]): string {
  const n = (list: RefShape[]) => list.map((r) => refs.indexOf(r) + 1).join(', ')
  const shared = refs.filter((r) => !targets.includes(r))
  return `[Do this separately for each of attached items ${n(targets)}: one result per item, placed next to it${shared.length ? `, reusing attached items ${n(shared)} in every result` : ''}.]`
}

const STORY_SYSTEM = `Split a video idea into a storyboard. Reply with ONE JSON object and nothing else: {"scenes": [{"prompt": "<detailed English shot description with camera motion and sound>", "duration": ${DURATIONS.join('|')}}]}. Use as many scenes as the idea needs and keep characters and style consistent.`

export async function planStoryboard(idea: string): Promise<{ prompt: string; duration: number }[]> {
  const scenes = parseJson(await ask(idea, STORY_SYSTEM, []))?.scenes
  if (!Array.isArray(scenes)) throw new Error(t('agent.smartStoryboardFailedPleaseTry'))
  return scenes.filter((s) => s?.prompt).map((s) => ({ prompt: String(s.prompt), duration: DURATIONS.includes(Number(s.duration)) ? Number(s.duration) : DURATIONS[0] }))
}

export async function extractText(editor: Editor, shape: TLImageShape): Promise<string> {
  const src = srcOf(editor, shape)
  if (!src) return ''
  return (await ocrLines(src)).join('\n')
}
