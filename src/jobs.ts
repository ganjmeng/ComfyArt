import { AssetRecordType, atom, createShapeId, isShapeId, type Editor, type TLParentId, type JsonValue, type TLAssetId, type TLImageAsset, type TLShape, type TLShapeId, type TLVideoAsset } from 'tldraw'

import { ApprovedModelChanged, ApprovedPriceChanged, cancelPrompt, CostDeclined, NeedKeyError, UncertainResultError, WaveSpeedHistoryError, mediaMeta, planBypassNow, promptHistory, queuePrompt, refKind, viewUrl, waitForImages, type ImageRef } from './comfy'
import { placedFile } from './gifFile'
import { svgAsset } from './svgFile'
import { GENERATOR, type GeneratorShape } from './shapes/GeneratorShape'
import type { Built } from './workflows'
import { t } from './i18n'
import { uiCredits } from './usd'
import { takePendingModel, withModel } from './wavespeed'
import { lockedDeliveryNotice } from './sizeLockPref'
import { mapUnknownError, OWN_ERROR_ALLOWLIST } from './wsErrors'
import en from './locales/en.json'
import zh from './locales/zh.json'

export type MediaKind = 'image' | 'video' | 'audio' | 'model'

export interface Job {
  id: string
  node: string
  name: string
  kind: MediaKind
  placer?: string
  extra?: Record<string, unknown>
  partial?: string[]
  stopping?: boolean
  /** Quoted USD stashed by stopJob for the 「已停止」 fee line. */
  stoppedCharged?: number
  /** Refresh recovery: querying while authority is unknown; running once the task is confirmed live. */
  phase?: 'querying' | 'running'
  /** Result could not be confirmed — keep card, no retry, no fail-red. */
  uncertain?: boolean
}

export interface Media { ref: ImageRef; src: string; w: number; h: number; kind: MediaKind }
export type ErrorSink = (msg: string) => void
const rawText = (e: unknown) => (e instanceof Error ? e.message : String(e))

/** #721: keys whose locale values are already safe to show on the card (pass through when already mapped). */
const FRIENDLY_KEY = /^(wsErr|jobs|err|llm|wsKey)\./
const FRIENDLY_PATTERNS: RegExp[] = (() => {
  const out: RegExp[] = []
  for (const loc of [zh as Record<string, string>, en as Record<string, string>]) {
    for (const [k, v] of Object.entries(loc)) {
      if (!FRIENDLY_KEY.test(k) || typeof v !== 'string' || !v) continue
      const esc = v.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\\\{\d+\\\}/g, '.*')
      out.push(new RegExp(`^${esc}$`))
    }
  }
  return out
})()
const isFriendlyCopy = (msg: string) => FRIENDLY_PATTERNS.some((re) => re.test(msg))

// WaveSpeed backend errors arrive in English; show them in the UI language.
// #721: unrecognized / raw dumps → wsErr.generic; own allowlist + already-mapped i18n pass through.
export function localizeError(msg: string): string {
  if (/\(401\)|rejected the API key/.test(msg)) return t('jobs.wsKeyInvalid')
  if (/Please upload a voice sample first/.test(msg)) return t('jobs.needVoiceSample')
  if (/WaveSpeed task finished without (output|text)/.test(msg)) return t('jobs.wsNoOutput')
  if (/Select or describe the object to segment first/.test(msg)) return t('jobs.needSegTarget')
  if (/No segmentable objects found/.test(msg)) return t('jobs.segNone')
  if (/Only classes with the same color as the background/.test(msg)) return t('jobs.segAllBlack')
  const stoppedCharged = /WaveSpeed task stopped, may have been charged about \(quoted price\) \$([\d.]+)/.exec(msg)
  if (stoppedCharged) return t('jobs.stoppedCharged', String(uiCredits(Number(stoppedCharged[1]))))
  if (/^WaveSpeed task stopped$/.test(msg)) return t('jobs.stopped')
  const charged = /WaveSpeed task timed out, may have been charged about \(quoted price\) \$([\d.]+)/.exec(msg)
  if (charged) return t('jobs.wsTimeoutCharged', charged[1])
  const timeout = /WaveSpeed task timed out after (\d+)s/.exec(msg)
  if (timeout) return t('jobs.wsTimeout', timeout[1])
  // #721: no longer embed the upstream raw text in jobs.wsFailed — fixed wsErr.failed copy
  if (/^WaveSpeed task (?:failed: .*|finished without output)$/s.test(msg)) return t('wsErr.failed')
  if (OWN_ERROR_ALLOWLIST.has(msg)) return msg
  if (isFriendlyCopy(msg)) return msg
  return mapUnknownError(msg)
}
export const errorText = (e: unknown) => {
  if (e instanceof WaveSpeedHistoryError) return e.message
  // CostDeclined / NeedKeyError / UncertainResultError already carry localized copy
  if (e && typeof e === 'object' && 'name' in e && ((e as { name?: string }).name === 'CostDeclined' || (e as { name?: string }).name === 'NeedKeyError' || (e as { name?: string }).name === 'UncertainResultError')) {
    return rawText(e)
  }
  return localizeError(rawText(e))
}
export type Placer = (editor: Editor, holder: TLShape, media: Media[], job: Job, onError: ErrorSink) => Promise<void>

export const GAP = 40
const active = new Set<string>()
const settled = new Set<string>()
/** Reject waiters when the user stops a job that WaveSpeed cannot truly cancel mid-flight. */
const dropped = new Map<string, (err: Error) => void>()
/** R09: once a job reaches a terminal outcome, ignore late poll responses. */
const terminals = new Map<string, { kind: 'ok' | 'error'; seq: number }>()
let responseSeq = 0
/** Ordered log of refresh/query outcomes for late-response audits (R09). */
export const jobResponseLog: { jobId: string; kind: string; seq: number; at: number }[] = []
function logJobResponse(jobId: string, kind: string) {
  const seq = ++responseSeq
  jobResponseLog.push({ jobId, kind, seq, at: Date.now() })
  return seq
}
const placers: Record<string, Placer> = {}

/** Identity of a media shape inserted for this job by its placer. */
export interface PlacedOutput {
  shapeId: TLShapeId
  assetId: TLAssetId
  kind: 'image' | 'video'
  src: string
}

export interface JobResult {
  srcs: string[]
  placedOutputs?: PlacedOutput[]
  placedTaskId?: string
  error?: string
  pending?: boolean
  /** P1 #911: zh/en size notice for a delivered image */
  notice?: string
}
export const resultsAtom = atom<Record<string, JobResult>>('job results', {})
// #282/#408: e2e tip shoots set the card banner without a live waiter
if (typeof window !== 'undefined') (window as unknown as { __caResultsAtom?: typeof resultsAtom }).__caResultsAtom = resultsAtom

/** Resolves when queuePrompt has passed (or the user declined) the cost confirm. #127 */
type SubmitOutcome = { taskId: string } | 'declined' | 'model_changed' | 'price_changed' | 'error'
const submitGates = new Map<string, { promise: Promise<SubmitOutcome>; resolve: (v: SubmitOutcome) => void }>()

function openSubmitGate(holderId: string): Promise<SubmitOutcome> {
  let resolve!: (v: SubmitOutcome) => void
  const promise = new Promise<SubmitOutcome>((r) => { resolve = r })
  submitGates.set(holderId, { promise, resolve })
  return promise
}

function settleSubmitGate(holderId: string, outcome: SubmitOutcome) {
  const gate = submitGates.get(holderId)
  if (!gate) return
  gate.resolve(outcome)
  submitGates.delete(holderId)
}

/** Await cost-confirm for a holder started by startJob. Null if no gate (already settled / unknown). */
export function whenSubmitted(holderId: string): Promise<SubmitOutcome> | null {
  return submitGates.get(holderId)?.promise ?? null
}

function report(holderId: TLShapeId, result: JobResult) {
  resultsAtom.update((r) => ({ ...r, [holderId]: result }))
  // #386: canvas-review listens for successful placements (srcs) as "出图完成"
  if (result.srcs.length) for (const cb of imagePlacedListeners) cb(holderId, result)
}

/** #386: subscribe to successful image/video placements (generation done). */
type ImagePlacedFn = (holderId: TLShapeId, result: JobResult) => void
const imagePlacedListeners = new Set<ImagePlacedFn>()
export function onImagePlaced(cb: ImagePlacedFn): () => void {
  imagePlacedListeners.add(cb)
  return () => { imagePlacedListeners.delete(cb) }
}

export function registerPlacer(name: string, placer: Placer) {
  placers[name] = placer
}

export type MediaAsset = (TLImageAsset | TLVideoAsset) & { props: { src: string } }

export function mediaAsset(editor: Editor, shape: TLShape | undefined): MediaAsset | null {
  const assetId = (shape?.props as { assetId?: TLAssetId | null } | undefined)?.assetId
  const asset = assetId ? editor.getAsset(assetId) : undefined
  return (asset?.type === 'image' || asset?.type === 'video') && asset.props.src ? asset as MediaAsset : null
}

function readPlacedOutput(editor: Editor, shapeId: TLShapeId): PlacedOutput | null {
  const shape = editor.getShape(shapeId)
  const asset = mediaAsset(editor, shape)
  if (!asset || shape?.type !== asset.type) return null
  return { shapeId, assetId: asset.id, kind: asset.type, src: asset.props.src }
}

export function isCurrentPlacedOutput(editor: Editor, output: PlacedOutput): boolean {
  const current = readPlacedOutput(editor, output.shapeId)
  return current !== null && current.assetId === output.assetId && current.kind === output.kind && current.src === output.src
}

export function fileSrc(editor: Editor, shape: TLShape | undefined): string | null {
  const src = mediaAsset(editor, shape)?.props.src ?? (shape?.props as { src?: unknown } | undefined)?.src
  return typeof src === 'string' && src ? src : null
}

export function jobOf(shape: TLShape): Job | null {
  return (shape.meta?.job as Job | undefined) ?? null
}

export async function toMedia(ref: ImageRef, kind: MediaKind): Promise<Media> {
  const svg = svgAsset(ref)
  const src = svg ? svg.displaySrc : viewUrl(ref)
  if (kind === 'image' && !svg && refKind(viewUrl(ref)) === 'video') kind = 'video' // cloud animations are MP4, not animated WebP
  if (kind === 'audio' || kind === 'model') return { ref, src, w: 0, h: 0, kind }
  const { w, h } = ref.metadata?.width && ref.metadata?.height && kind === 'image'
    ? { w: ref.metadata.width, h: ref.metadata.height }
    : await mediaMeta(src, kind)
  return { ref, src, w, h, kind }
}

export function placeMedia(editor: Editor, m: Media, name: string, x: number, y: number, w: number, parentId?: TLShape['parentId']): TLShapeId {
  const assetId = AssetRecordType.createId()
  const file = placedFile(m.ref.filename, name, m.kind === 'video')
  const svg = svgAsset(m.ref)
  editor.createAssets([{
    id: assetId,
    typeName: 'asset',
    type: m.kind,
    props: {
      name: svg ? svg.downloadName : file.name,
      src: m.src,
      w: m.w, h: m.h,
      mimeType: svg ? 'image/png' : file.mimeType,
      isAnimated: svg ? false : file.isAnimated,
    },
    meta: svg ? { svgDownload: svg.downloadUrl, svgName: svg.downloadName, svgState: svg.state, svgMessage: svg.message, inlineSvg: false } : {},
  } as any])
  const id = createShapeId()
  editor.createShape({ id, type: m.kind, x, y, ...(parentId ? { parentId } : {}), props: { assetId, w, h: w * m.h / m.w } } as any)
  return id
}

export interface GenInfo {
  tool: string
  /** #825: Auto · model pill payload (survives refresh on the result shape). */
  modelChoice?: import('./autoPill').ModelChoice
  prompt?: string
  ratio?: string
  resolution?: string
  duration?: number
  workflow?: string
  refs?: string[]
  seed?: number
  settings?: Pick<GeneratorShape['props'], 'count' | 'quality' | 'style' | 'transparent' | 'cw' | 'ch'>
  inputs?: Record<string, JsonValue>
}

const GEN_INPUTS = ['refs', 'base', 'strength', 'colors', 'refModes', 'refStrengths', 'refControls', 'lastFrame', 'scenes', 'videoMode', 'motion', 'speech', 'negative', 'seed', 'loras', 'runOn']

function infoOf(holder: TLShape, job: Job): GenInfo {
  if (holder.type !== GENERATOR) return { tool: job.name }
  const p = (holder as GeneratorShape).props
  const scenes = holder.meta.scenes as { prompt: string }[] | null | undefined
  const prompt = p.prompt || scenes?.map((s) => s.prompt).join(' / ')
  if (!prompt) return { tool: job.name }
  const refs = holder.meta.refs as string[] | undefined
  const inputs = Object.fromEntries(GEN_INPUTS.filter((k) => holder.meta[k] != null).map((k) => [k, holder.meta[k]!]))
  const modelChoice = holder.meta.modelChoice as import('./autoPill').ModelChoice | undefined
  return {
    tool: t('common.generate'), prompt, ratio: p.ratio, resolution: p.resolution, duration: p.duration, workflow: p.workflow,
    ...(typeof job.extra?.seed === 'number' ? { seed: job.extra.seed } : {}),
    ...(refs?.length ? { refs } : {}),
    ...(modelChoice ? { modelChoice } : {}),
    settings: { count: p.count, quality: p.quality, style: p.style, transparent: p.transparent, cw: p.cw, ch: p.ch },
    inputs,
  }
}

export function rowSpots(editor: Editor, holder: TLShape, sizes: [number, number][], from: [number, number]) {
  return sizes.map(([w, h]) => {
    const [x, y] = freeSpot(editor, w, h, from, holder.parentId)
    from = [x + w + GAP, y]
    return isShapeId(holder.parentId) ? editor.getPointInShapeSpace(holder.parentId, { x, y }) : { x, y }
  })
}

function defaultPlacer(editor: Editor, holder: TLShape, media: Media[], job: Job): PlacedOutput[] {
  const w = (holder.props as { w: number }).w
  const gen = infoOf(holder, job)
  const b = editor.getShapePageBounds(holder)!
  const ids: TLShapeId[] = []
  editor.run(() => {
    editor.deleteShape(holder.id)
    rowSpots(editor, holder, media.map((m) => [w, w * m.h / m.w]), [b.minX, b.minY]).forEach((p, i) => {
      const id = placeMedia(editor, media[i], job.name, p.x, p.y, w, holder.parentId)
      editor.updateShape({ id, type: editor.getShape(id)!.type, meta: { gen: gen as any } })
      ids.push(id)
    })
  }, { history: 'ignore' })
  const outputs = ids.flatMap((id) => {
    const output = readPlacedOutput(editor, id)
    return output ? [output] : []
  })
  selectResults(editor, holder, ids)
  return outputs
}

export function selectResults(editor: Editor, holder: TLShape, ids: TLShapeId[]) {
  if (!ids.length) return
  // #322 Agent (quiet): follow the latest result once. Manual gen (#307): select only — no zoom.
  if (holder.meta.quiet) {
    editor.select(ids[ids.length - 1]!)
    followResultViewport(editor)
    return
  }
  editor.select(...ids)
}

/** #322: one-shot viewport follow after Agent place; skip mid-pan/pinch so we don't yank the camera. */
export function followResultViewport(editor: Editor) {
  if (editor.getCameraState() !== 'idle' || editor.inputs.getIsPanning() || editor.inputs.isPinching) return
  editor.zoomToSelection({ animation: { duration: 200 } })
}

async function keepPartial(editor: Editor, holder: TLShape, job: Job): Promise<number> {
  if (!job.partial) return 0
  const outputs = (await promptHistory(job.id))?.outputs ?? {}
  const refs: ImageRef[] = job.partial.flatMap((node) => outputs[node]?.images ?? [])
  const media = await Promise.all(refs.map((r) => toMedia(r, 'video')))
  const w = (holder.props as { w: number }).w
  const b = editor.getShapePageBounds(holder)!
  editor.run(() => {
    rowSpots(editor, holder, media.map((m) => [w, w * m.h / m.w]), [b.maxX + GAP, b.minY]).forEach((p, i) => placeMedia(editor, media[i], job.name, p.x, p.y, w, holder.parentId))
  }, { history: 'ignore' })
  return media.length
}

function markJobPhase(editor: Editor, holderId: TLShapeId, phase: 'querying' | 'running') {
  const holder = editor.getShape(holderId)
  const cur = holder ? jobOf(holder) : null
  if (!holder || !cur || cur.phase === phase) return
  editor.updateShape({ id: holderId, type: holder.type, meta: { ...holder.meta, job: { ...cur, phase } as any } })
}

function sizeNoticeCopy(sized: { got: { width: number; height: number } | null }): string {
  if (!sized.got) return t('jobs.sizeNoticeUnread')
  return t('jobs.sizeNotice', String(sized.got.width), String(sized.got.height))
}

async function finish(editor: Editor, holderId: TLShapeId, job: Job, onError: ErrorSink) {
  if (!job.id) return
  if (active.has(job.id)) return
  active.add(job.id)
  try {
    const refs = await Promise.race([
      waitForImages(job.id, job.node, (status) => markJobPhase(editor, holderId, status)),
      new Promise<never>((_, reject) => dropped.set(job.id, reject)),
    ])
    const seq = logJobResponse(job.id, 'ok')
    // R09: never let a late success/error overwrite an earlier terminal outcome.
    const prior = terminals.get(job.id)
    if (prior) {
      logJobResponse(job.id, `ignore-ok-after-${prior.kind}`)
      return
    }
    terminals.set(job.id, { kind: 'ok', seq })
    settled.add(job.id)
    const media = await Promise.all(refs.map((r) => toMedia(r, refKind(viewUrl(r)) === 'video' ? 'video' : job.kind)))
    const holder = editor.getShape(holderId)
    if (!holder) return
    // #707 + P1 hotfix (#911): a size-locked file is checked, but it is already charged, so it is
    // ALWAYS placed as returned (no resize, no crop). A failed check is logged and shown as a notice.
    const sized = lockedDeliveryNotice(holder.meta, media)
    const customPlacer = placers[job.placer ?? '']
    let placedOutputs: PlacedOutput[] | undefined
    if (customPlacer) await customPlacer(editor, holder, media, job, onError)
    else placedOutputs = defaultPlacer(editor, holder, media, job)
    // Neutral copy in the UI language only; the image is delivered, so this is info, not a failure.
    const notice = sized ? sizeNoticeCopy(sized) : ''
    if (sized) {
      console.warn('[size-lock] charged job %s delivered despite size check (%s): want %o got %o', job.id, sized.mode, sized.want, sized.got)
    }
    // Notice rides on the result (resultsAtom). The UI layer shows the info toast; jobs.ts stays UI-free.
    report(holderId, {
      srcs: media.map((m) => m.src),
      ...(placedOutputs ? { placedOutputs, placedTaskId: job.id } : {}),
      ...(notice ? { notice } : {}),
    })
  } catch (e) {
    const seq = logJobResponse(job.id, 'error')
    const prior = terminals.get(job.id)
    if (prior?.kind === 'ok') {
      // Late error/running response after success: keep the terminal success.
      logJobResponse(job.id, 'ignore-error-after-ok')
      return
    }
    if (prior?.kind === 'error') {
      logJobResponse(job.id, 'ignore-duplicate-error')
      return
    }
    const holder = editor.getShape(holderId)
    const live = holder ? jobOf(holder) : null
    const stopped = !!(live?.stopping || job.stopping)
    const uncertain = e instanceof UncertainResultError || (e as { name?: string })?.name === 'UncertainResultError'
    if (uncertain && !stopped) {
      // R05/R10: keep pending — do not mark hard terminal fail / fail-red toast.
      logJobResponse(job.id, 'uncertain')
      if (holder) {
        const cur = jobOf(holder) ?? job
        editor.updateShape({
          id: holderId,
          type: holder.type,
          meta: { ...holder.meta, job: { ...cur, phase: undefined, uncertain: true, stopping: false } as any },
        })
      }
      report(holderId, {
        srcs: [],
        error: `${t('jobs.resultPendingShort')}\n${t('jobs.resultPendingHint')}`,
        pending: true,
      })
      return
    }
    terminals.set(job.id, { kind: 'error', seq })
    const kept = holder ? await keepPartial(editor, holder, job).catch(() => 0) : 0
    // User stop: prefer fee line from cancel (stoppedCharged / reject message); else 「已停止」.
    let msg: string
    if (stopped) {
      const charged = typeof live?.stoppedCharged === 'number' ? live.stoppedCharged
        : typeof job.stoppedCharged === 'number' ? job.stoppedCharged : undefined
      if (typeof charged === 'number') msg = t('jobs.stoppedCharged', String(uiCredits(charged)))
      else {
        const localized = errorText(e)
        msg = localized === t('jobs.stopped') || localized.startsWith(t('jobs.stopped')) ? localized : t('jobs.stopped')
      }
    } else {
      msg = errorText(e)
    }
    if (kept) msg += ` ${t('jobs.partialKept', kept)}`
    // #307: abort/stop must not leave an empty content frame — drop temp/quiet posters;
    // keep compose cards (prompt) with clear error copy, or last partial results.
    const interrupted = stopped || /interrupt/i.test(msg) || msg === t('jobs.interrupted') || msg === t('jobs.stopped') || msg.startsWith(t('jobs.stopped'))
    const composePrompt = holder?.type === GENERATOR && !!(holder as GeneratorShape).props.prompt?.trim()
    if (holder && kept === 0 && (holder.meta.temp || holder.meta.quiet || (interrupted && !composePrompt))) {
      editor.deleteShape(holderId)
    } else if (holder) {
      editor.updateShape({ id: holderId, type: holder.type, meta: { ...holder.meta, job: null, quiet: false } })
    }
    report(holderId, { srcs: [], error: msg })
    // User-initiated stop: card banner is enough; no stacked toast.
    if (holder && !stopped) onError(msg)
  } finally {
    active.delete(job.id)
    settled.delete(job.id)
    dropped.delete(job.id)
  }
}

/** #408: stop a running generator card — cancel WaveSpeed tracking and settle the waiter. */
export async function stopJob(editor: Editor, holderId: TLShapeId) {
  const holder = editor.getShape(holderId)
  const job = holder && jobOf(holder)
  if (!job || job.stopping) return
  const mark = (patch: Partial<Job>) => {
    const h = editor.getShape(holderId)
    if (!h) return
    const cur = jobOf(h) ?? job
    editor.updateShape({ id: holderId, type: h.type, meta: { ...h.meta, job: { ...cur, ...patch } as any } })
  }
  mark({ stopping: true })
  try {
    const result = await cancelPrompt(job.id)
    if (typeof result.charged_usd === 'number') mark({ stopping: true, stoppedCharged: result.charged_usd })
    if (result.dropped) {
      const errMsg = typeof result.charged_usd === 'number'
        ? `WaveSpeed task stopped, may have been charged about (quoted price) $${result.charged_usd}`
        : 'WaveSpeed task stopped'
      dropped.get(job.id)?.(new Error(errMsg))
    }
  } catch (e) {
    if (editor.getShape(holderId)) mark({ stopping: false, stoppedCharged: undefined })
    throw e
  }
}

export async function startJob(
  editor: Editor,
  holderId: TLShapeId,
  build: Promise<Built>,
  opts: { name: string; kind?: MediaKind; placer?: string; extra?: Record<string, unknown>; runOn?: string; approvedModel?: string; imageCommandId?: string },
  onError: ErrorSink,
) {
  // Snapshot before any await: queuePrompt runs after build, and the command depth may already have popped.
  const skipConfirm = planBypassNow()
  const model = takePendingModel()
  // Register before any await so agent tools can await whenSubmitted immediately (#127).
  openSubmitGate(holderId)
  try {
    const { graph, result, partial } = await build
    withModel(graph, model)
    const job: Job = {
      id: await queuePrompt(graph, opts.runOn, skipConfirm, opts.approvedModel,
        opts.imageCommandId ? { id: opts.imageCommandId, holderId } : undefined),
      node: result,
      ...(partial ? { partial } : {}),
      name: opts.name,
      kind: opts.kind ?? 'image',
      ...(opts.placer ? { placer: opts.placer } : {}),
      ...(opts.extra ? { extra: opts.extra } : {}),
    }
    settleSubmitGate(holderId, { taskId: job.id })
    const holder = editor.getShape(holderId)
    if (!holder) return
    editor.updateShape({ id: holderId, type: holder.type, meta: { ...holder.meta, job: job as any } })
    await finish(editor, holderId, job, onError)
  } catch (e) {
    const modelChanged = e instanceof ApprovedModelChanged
    const priceChanged = e instanceof ApprovedPriceChanged
    const soft = e instanceof CostDeclined || e instanceof NeedKeyError || modelChanged || priceChanged
    const uncertain = e instanceof UncertainResultError || (e as { name?: string })?.name === 'UncertainResultError'
    const refusal = modelChanged ? 'model_changed' : priceChanged ? 'price_changed' : 'error'
    settleSubmitGate(holderId, e instanceof CostDeclined ? 'declined' : refusal)
    const holder = editor.getShape(holderId)
    if (soft) {
      // Nothing charged / key guide already open. Drop temp holders; no stacked toast. #127/#305
      if (holder?.meta.temp || holder?.meta.quiet) editor.deleteShape(holderId)
      else if (holder) editor.updateShape({ id: holderId, type: holder.type, meta: { ...holder.meta, job: null } })
      report(holderId, { srcs: [], error: errorText(e) })
      return
    }
    if (uncertain) {
      // R06: lost receipt — keep pending record, never forge an id or re-ask cost.
      if (holder) {
        const pendingJob: Job = {
          id: '',
          node: '',
          name: opts.name,
          kind: opts.kind ?? 'image',
          ...(opts.placer ? { placer: opts.placer } : {}),
          ...(opts.extra ? { extra: opts.extra } : {}),
          uncertain: true,
        }
        editor.updateShape({ id: holderId, type: holder.type, meta: { ...holder.meta, job: pendingJob as any, quiet: false } })
      }
      report(holderId, {
        srcs: [],
        error: `${t('jobs.resultPendingShort')}\n${t('jobs.resultPendingHint')}`,
        pending: true,
      })
      return
    }
    if (holder?.meta.temp) editor.deleteShape(holderId)
    const msg = errorText(e)
    report(holderId, { srcs: [], error: msg })
    onError(msg)
  }
}

export function freeSpot(editor: Editor, w: number, h: number, from?: [number, number], inside?: TLParentId): [number, number] {
  const center = editor.getViewportPageBounds().center
  const boxes = editor.getCurrentPageShapes().filter((s) => s.id !== inside).map((s) => editor.getShapePageBounds(s)!).filter(Boolean)
  let [x, y] = from ?? [center.x - w / 2, center.y - h / 2]
  for (let i = 0; i < 200; i++) {
    const hit = boxes.find((b) => x < b.maxX + GAP && x + w + GAP > b.minX && y < b.maxY + GAP && y + h + GAP > b.minY)
    if (!hit) break
    x = hit.maxX + GAP
  }
  return [x, y]
}

export function spawnHolder(editor: Editor, beside: TLShape, size?: [number, number]): TLShapeId {
  const b = editor.getShapePageBounds(beside)!
  const [w, h] = size ?? [b.w, b.h]
  const [x, y] = freeSpot(editor, w, h, [b.maxX + GAP, b.minY])
  const id = createShapeId()
  editor.createShape({ id, type: GENERATOR, x, y, props: { w, h }, meta: { temp: true } })
  return id
}

export function resumeJobs(editor: Editor, onError: ErrorSink) {
  for (const shape of editor.store.query.records('shape').get()) {
    const job = jobOf(shape)
    if (!job) continue
    // R06: no task id — keep pending; never invent an id or re-submit.
    if (!job.id) continue
    // R02: show querying copy on the original card until authority answers.
    const phased: Job = { ...job, phase: job.phase ?? 'querying', uncertain: false }
    editor.updateShape({ id: shape.id, type: shape.type, meta: { ...shape.meta, job: phased as any } })
    void finish(editor, shape.id, phased, onError)
  }
  return editor.sideEffects.registerAfterDeleteHandler('shape', (shape) => {
    const job = jobOf(shape)
    if (job && active.has(job.id) && !settled.has(job.id)) cancelPrompt(job.id).catch((e) => onError(errorText(e)))
  })
}
