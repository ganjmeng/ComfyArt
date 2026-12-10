import { agentError, agentErrorText, deliveryCharge } from './wsErrors'
import { react, type Editor, type TLImageShape, type TLShape, type TLShapeId, type TLVideoShape } from 'tldraw'

import * as actions from './actions'
import { generateAudio, imageTo3d, musicModels, viewsTo3d, voices } from './assetGen'
import { clampMusicSeconds, musicMissing } from './music'
import { editElements } from './elements'
import { bakeToImage, createMockup } from './mockup'
import { api, popAgentCommand, pushAgentCommand, refKind, type ImageRef, type RefKind } from './comfy'
import { ArtboardReviewError, CropPreviewError, LAYOUT_HANDLERS, shapeOf, type Args, type Handler } from './botLayout'
import { placeInChatFrame } from './chatFrame'
import { capRefs, createGenerator, generate, nearestRatio } from './generate'
import { durationNote, fitDuration, RATIOS, VIDEO_RATIOS, videoResolution } from './genOptions'
import { GIF_STILL_REFUSAL, clampFrameCount, clampFrameMs, gifHasStill, gifModelId } from './gifFile'
import { svgModelId } from './svgFile'
import { t, tl } from './i18n'
import { NATIVE_VIDEO_REFERENCE_FIELDS, VIDEO_TARGETS, type NativeVideoApproval, type NativeVideoRun } from './videoGraphs'
import { type ErrorSink, errorText, fileSrc, GAP, jobOf, mediaAsset, placeMedia, resultsAtom, toMedia, whenSubmitted } from './jobs'
import { agentModels, AUTO_VIDEO, FEATURE_MODELS, IMAGE_MODELS, isVideo, modelOf, modelPrefsAtom, type ModelDef } from './models'
import { pickSizeModel, SIZE_LOCK_REFUSED } from './sizeLockPref'
import { modesFor } from './refModes'
import { AUDIO } from './shapes/EmbedShapes'
import { GENERATOR, type GeneratorShape } from './shapes/GeneratorShape'
import { MOCKUP, type MockupShape } from './shapes/MockupShape'
import { vectorize } from './vectorize'
import type { Edit, TransitionType } from './videoEdit'
import { annotated, type Crop } from './workflows'
import { CLIENT_ID, onComfyEvent, onReconnect } from './ws'
import { setPendingModel, WS_ID } from './wavespeed'
import { CUSTOM_MODEL3D, customWorkflowCommand } from './customWorkflows'

const AUDIO_MAX_SECONDS = 1000

/** Tool result when the user declines the cost confirm. Agent must reply as normal chat text (#127). */
const COST_DECLINED = {
  cancelled: true,
  status: 'declined',
  note:
    '已取消该生成，未扣费 / Cancelled this generation; nothing was charged. '
    + 'Reply to the user with that message in a normal chat message (not as an error or notice), '
    + 'then ask how they want to adjust. Do not retry, resubmit, or change model/params for this plan item in this turn.',
} as const

async function awaitSubmit(holderId: string) {
  const gate = whenSubmitted(holderId)
  if (!gate) return 'ok' as const
  return gate
}

function imageOf(editor: Editor, id: unknown): TLImageShape {
  const shape = shapeOf(editor, id)
  if (shape.type !== 'image') throw new Error(`${shape.id} is a ${shape.type}, not an image`)
  return shape as TLImageShape
}

function videoOf(editor: Editor, id: unknown): TLVideoShape {
  const shape = shapeOf(editor, id)
  if (shape.type !== 'video') throw new Error(`${shape.id} is a ${shape.type}, not a video`)
  return shape as TLVideoShape
}

function regionOf(args: Args): Crop {
  const r = { x: Number(args.x) || 0, y: Number(args.y) || 0, w: Number(args.width), h: Number(args.height) }
  if (!(r.w > 0 && r.h > 0)) throw new Error('width and height must be positive image pixels')
  return r
}

/** portrait-studio redo (near_fit): right of the original if that spot is free, else below, above, left. */
function nextToFree(editor: Editor, id: TLShapeId, b: { x: number; y: number; w: number; h: number; maxX: number; maxY: number }) {
  const own = editor.getShapePageBounds(id)
  const w = own?.w || b.w
  const h = own?.h || b.h
  const others = editor.getCurrentPageShapes().filter((s) => s.id !== id && s.type !== 'frame').map((s) => editor.getShapePageBounds(s.id)).filter((r): r is NonNullable<typeof r> => !!r)
  const free = (x: number, y: number) => others.every((r) => x >= r.maxX || r.x >= x + w || y >= r.maxY || r.y >= y + h)
  const spots = [{ x: b.maxX + GAP, y: b.y }, { x: b.x, y: b.maxY + GAP }, { x: b.x, y: b.y - GAP - h }, { x: b.x - GAP - w, y: b.y }]
  return spots.find((p) => free(p.x, p.y)) ?? spots[0]
}

function place(editor: Editor, id: TLShapeId, args: Args, chat: string) {
  const shape = editor.getShape(id)!
  if (args.frame) {
    const frame = shapeOf(editor, args.frame)
    if (frame.type !== 'frame') throw new Error(`${frame.id} is not a frame`)
    editor.reparentShapes([id], frame.id)
    editor.updateShape({ id, type: shape.type, x: GAP, y: GAP })
  } else if (args.near) {
    const b = editor.getShapePageBounds(shapeOf(editor, args.near))!
    editor.updateShape({ id, type: shape.type, ...(args.near_fit ? nextToFree(editor, id, b) : { x: b.maxX + GAP, y: b.y }) })
  } else if (chat) {
    placeInChatFrame(editor, id, chat)
  }
}

async function toChat(editor: Editor, chat: string, holder: TLShapeId | undefined) {
  const result = await started(editor, holder)
  if (chat && result && 'ids' in result) placeInChatFrame(editor, holder!, chat)
  return result
}

function refUrls(editor: Editor, refs: unknown): string[] {
  if (!Array.isArray(refs)) return []
  return refs.map((r) => {
    if (typeof r === 'string' && /^(\/|https?:)/.test(r)) return r
    const src = fileSrc(editor, shapeOf(editor, r))
    if (!src) throw new Error(`${r} has no image`)
    return src
  })
}

const nativeRefKinds = { reference_images: 'image', reference_videos: 'video', reference_audios: 'audio' } as const

function nativeRefusal() {
  return new Error('The approved reference video request changed. Nothing was submitted.')
}

function nativeRefSource(editor: Editor, ref: string, kind: RefKind): string {
  if (ref.startsWith('shape:')) {
    const shape = shapeOf(editor, ref)
    if (shape.type !== (kind === 'audio' ? AUDIO : kind)) throw nativeRefusal()
    if (kind === 'audio') {
      const src = fileSrc(editor, shape)
      if (src) return src
    } else {
      const asset = mediaAsset(editor, shape)
      if (asset?.type === kind) return asset.props.src
    }
    throw nativeRefusal()
  }
  const url = new URL(ref, location.origin)
  const filename = url.searchParams.get('filename') || url.pathname.split('/').pop() || ''
  if (!filename || refKind(`/api/view?filename=${encodeURIComponent(filename)}`) !== kind) throw nativeRefusal()
  return ref
}

function nativeRefLocator(src: string): string {
  const url = new URL(src, location.origin)
  if (url.origin === location.origin && ['/api/view', '/view'].includes(url.pathname)
    && url.searchParams.get('filename')) return annotated(src)
  if (/^https?:\/\//i.test(src)) return src
  throw nativeRefusal()
}

function nativeVideoRun(editor: Editor, args: Args): NativeVideoRun | undefined {
  if (args._reference_video === undefined) return
  const approval = args._reference_video as NativeVideoApproval | null
  if (!approval || typeof approval.model !== 'string' || !approval.model
    || typeof approval.seal !== 'string' || !approval.seal
    || typeof approval.ratio !== 'string' || !/^[1-9]\d*:[1-9]\d*$/.test(approval.ratio)
    || !Number.isFinite(approval.duration) || approval.duration <= 0
    || (approval.resolution !== null && (typeof approval.resolution !== 'string' || !approval.resolution))
    || (approval.generate_audio !== null && typeof approval.generate_audio !== 'boolean')
    || !approval.references || !Array.isArray(approval.references.reference_videos)
    || !approval.references.reference_videos.length || args.first_frame || args.last_frame || args.motion_video
    || args.speech_audio || (Array.isArray(args.scenes) && args.scenes.length)) throw nativeRefusal()
  const sources: NativeVideoRun['sources'] = { reference_images: [], reference_videos: [], reference_audios: [] }
  const media: NativeVideoRun['media'] = { reference_images: [], reference_videos: [], reference_audios: [] }
  for (const field of NATIVE_VIDEO_REFERENCE_FIELDS) {
    const refs = approval.references[field]
    if (!Array.isArray(refs) || refs.some((ref) => typeof ref !== 'string' || !ref)) throw nativeRefusal()
    sources[field] = refs.map((ref, index) => {
      if (!/^loose:\d+$/.test(ref)) return nativeRefSource(editor, ref, nativeRefKinds[field])
      const source = approval.sources?.[field]?.[index]
      if (typeof source !== 'string' || !source) throw nativeRefusal()
      return source
    })
    media[field] = sources[field].map(nativeRefLocator)
  }
  return { approval, sources, media }
}

function editOf(editor: Editor, args: Args): Edit {
  if (!Array.isArray(args.clips) || !args.clips.length) throw new Error('clips: give at least one {id, start, end}')
  const clips = args.clips.map((c: Args) => {
    const src = fileSrc(editor, videoOf(editor, c.id))
    if (!src) throw new Error(`${c.id} has no video file`)
    const start = Number(c.start) || 0
    const end = Number(c.end)
    if (!(end > start)) throw new Error(`clip ${c.id}: end must be after start (seconds in the source video)`)
    return { src, start, end, speed: Number(c.speed) || 1, volume: c.volume == null ? 1 : Number(c.volume) }
  })
  const types: TransitionType[] = ['none', 'fade', 'black', 'white']
  const transitions = clips.slice(1).map((_, i) => {
    const tr = Array.isArray(args.transitions) ? args.transitions[i] : null
    if (tr && !types.includes(tr.type)) throw new Error(`transition type must be one of ${types.join(', ')}`)
    return { type: (tr?.type ?? 'none') as TransitionType, duration: Number(tr?.duration) || 0.5 }
  })
  let music: Edit['music'] = null
  if (args.music) {
    const shape = shapeOf(editor, args.music.id)
    if (shape.type !== AUDIO) throw new Error(`${shape.id} is a ${shape.type}, not an audio element`)
    const src = fileSrc(editor, shape)!
    music = { src, name: String((shape.props as { name?: string }).name ?? ''), start: Number(args.music.start) || 0, volume: args.music.volume == null ? 1 : Number(args.music.volume) }
  }
  const subtitles = (Array.isArray(args.captions) ? args.captions : []).map((c: Args, i: number) => ({
    id: `c${i}`, text: String(c.text), start: Number(c.start) || 0, end: Number(c.end), size: Number(c.size) || 56, color: String(c.color ?? '#FFFFFF'),
  }))
  return { clips, transitions, subtitles, music }
}

function sizeLockCandidates(args: Args): string[] {
  const raw = [...(Array.isArray(args.size_candidates) ? args.size_candidates : []), args.edit_model, args.model]
  const ids: string[] = []
  for (const item of raw) {
    const id = String(item ?? '').trim()
    if (id && !ids.includes(id)) ids.push(id)
  }
  return ids
}

async function startGenerator(editor: Editor, video: boolean, args: Args, onError: ErrorSink, chat: string) {
  const nativeVideo = video ? nativeVideoRun(editor, args) : undefined
  const approved = args._paid_handoff as { model?: string; token?: string; feature?: string; primary?: boolean; browser_approval?: boolean } | undefined
  const models = agentModels(video)
  const wantsRefs = !video && Array.isArray(args.refs) && args.refs.length > 0
  // #707: a size lock always audits the file. An id that is not on the reference product dropdown
  // goes through the preference gate and is not replaced by the feature default.
  // A dropdown model keeps the normal preference fallback, then the file is still audited.
  const listed = IMAGE_MODELS.map((m) => m.id)
  const candidates = !video && args.size_lock ? sizeLockCandidates(args) : []
  const offDropdown = candidates.some((id) => !listed.includes(id))
  let lockId = ''
  let model: ModelDef | undefined
  if (approved !== undefined) {
    const refuse = () => {
      const message = t(approved?.primary ? 'jobs.confirmPriceChanged' : 'wsErr.fallbackQuoteChanged')
      onError(message)
      return { ...agentError(message), kind: approved?.primary ? 'approvedQuoteChanged' : 'fallbackQuoteChanged',
        status: 'failed', submitted: false, fallback_blocked: true }
    }
    const edit = wantsRefs || !!args.base
    const modelId = edit ? args.edit_model : args.model
    const feature = edit ? 'image_edit' : 'text_to_image'
    if (video || !approved?.token || approved.model !== modelId || approved.feature !== feature) return refuse()
    const prefs = modelPrefsAtom.get()
    if (!approved.model || (!prefs.auto && !prefs.enabled.includes(approved.model))) return refuse()
    model = (edit ? FEATURE_MODELS.image_edit : models)?.find((row) => row.id === approved.model)
    if (!model) return refuse()
    if (args.size_lock) lockId = model.id
  } else if (nativeVideo) {
    const id = nativeVideo.approval.model
    model = modelOf(id) ?? { id, label: id, desc: '', files: [], cloud: true, video: true }
  } else if (offDropdown) {
    const gate = pickSizeModel(candidates, modelPrefsAtom.get(), listed)
    if (!gate.ok) throw new Error(SIZE_LOCK_REFUSED)
    lockId = gate.model
    const known = models.find((m) => m.id === lockId)
    model = known ?? { id: lockId, label: lockId, desc: '', files: [], cloud: true, lora: null, refs: 'qwen', control: 'wavespeed' }
  } else {
    // #133: an Auto pick the user disabled in model prefs falls back to the default (result.model says which ran)
    model = args.model ? models.find((m) => m.id === args.model) ?? (args.auto_model ? models[0] : undefined) : (wantsRefs && models.find((m) => m.refs)) || models[0]
    if (!video && args.size_lock && model) lockId = model.id
  }
  const gif = !video && String(args.output_format || '').toLowerCase() === 'gif'
  const svg = !video && !gif && String(args.output_format || '').toLowerCase() === 'svg'
  if (svg) {
    if (wantsRefs || args.base) throw new Error(t('wsErr.svgEdit'))
    if (Number(args.count || 1) !== 1) throw new Error(t('wsErr.svgCount'))
    const id = svgModelId(String(args.model || model?.id || ''))
    model = models.find((m) => m.id === id) ?? { id, label: id, desc: '', files: [], cloud: true, lora: null, refs: 'qwen', control: 'wavespeed' }
  }
  if (gif && gifHasStill(args)) throw new Error(GIF_STILL_REFUSAL)
  if (gif) {
    // #825: a GIF runs on 2.6-flare, which is also the image default.
    const id = gifModelId(String(args.model || model?.id || ''))
    model = models.find((m) => m.id === id) ?? { id, label: id, desc: '', files: [], cloud: true, lora: null, refs: 'qwen', control: 'wavespeed' }
  }
  if (!models.length && !gif && !svg && !nativeVideo) throw new Error(`no ${video ? 'video' : 'image'} models loaded yet (WaveSpeed model list unavailable); try again shortly`)
  if (!model) throw new Error(`unknown model ${JSON.stringify(args.model)}; valid ${video ? 'video' : 'image'} ids: ${models.map((m) => m.id).join(', ')} (default ${models[0].id})`)
  const modes = Array.isArray(args.ref_modes) ? args.ref_modes.map(String) : []
  const allowed = modesFor(model).map((m) => m.id)
  const bad = modes.find((m: string) => m && !allowed.includes(m))
  if (bad) throw new Error(`${model.label} has no ref mode ${JSON.stringify(bad)}; it supports ${allowed.join(', ') || 'none'}`)
  if (wantsRefs && !model.refs && !(model.control && args.refs.every((_: unknown, i: number) => modes[i]))) throw new Error(`${model.label} does not accept refs; use a model with accepts_refs from list_models, give every ref a structure ref_mode, or drop refs`)
  const ratios = video ? VIDEO_RATIOS : RATIOS
  const userRatio = !video && typeof args._strict_user_ratio_994 === 'string' ? args._strict_user_ratio_994 : ''
  if (!nativeVideo && args.ratio && !ratios.includes(args.ratio) && !(userRatio === args.ratio && /^\d+:\d+$/.test(userRatio))) throw new Error(`ratio must be one of ${ratios.join(', ')}`)
  // #707: skill pixels (1584x396 and other non-enum canvases) win over the 1:1 default.
  const px = (v: unknown) => { const n = Math.round(Number(v)); return Number.isFinite(n) && n > 0 ? n : 0 }
  const exactW = video ? 0 : px(args.width)
  const exactH = video ? 0 : px(args.height)
  const ratioArg = typeof args.ratio === 'string' && ratios.includes(args.ratio) ? args.ratio : ''
  const imageRatio = userRatio || ratioArg || (exactW && exactH ? nearestRatio(exactW / exactH, ratios) : '1:1')
  // #128: round the asked seconds up to the model's next allowed duration (capped at its longest) and say so
  const lengths = model.durations?.map(Number)
  const duration = nativeVideo?.approval.duration ?? fitDuration(args.duration, lengths)
  const notes = video ? { zh: durationNote(args.duration, duration, lengths, (k, ...a) => tl('zh', k, ...a)), en: durationNote(args.duration, duration, lengths, (k, ...a) => tl('en', k, ...a)) } : null
  const props = video
    ? {
        prompt: String(args.prompt),
        workflow: nativeVideo && !isVideo(model.id) ? AUTO_VIDEO : model.id,
        ratio: nativeVideo?.approval.ratio ?? args.ratio ?? ratios[0],
        duration,
        resolution: nativeVideo?.approval.resolution
          ?? videoResolution(args.resolution == null ? '' : String(args.resolution), model.resolutions, model.defaults?.resolution),
      }
    : { prompt: String(args.prompt), workflow: model.id, ratio: imageRatio, count: svg ? 1 : Math.min(4, Math.max(1, Number(args.count) || 1)), ...(exactW && exactH ? { resolution: 'custom' as const, cw: exactW, ch: exactH } : {}) }
  const media = nativeVideo ? NATIVE_VIDEO_REFERENCE_FIELDS.flatMap((field) => nativeVideo.sources[field])
    : video ? [...refUrls(editor, args.reference_images), ...refUrls(editor, args.reference_videos), ...refUrls(editor, args.reference_audios)] : []
  const motion = video && args.motion_video ? refUrls(editor, [args.motion_video])[0] : null
  const speech = video && args.speech_audio ? refUrls(editor, [args.speech_audio])[0] : null
  if ((motion || speech) && !args.first_frame) throw new Error(`${motion ? 'motion_video' : 'speech_audio'} needs first_frame: the image of the person`)
  const mode = motion ? 'motion' : speech ? 'lipsync' : media.length ? 'refs' : null
  const refs = nativeVideo ? media : !video ? refUrls(editor, args.refs)
    : mode === 'refs' ? capRefs(media) : refUrls(editor, args.first_frame ? [args.first_frame] : [])
  const meta = {
    quiet: true,
    ...(userRatio ? { userRatio } : {}),
    ...(mode ? { videoMode: mode } : {}),
    ...(motion ? { motion } : {}),
    ...(speech ? { speech } : {}),
    ...(refs.length ? { refs } : {}),
    ...(!video && modes.length ? { refModes: Object.fromEntries(refs.flatMap((src, i) => (modes[i] ? [[src, modes[i]]] : []))) } : {}),
    // #133 Auto: 2+ refs run on the multi-reference edit model the backend picked (edit_model)
    ...(!video && typeof args.edit_model === 'string' ? { featureModels: { image_edit: args.edit_model } } : {}),
    // A size lock that skipped a disabled candidate must edit with the model that is still allowed.
    ...(lockId && (wantsRefs || args.base) ? { featureModels: { image_edit: lockId } } : {}),
    ...(lockId ? { sizeLockModel: lockId } : {}),
    // P1 hotfix (#911): Sunburst pins lock ratio + long side, not exact pixels (set by the backend pin).
    ...(lockId && args.size_lock_mode === 'ratio' ? { sizeLockMode: 'ratio' } : {}),
    // A skill row that declares opaque output: the server flattens alpha and voids full-frame noise.
    ...(!video && args.opaque_output ? { opaqueOutput: true } : {}),
    // #708: a skill-pinned edit model's tier (e.g. pose-fission → nano-banana-pro/edit at 2k)
    ...(!video && typeof args.edit_resolution === 'string' ? { editResolution: args.edit_resolution } : {}),
    ...(!video && args.base ? { base: refUrls(editor, [args.base])[0], strength: Number(args.base_strength) || 60 } : {}),
    ...(video && !mode && args.last_frame ? { lastFrame: refUrls(editor, [args.last_frame])[0] } : {}),
    ...(notes?.en ? { durationAsked: Number(args.duration) } : {}),
    ...(gif ? { gif: { output_format: 'gif', frame_count: clampFrameCount(args.frame_count), frame_duration_ms: clampFrameMs(args.frame_duration_ms) } } : {}),
    ...(svg ? { svg: { output_format: 'svg' as const, n: 1 as const } } : {}),
    ...(gif && args.complexity ? { complexity: String(args.complexity) } : {}),
    // #825: Auto · short name + hover reason (from canvas choose / user pick)
    ...(args.model_choice && typeof args.model_choice === 'object' ? { modelChoice: args.model_choice } : args.auto_model ? { modelChoice: { model: model.id, auto: true, reason: { zh: '自动选择', en: 'Auto picked it' } } } : model ? { modelChoice: { model: model.id, auto: false, reason: { zh: '你指定了这个模型', en: 'you named this model' } } } : {}),
  }
  const id = createGenerator(editor, video, props, false)
  const exact = !video && exactW && exactH ? { w: exactW, h: exactH } : null
  editor.updateShape<GeneratorShape>({
    id, type: GENERATOR,
    ...(exact ? { props: { w: exact.w, h: exact.h, cw: exact.w, ch: exact.h, resolution: 'custom', ratio: imageRatio } } : {}),
    ...(nativeVideo?.approval.resolution ? { props: { resolution: nativeVideo.approval.resolution } } : {}),
    meta: exact ? { ...meta, pixelSize: [exact.w, exact.h] } : meta,
  })
  place(editor, id, args, chat)
  void generate(editor, editor.getShape<GeneratorShape>(id)!, onError, nativeVideo, approved ? { token: approved.token!, model, browserApproval: approved.browser_approval } : undefined)
  const outcome = await awaitSubmit(id)
  if (outcome === 'declined') return { ...COST_DECLINED }
  if (outcome === 'error') {
    const result = resultsAtom.get()[id]
    const err = result?.error
    if (approved?.primary && result?.pending) {
      return { status: 'unknown', possibly_billed: true, fallback_blocked: true, error: err }
    }
    if (approved?.primary && err === t('jobs.confirmPriceChanged')) {
      // A rejected pre-submit quote never started a job. Retire only this newly created holder.
      if (editor.getShape(id)) editor.deleteShape(id)
      return { ...agentError(err), status: 'failed', submitted: false, fallback_blocked: true, kind: 'approvedQuoteChanged' }
    }
    throw new Error(err ? agentErrorText(err) : 'generation submit failed')
  }
  let receipt: { task_id?: string } = {}
  if (nativeVideo) {
    const holder = editor.getShape(id)
    const promptId = holder && jobOf(holder)?.id
    if (!promptId?.startsWith(WS_ID) || promptId.length === WS_ID.length) throw new Error(t('jobs.resultPendingHint'))
    receipt = { task_id: promptId.slice(WS_ID.length) }
  }
  if (notes?.en) return { ids: [id], model: model.id, duration, ...receipt, duration_note: notes, note: `call wait_generation with these ids; the video is ${duration}s, not the ${args.duration}s asked: tell the user (duration_note, in their language)` }
  return { ids: [id], model: model.id, ...receipt, ...(video ? { duration } : {}), ...(exact ? { width: exact.w, height: exact.h } : {}), note: 'call wait_generation with these ids' }
}

async function started(editor: Editor, holder: TLShapeId | undefined, approvedModel?: string) {
  if (!holder) throw new Error('that shape has no source media to work on')
  const shape = editor.getShape(holder)!
  editor.updateShape({ id: holder, type: shape.type, meta: { ...shape.meta, quiet: true } })
  const outcome = await awaitSubmit(holder)
  if (outcome === 'declined') return { ...COST_DECLINED }
  if (outcome === 'error') {
    const result = resultsAtom.get()[holder]
    const err = result?.error
    if (approvedModel && result?.pending) return { status: 'unknown', possibly_billed: true, fallback_blocked: true, error: err }
    if (approvedModel && err === t('wsErr.fallbackQuoteChanged')) {
      return { status: 'failed', submitted: false, kind: 'fallbackQuoteChanged', error: err }
    }
    throw new Error(err ? agentErrorText(err) : 'generation submit failed')
  }
  return { ids: [holder], ...(approvedModel ? { model: approvedModel } : {}), note: 'call wait_generation with these ids' }
}

function shapesWithSrc(editor: Editor, srcs: string[]): TLShape[] {
  const all = editor.store.query.records('shape').get()
  return srcs.flatMap((src) => all.filter((shape) => fileSrc(editor, shape) === src))
}

function deliveredImageSize(editor: Editor, srcs: string[], shapes: TLShape[]) {
  const assets = shapes.map((shape) => mediaAsset(editor, shape))
  const first = assets[0]
  if (first?.type !== 'image') return undefined
  const { w, h } = first.props
  if (!(Number.isInteger(w) && Number.isInteger(h) && w > 0 && h > 0)) return undefined
  if (!assets.every((asset) => asset?.type === 'image' && !asset.meta.svgDownload && asset.props.w === w && asset.props.h === h)) return undefined
  const placedSources = new Set(assets.map((asset) => asset?.props.src))
  return srcs.every((src) => placedSources.has(src)) ? { width: w, height: h } : undefined
}

function waitResults(editor: Editor, ids: string[], timeout: number) {
  const unknown = new Set(ids.filter((id) => !resultsAtom.get()[id] && !editor.getShape(id as TLShapeId)))
  const settle = () => {
    const results = resultsAtom.get()
    return ids.map((id) => {
      const r = results[id]
      if (!r) return { id, status: unknown.has(id) ? 'unknown id' : 'running' }
      if (r.unavailableTaskId && r.error) return {
        id, status: 'delivery_unavailable', ...agentError(r.error), provider_task_id: r.unavailableTaskId,
        generation_succeeded: true, submitted: true, placed: false, delivered: 0, fallback_blocked: true,
      }
      // P1 #911: a delivered result is a success. A size note is info only; it never turns this into a failure.
      if (!r.error) {
        const shapes = shapesWithSrc(editor, r.srcs)
        const deliveredSize = deliveredImageSize(editor, r.srcs, shapes)
        return {
          id, status: 'done', placed: r.srcs.length > 0, generation_succeeded: r.srcs.length > 0, delivered: r.srcs.length,
          urls: r.srcs, shapes: shapes.map((shape) => shape.id),
          ...(deliveredSize ? { delivered_size: deliveredSize } : {}),
          ...(r.notice ? { size_info: r.notice, note: `${r.srcs.length} image(s) generated and placed on the canvas: report this as a success with the image delivered. size_info is a neutral note you may pass on as is.` } : {}),
        }
      }
      // Intentional cost-confirm cancel is not a failure (#127).
      if (/已取消该生成，未扣费|Cancelled this generation; nothing was charged|已取消：未确认费用|Cancelled: cost not confirmed/.test(r.error)) {
        return { id, status: 'declined', cancelled: true, error: r.error }
      }
      const flags = deliveryCharge(r.error)
      return { id, status: 'error', ...agentError(r.error), charged: flags.charged, refunded: flags.refunded }
    })
  }
  return new Promise<object>((resolve) => {
    let stop = () => { }
    let done = false
    const finish = () => {
      if (done) return
      done = true
      clearTimeout(timer)
      stop()
      const results = settle()
      resolve({ status: results.some((r) => r.status === 'running') ? 'running' : 'done', results })
    }
    const timer = setTimeout(finish, timeout * 1000)
    stop = react('wait generation', () => {
      if (settle().every((r) => r.status !== 'running')) queueMicrotask(finish)
    })
  })
}

const HANDLERS: Record<string, Handler> = {
  ...LAYOUT_HANDLERS,
  // list_models is answered by the backend (api/mcp_tools/canvas.py _list_models: paged, under the 4000-char cap);
  // the MCP tool never reaches the page, so there is no frontend handler (#95).
  generate_image: (editor, args, onError, chat) => startGenerator(editor, false, args, onError, chat),
  generate_video: (editor, args, onError, chat) => startGenerator(editor, true, args, onError, chat),
  edit_video: (editor, args, onError) => {
    const edit = editOf(editor, args)
    return started(editor, actions.editVideo(editor, videoOf(editor, args.clips[0].id), edit, onError))
  },
  edit_image: (editor, args, onError) => started(editor, actions.quickEdit(editor, imageOf(editor, args.id), String(args.prompt), onError)),
  animate_image: (editor, args, onError) => started(editor, actions.animate(editor, imageOf(editor, args.id), String(args.prompt), onError, args.loop !== false)),
  upscale_image: (editor, args, onError) => {
    const factor = args.factor === 4 ? 4 : 2
    const shape = imageOf(editor, args.id)
    return started(editor, args.creative ? actions.creativeUpscale(editor, shape, factor, String(args.style ?? ''), 0.3, onError) : actions.upscale(editor, shape, factor, onError))
  },
  remove_background: (editor, args, onError) => started(editor, actions.cutout(editor, imageOf(editor, args.id), onError)),
  expand_image: (editor, args, onError) => started(editor, actions.expand(editor, imageOf(editor, args.id),
    { l: Number(args.left) || 0, t: Number(args.top) || 0, r: Number(args.right) || 0, b: Number(args.bottom) || 0 }, String(args.prompt ?? ''), onError)),
  split_layers: (editor, args, onError) => started(editor, actions.splitLayers(editor, imageOf(editor, args.id), Number(args.layers) || 4, String(args.prompt ?? ''), onError)),
  change_angle: (editor, args, onError) => started(editor, actions.angles(editor, imageOf(editor, args.id), Number(args.horizontal) || 0, Number(args.vertical) || 0, Number(args.zoom ?? 5), onError)),
  replace_text: (editor, args, onError) => started(editor, actions.editText(editor, imageOf(editor, args.id), [[String(args.from), String(args.to)]], onError)),
  edit_region: (editor, args, onError) => {
    const seal = args._paid_handoff as { token?: string; model?: string; feature?: string; region?: boolean } | undefined
    let approved: { token: string; model: string } | undefined
    if (seal !== undefined) {
      const prefs = modelPrefsAtom.get()
      const model = seal?.model
      if (!seal?.token || !model || seal.feature !== 'image_edit' || !seal.region
        || model !== (args.edit_model || args.model) || (!prefs.auto && !prefs.enabled.includes(model))
        || !FEATURE_MODELS.image_edit?.some((entry) => entry.id === model)) {
        return { status: 'failed', submitted: false, kind: 'fallbackQuoteChanged', error: t('wsErr.fallbackQuoteChanged') }
      }
      approved = { token: seal.token, model }
    }
    return started(editor, actions.editRegion(editor, imageOf(editor, args.id), regionOf(args), String(args.prompt), onError, approved), approved?.model)
  },
  erase_region: (editor, args, onError) => started(editor, actions.eraseRegion(editor, imageOf(editor, args.id), regionOf(args), onError)),
  move_object: (editor, args, onError) => {
    if (!args.object && (args.x == null || args.y == null)) throw new Error('give object (what to move) or x/y (a point on it, image pixels)')
    const target = args.object ? { text: String(args.object) } : { x: Number(args.x), y: Number(args.y) }
    return started(editor, actions.moveTarget(editor, imageOf(editor, args.id), target, Number(args.dx) || 0, Number(args.dy) || 0, onError))
  },
  style_transfer: (editor, args, onError) => started(editor, actions.styleTransfer(editor, imageOf(editor, args.id), String(args.style ?? ''), args.ref ? refUrls(editor, [args.ref])[0] : null, onError)),
  vectorize_image: async (editor, args) => ({ id: await vectorize(editor, imageOf(editor, args.id)) }),
  extend_video: (editor, args, onError) => started(editor, actions.extendVideo(editor, videoOf(editor, args.id), String(args.prompt), fitDuration(args.duration), onError)),
  upscale_video: (editor, args, onError) => {
    const long = (VIDEO_TARGETS.find(([label]) => label === args.target) ?? VIDEO_TARGETS[0])[1]
    return started(editor, actions.upscaleVideo(editor, videoOf(editor, args.id), long, onError))
  },
  remove_video_background: (editor, args, onError) => started(editor, actions.cutoutVideo(editor, videoOf(editor, args.id), onError)),
  generate_music: (editor, args, onError, chat) => {
    const model = args.model ? musicModels().find((m) => m.id === args.model) : musicModels()[0]
    if (!model) throw new Error(`unknown music model ${JSON.stringify(args.model)} — see list_models`)
    const missing = musicMissing({ prompt: String(args.prompt ?? ''), lyrics: String(args.lyrics ?? '') })
    if (missing) throw new Error(missing === 'prompt' ? 'prompt (music style) is required' : 'lyrics are required')
    return toChat(editor, chat, generateAudio(editor, {
      kind: 'music', model: model.id, prompt: String(args.prompt).trim(), lyrics: String(args.lyrics ?? ''), seconds: clampMusicSeconds(model.id, Math.max(1, Number(args.duration) || 30)), ...(args.seed != null && Number.isFinite(Number(args.seed)) ? { seed: Number(args.seed) } : {}),
      ...(args.bpm ? { bpm: Number(args.bpm) } : {}), ...(args.language ? { language: String(args.language) } : {}), ...(args.key ? { key: String(args.key) } : {}),
    }, onError, true))
  },
  generate_sound_effect: (editor, args, onError, chat) => toChat(editor, chat, generateAudio(editor, { kind: 'sfx', prompt: String(args.prompt), seconds: Math.min(AUDIO_MAX_SECONDS, Math.max(1, Number(args.duration) || 8)) }, onError, true)),
  text_to_speech: (editor, args, onError, chat) => {
    if (args.reference) {
      const shape = shapeOf(editor, args.reference)
      if (shape.type !== AUDIO) throw new Error(`${shape.id} is not an audio shape`)
      return toChat(editor, chat, generateAudio(editor, { kind: 'clone', text: String(args.text), reference: fileSrc(editor, shape)! }, onError, true))
    }
    if (args.voice && !voices().includes(args.voice)) throw new Error(`voice must be one of ${voices().join(', ')}`)
    return toChat(editor, chat, generateAudio(editor, { kind: 'speech', text: String(args.text), voice: args.voice ?? voices()[0] }, onError, true))
  },
  edit_elements: (editor, args, onError) => started(editor, editElements(editor, imageOf(editor, args.id), onError)),
  create_mockup: (editor, args, onError) => started(editor, createMockup(editor, imageOf(editor, args.id), onError)),
  place_design: async (editor, args) => {
    const shape = shapeOf(editor, args.id)
    if (shape.type !== MOCKUP) throw new Error(`${shape.id} is not a mockup — make one with create_mockup`)
    const p = (shape as MockupShape).props
    const num = (v: unknown, fallback: number) => (v == null ? fallback : Number(v))
    editor.updateShape<MockupShape>({
      id: shape.id as MockupShape['id'], type: MOCKUP,
      props: {
        ...(args.design ? { design: refUrls(editor, [args.design])[0] } : {}),
        x: num(args.x, p.x), y: num(args.y, p.y), scale: num(args.scale, p.scale),
        rotation: (num(args.rotation, (p.rotation * 180) / Math.PI) * Math.PI) / 180, warp: num(args.warp, p.warp),
      },
    })
    return args.bake ? { image: await bakeToImage(editor, editor.getShape<MockupShape>(shape.id as MockupShape['id'])!) } : { updated: shape.id }
  },
  // youtube-channel-banner 精确排版: the server composed the 2560×1440 final (compose_banner_text); place it.
  place_banner: async (editor, args, _onError, chat) => {
    const ref = args.image as ImageRef | undefined
    if (!ref?.filename) throw new Error('image is required')
    const media = await toMedia(ref, 'image')
    const near = typeof args.near === 'string' && args.near ? editor.getShape(args.near as TLShapeId) : undefined
    const b = near ? editor.getShapePageBounds(near) : undefined
    const id = placeMedia(editor, media, String(args.name ?? 'YouTube banner'), b ? b.maxX + GAP : 0, b ? b.y : 0, b ? b.w : media.w / 2)
    if (chat) placeInChatFrame(editor, id, chat)
    editor.select(id)
    return { id, url: media.src, pixels: `${media.w}x${media.h}` }
  },
  image_to_3d: (editor, args, onError) => started(editor, Array.isArray(args.views) && args.views.length
    ? viewsTo3d(editor, args.views.map((v: unknown) => imageOf(editor, v)), onError)
    : imageTo3d(editor, imageOf(editor, args.id), onError, args.model === 'pixal3d' ? 'pixal3d' : args.model === 'custom' ? CUSTOM_MODEL3D : 'trellis2')),
  custom_workflow: (_editor, args) => customWorkflowCommand(args),
  wait_generation: (editor, args) => waitResults(editor, (args.ids ?? []).map(String), Number(args.timeout_s) || 60),
}

export function registerCommandBus(editor: Editor, project: string, isStale: () => boolean, onError: ErrorSink) {
  const commandError = (e: unknown) => e instanceof CropPreviewError || e instanceof ArtboardReviewError ? e.message : errorText(e)
  const announce = () => api('/comfyart/mcp_page', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ client_id: CLIENT_ID, project }) }).catch((e) => onError(errorText(e)))
  void announce()
  // Same generate_image handler the agent command bus calls. Tests use it to drive auto args
  // through startGenerator; it is not a second model picker.
  try {
    if (globalThis.localStorage?.getItem('comfyart.e2e') === '1') {
      const hook = globalThis as { __comfyartE2E?: unknown }
      hook.__comfyartE2E = {
        listed: () => IMAGE_MODELS.map((m) => m.id),
        setPrefs: (prefs: { auto: boolean; enabled: string[] }) => modelPrefsAtom.set(prefs),
        command: async (action: string, args: Args) => {
          const handler = HANDLERS[action]
          if (!handler) return { ok: false, error: `unknown command ${action}` }
          try {
            return { ok: true, result: await handler(editor, args ?? {}, onError, '') }
          } catch (e) {
            return { ok: false, error: commandError(e) }
          }
        },
      }
    }
  } catch { /* storage unavailable */ }
  const stops = [
    onReconnect(() => void announce()),
    onComfyEvent('comfyart-mcp-command', (msg: { id: string; action: string; project: string; chat?: string; args: Args }) => {
      if (msg.project !== project || isStale()) return
      const handler = HANDLERS[msg.action]
      const reply = (body: object) => api('/comfyart/mcp_command_result', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ command_id: msg.id, ...body }) })
        .catch((e) => onError(errorText(e)))
      if (!handler) return void reply({ ok: false, error: `unknown command ${msg.action}` })
      editor.markHistoryStoppingPoint(`agent:${msg.action}`)
      Promise.resolve()
        .then(() => {
          // #235: depth stays up until the handler promise settles, so startJob can snapshot the plan bypass
          pushAgentCommand()
          // generate_image/video pick their model from list_models themselves; other tools pass it to the cloud job
          setPendingModel(msg.action === 'generate_image' || msg.action === 'generate_video' ? undefined : msg.args?.model)
          try { return handler(editor, msg.args ?? {}, onError, msg.chat ?? '') } finally { setPendingModel(undefined) }
        })
        .then((result) => reply({ ok: true, result }), (e) => reply({ ok: false, error: commandError(e) }))
        .finally(() => popAgentCommand())
    }),
  ]
  return () => stops.forEach((stop) => stop())
}
