import { canSubmitPricedConfirmation } from './ui/confirmationSubmission'
import { confirmAtom } from './ui/Confirm'
import { readLocal } from './localPrefs'
import { confirmDesc, type ConfirmDetail, type ConfirmGif } from './confirmText'
import { t } from './i18n'
import { onComfyEvent } from './ws'
import { isWsGraph, WS_ID } from './wavespeed'
import { logRawGenError, mapUnknownError, wsErrorText } from './wsErrors'
import { keyMissing, keySettingsOpenAtom, keyStatusAtom, outOfCredit, refreshKeyStatus } from './wavespeedKey'

const POLL_MS = 1500

/** User declined the WaveSpeed cost confirm; not a failure — nothing charged. */
export class CostDeclined extends Error {
  constructor(message = t('jobs.costDeclined')) {
    super(message)
    this.name = 'CostDeclined'
  }
}

export class ApprovedModelChanged extends Error {
  constructor() {
    super('The approved image model changed or is unavailable. Nothing was submitted or charged.')
    this.name = 'ApprovedModelChanged'
  }
}

export class ApprovedPriceChanged extends Error {
  constructor() {
    super('The approved image price changed or is unavailable. Nothing was submitted or charged.')
    this.name = 'ApprovedPriceChanged'
  }
}

/** No WaveSpeed key configured; settings already opened — soft like CostDeclined. #305 */
export class NeedKeyError extends Error {
  constructor(message = t('wsKey.needKey')) {
    super(message)
    this.name = 'NeedKeyError'
  }
}

/** History/query could not confirm a terminal result — keep pending, do not treat as lost/restart. */
export class UncertainResultError extends Error {
  constructor(message = t('jobs.resultPendingHint')) {
    super(message)
    this.name = 'UncertainResultError'
  }
}

export type PromptGraph = Record<string, { class_type: string; inputs: Record<string, unknown>; _meta?: { title?: string } }>

export type UsageCommand = { id: string; action: 'generate_image' | 'animate_image' }

export interface ImageRef { filename: string; subfolder: string; type: string; metadata?: { width?: number; height?: number }; svg_preview?: string; svg_state?: string; svg_message?: string }

function comfyUser(): string | null {
  return readLocal('Comfy.userId')
}

// WaveSpeed is the only generation provider; jobs always run there.
export const validTarget = (t: unknown): string | null => (t === 'auto' ? 'auto' : null)
export const defaultTarget = () => 'auto'

export function api(path: string, init?: RequestInit) {
  const user = comfyUser()
  return fetch(`/api${path}`, user ? { ...init, headers: { ...init?.headers, 'Comfy-User': user } } : init)
}

const userFile = (path: string) => `/userdata/${encodeURIComponent(path)}`

export async function readUserText(path: string): Promise<string | null> {
  const res = await api(`/comfyart${userFile(path)}`, { cache: 'no-store' })
  if (res.status === 204) return null
  if (!res.ok) throw new Error(`read ${path} failed: ${res.status}`)
  return res.text()
}

export async function readUserJson<T>(path: string, fallback: T): Promise<T> {
  const text = await readUserText(path)
  return text === null ? fallback : JSON.parse(text)
}

export async function writeUserText(path: string, body: string) {
  const res = await api(`${userFile(path)}?overwrite=true&full_info=false`, { method: 'POST', body })
  if (!res.ok) throw new Error(`save ${path} failed: ${res.status}`)
}

export const writeUserJson = (path: string, data: unknown) => writeUserText(path, JSON.stringify(data))

export async function listUserFiles(dir: string, recurse = false): Promise<string[]> {
  const res = await api(`/userdata?dir=${encodeURIComponent(dir)}${recurse ? '&recurse=true&split=false&full_info=false' : ''}`)
  if (res.status === 404) return []
  if (!res.ok) throw new Error(`list ${dir} failed: ${res.status}`)
  return ((await res.json()) as string[]).map((f) => f.replaceAll('\\', '/'))
}

export async function deleteUserFile(path: string) {
  await api(userFile(path), { method: 'DELETE' })
}

export function viewUrl(ref: ImageRef): string {
  const q = new URLSearchParams({ filename: ref.filename, subfolder: ref.subfolder, type: ref.type })
  return `/api/view?${q}`
}

export function thumbUrl(src: string, max = 256): string {
  return `/comfyart/thumb?${new URLSearchParams({ url: src, max: String(max) })}`
}

const THUMB_SIZES = [256, 512, 1024]

export const thumbSize = (edge: number) => THUMB_SIZES.find((s) => edge <= s)

export const isViewUrl = (src: string) => src.startsWith('/api/view?')

export const imageUrl = (src: string) => isViewUrl(src) && /\.svg$/i.test(new URLSearchParams(src.slice(10)).get('filename') ?? '') ? thumbUrl(src) : src

export function refFromUrl(src: string): ImageRef {
  const q = new URL(src, location.origin).searchParams
  return { filename: q.get('filename') ?? '', subfolder: q.get('subfolder') ?? '', type: q.get('type') ?? 'input' }
}

export const AUDIO_EXTS = ['mp3', 'wav', 'flac', 'ogg', 'm4a', 'opus']
const VIDEO_EXTS = ['mp4', 'webm', 'mov', 'mkv']
export type RefKind = 'image' | 'video' | 'audio'

export function refKind(src: string): RefKind {
  const ext = refFromUrl(src).filename.toLowerCase().split('.').pop() ?? ''
  return VIDEO_EXTS.includes(ext) ? 'video' : AUDIO_EXTS.includes(ext) ? 'audio' : 'image'
}

export function mediaMeta(src: string, kind: RefKind): Promise<{ seconds: number; w: number; h: number }> {
  return new Promise((resolve, reject) => {
    if (kind === 'image') {
      const img = new Image()
      img.onload = () => resolve({ seconds: 0, w: img.naturalWidth, h: img.naturalHeight })
      img.onerror = () => reject(new Error(`cannot read ${src}`))
      img.src = src
      return
    }
    const el = document.createElement(kind)
    el.preload = 'metadata'
    el.onloadedmetadata = () => resolve({ seconds: el.duration, w: el instanceof HTMLVideoElement ? el.videoWidth : 0, h: el instanceof HTMLVideoElement ? el.videoHeight : 0 })
    el.onerror = () => reject(new Error(`cannot read ${src}`))
    el.src = src
  })
}

export async function uploadImage(file: Blob, name: string): Promise<ImageRef> {
  const body = new FormData()
  body.append('image', file, name)
  body.append('subfolder', 'comfyart')
  body.append('type', 'input')
  const res = await api('/upload/image', { method: 'POST', body })
  if (!res.ok) throw new Error(`upload failed: ${res.status}`)
  const data = await res.json()
  return { filename: data.name, subfolder: data.subfolder ?? 'comfyart', type: data.type ?? 'input' }
}

export const titleTags = (node: PromptGraph[string]) => (node._meta?.title ?? '').toLowerCase().split(/[\s,]+/).filter((w) => w.startsWith('@'))

let modelPaths: Record<string, string> = {}

export async function loadModelPaths(): Promise<Record<string, string>> {
  const res = await fetch('/comfyart/model-paths')
  modelPaths = res.ok ? await res.json() : {}
  return modelPaths
}

export function promptError(body: any, status: number): string {
  // #721: never dump node_errors / queue raw text onto the card — map to friendly copy; raw goes to the console.
  const lines = Object.entries<any>(body?.node_errors ?? {}).flatMap(([id, ne]) =>
    (ne?.errors ?? []).map((er: any) => `${ne.class_type ?? ''} #${id}: ${er.message}${er.details ? ` — ${er.details}` : ''}`))
  if (lines.length) {
    logRawGenError(lines.join('\n'))
    return t('wsErr.generic')
  }
  const top = body?.error
  const readable = wsErrorText(top?.kind, top?.charged_usd, top?.task_id)
  if (readable) return readable
  // validation / queue failure without a tagged kind → wsErr.failed (product #721 row 2)
  if (top?.message) logRawGenError(top.details ? `${top.message}: ${top.details}` : top.message)
  else logRawGenError(`queue failed: ${status}`)
  return t('wsErr.failed')
}

type WsHook = (inputs: Record<string, unknown>) => Promise<Record<string, unknown>>
let wsHook: WsHook = async ({ custom: _custom, ...rest }) => rest

/** custom_workflow swaps in the user's WaveSpeed model for jobs tagged with a custom action. */
export function setWsHook(hook: WsHook) {
  wsHook = hook
}

/** #235: after the user presses 开始 on a plan quote, agent jobs in this turn skip jobs.confirmCost. */
let planConfirmed = false
let agentDepth = 0
export function setAgentPlanConfirmed(on: boolean) { planConfirmed = on }
export function pushAgentCommand() { agentDepth += 1 }
export function popAgentCommand() { agentDepth = Math.max(0, agentDepth - 1) }
/** True only while an agent command is on the stack and the plan was confirmed. */
export function planBypassNow() { return planConfirmed && agentDepth > 0 }

export type { ConfirmDetail, ConfirmGif }

/** Second confirmation for costly cloud jobs, in the app's own Confirm dialog. */
export function askCost(price: number | null, segSplits?: number, segCapped?: boolean, note = '', estimate?: ConfirmDetail, submit?: () => Promise<void>): Promise<boolean> {
  // #138: seg maps quote an upper bound before anything is recognised (nothing is charged before this dialog);
  // on a retry only the classes still missing a mask are quoted
  const cost = confirmDesc(price, segSplits, segCapped, estimate)
  return new Promise((resolve, reject) => confirmAtom.set({
    title: t('jobs.confirmTitle'), ...(note ? { note } : {}), desc: cost, ok: t('jobs.confirmOk'),
    run: () => resolve(true), cancel: () => resolve(false),
    ...(submit ? {
      submit,
      // No real paid confirmation when the price cannot be bounded.
      okDisabled: !canSubmitPricedConfirmation(price, !!estimate?.unpriced),
      submissionFailed: () => reject(new Error(t('jobs.submissionUncertain'))),
    } : {}),
  }))
}

export async function queuePrompt(prompt: PromptGraph, _runOn = defaultTarget(), confirmed = false, approvedModel?: string,
                                  imageCommand?: { id: string; holderId: string },
                                  usageCommand?: UsageCommand & { holderId: string }): Promise<string> {
  const init = { method: 'POST', headers: { 'Content-Type': 'application/json' } }
  const waveSpeedGraph = isWsGraph(prompt)
  if (approvedModel && !waveSpeedGraph) throw new ApprovedModelChanged()
  if (waveSpeedGraph) {
    let key = keyStatusAtom.get()
    if (!key) key = await refreshKeyStatus()  // #305: null is loading, not a free pass
    if (keyMissing(key)) { keySettingsOpenAtom.set(true); throw new NeedKeyError() }
    if (outOfCredit(key)) throw new Error(wsErrorText('insufficientCredit')!)
    const inputs = await wsHook(Object.values(prompt)[0].inputs as Record<string, unknown>)
    if (approvedModel && (inputs.model !== approvedModel || !['text_to_image', 'image_edit'].includes(String(inputs.feature)))) {
      throw new ApprovedModelChanged()
    }
    if (approvedModel) inputs.approved_model = approvedModel
    // #235: the plan card already approved these agent steps, so the server must not 409
    if (confirmed) inputs.confirmed = true
    const linked = (usageCommand?.action === 'generate_image' && (inputs.feature === 'text_to_image' || inputs.feature === 'image_edit'))
      || (usageCommand?.action === 'animate_image' && inputs.feature === 'image_to_video')
    const usage = linked ? usageCommand : undefined
    const post = (data: Record<string, unknown>) => api('/comfyart/wavespeed/run', {
      ...init, body: JSON.stringify({
        inputs: data, image_command_id: imageCommand?.id, image_holder_id: imageCommand?.holderId,
        usage_command_id: usage?.id, usage_holder_id: usage?.holderId,
      }),
    })
    let ws = await post(inputs)
    let wsBody = await ws.json().catch(() => null)
    const price = wsBody?.error?.confirm_usd
    const confirmToken = typeof wsBody?.error?.confirm_token === 'string' ? wsBody.error.confirm_token : ''
    if (ws.status === 409 && (typeof price === 'number' || wsBody?.error?.unpriced)) {
      // jobs of $0.50 or more need an explicit yes before they are submitted
      // #128: the actual duration when it differs from the one asked
      const gifNote = typeof wsBody?.error?.gif_note === 'string' ? wsBody.error.gif_note : ''
      const routed = typeof wsBody?.error?.model === 'string' ? wsBody.error.model : ''
      const asked = typeof inputs.duration_note === 'string' ? inputs.duration_note : ''
      const note = [routed, asked, gifNote].filter(Boolean).join('\n')
      const rawGif = wsBody?.error?.gif
      const gif = rawGif && typeof rawGif.frame_count === 'number' && typeof rawGif.frame_duration_ms === 'number' ? rawGif as ConfirmGif : undefined
      const detail: ConfirmDetail = {
        tier: typeof wsBody.error.tier === 'string' ? wsBody.error.tier : undefined,
        unpriced: !!wsBody.error.unpriced,
        openEnded: confirmToken.length > 0,
        estimate: !!wsBody.error.estimate,
        live: typeof price === 'number' && !wsBody.error.unpriced && !wsBody.error.estimate,
        ...(gif ? { gif } : {}),
      }
      if (!(await askCost(price, wsBody?.error?.seg_splits, wsBody?.error?.seg_capped, note,
        detail.openEnded || detail.unpriced || detail.estimate || detail.live || gif ? detail : undefined,
        async () => {
          const next = { ...inputs, confirmed: true, ...(confirmToken ? { confirm_token: confirmToken } : {}) }
          ws = await post(next)
          wsBody = await ws.json().catch(() => null)
          if (['approved_model_changed', 'approved_price_changed'].includes(wsBody?.error?.kind)) return
          // Without a task id, do not claim the submission failed or permit a second request.
          if (!ws.ok || typeof wsBody?.prompt_id !== 'string' || !wsBody.prompt_id) throw new Error(t('jobs.submissionUncertain'))
        },
      ))) throw new CostDeclined()
    }
    if (wsBody?.error?.kind === 'approved_model_changed') throw new ApprovedModelChanged()
    if (wsBody?.error?.kind === 'approved_price_changed') throw new ApprovedPriceChanged()
    if (wsBody?.error?.kind === 'approved_image_cancelled') throw new CostDeclined()
    if (wsBody?.error?.kind === 'approved_submission_unavailable') throw new UncertainResultError()
    if (!ws.ok) throw new Error(promptError(wsBody, ws.status))
    if (typeof wsBody?.prompt_id !== 'string' || !wsBody.prompt_id) throw new UncertainResultError(t('jobs.resultPendingHint'))
    return String(wsBody.prompt_id)
  }
  // Only WaveSpeed graphs can run; tools not yet ported fail clearly.
  throw new Error(t('jobs.notInCloud'))
}

const queued = (list: unknown[] | undefined, promptId: string) => (list ?? []).some((e) => Array.isArray(e) && String(e[1]) === promptId)

async function inQueue(promptId: string): Promise<boolean> {
  const q = await (await api('/queue')).json()
  return queued(q.queue_running, promptId) || queued(q.queue_pending, promptId)
}

export type CancelResult = { dropped: boolean; charged_usd?: number }

/** Cancel a running/queued prompt. `dropped: true` means the client can settle the waiter immediately
 * (WaveSpeed has no real mid-flight cancel — we stop tracking and free the slot). */
export async function cancelPrompt(promptId: string): Promise<CancelResult> {
  if (promptId.startsWith(WS_ID)) {
    const res = await api(`/comfyart/wavespeed/cancel/${promptId.slice(WS_ID.length)}`, { method: 'POST' })
    const body = await res.json().catch(() => ({}))
    const charged_usd = typeof body?.charged_usd === 'number' && Number.isFinite(body.charged_usd) ? body.charged_usd : undefined
    // Always drop the waiter: WaveSpeed cannot interrupt a submitted prediction.
    return charged_usd === undefined ? { dropped: true } : { dropped: true, charged_usd }
  }
  const q = await (await api('/queue')).json()
  const post = (path: string, body: unknown) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
  if (queued(q.queue_pending, promptId)) {
    await post('/queue', { delete: [promptId] })
    return { dropped: true }
  }
  if (queued(q.queue_running, promptId)) {
    await post('/interrupt', { prompt_id: promptId })
    return { dropped: false }
  }
  return { dropped: false }
}

/** #408 (upstream 515d36e 「卸载模型」): no local models; drops the loaded WaveSpeed model list and price table. */
export async function unloadModels(): Promise<{ models: number; prices: number }> {
  const res = await api('/comfyart/wavespeed/unload', { method: 'POST' })
  if (!res.ok) throw new Error(`unload failed: ${res.status}`)
  return res.json()
}

/** #408 (upstream 515d36e 「清缓存」): local generation cache and thumbnails. */
export async function clearCache(): Promise<{ entries: number; thumbs: number }> {
  const res = await api('/comfyart/cache/clear', { method: 'POST' })
  if (!res.ok) throw new Error(`clear cache failed: ${res.status}`)
  return res.json()
}

const wakers = new Map<string, Set<() => void>>()
for (const type of ['execution_success', 'execution_error', 'execution_interrupted']) {
  onComfyEvent(type, (d: { prompt_id?: string }) => { for (const wake of wakers.get(String(d?.prompt_id)) ?? []) wake() })
}

function nap(promptId: string) {
  return new Promise<void>((resolve) => {
    const set = wakers.get(promptId) ?? new Set()
    wakers.set(promptId, set)
    const wake = () => {
      clearTimeout(timer)
      set.delete(wake)
      if (!set.size) wakers.delete(promptId)
      resolve()
    }
    const timer = setTimeout(wake, POLL_MS)
    set.add(wake)
  })
}

export async function promptHistory(promptId: string): Promise<any> {
  const res = promptId.startsWith(WS_ID) ? await api(`/comfyart/wavespeed/history/${promptId.slice(WS_ID.length)}`)

      : await api(`/history/${promptId}`)
  const body = await res.json().catch(() => ({}))
  // R05/R10: HTTP failure stays 「结果待确认」, never hard-fail / server-restart copy.
  if (!res.ok) throw new UncertainResultError(t('jobs.resultPendingHint'))
  return body[promptId]
}

export type JobPollStatus = 'querying' | 'running'

async function waitForOutput<T>(
  promptId: string,
  node: string,
  pick: (out: Record<string, any>) => T | null,
  onStatus?: (status: JobPollStatus) => void,
): Promise<T> {
  let misses = 0
  onStatus?.('querying')
  for (;;) {
    let hist: any
    try {
      hist = await promptHistory(promptId)
    } catch (e) {
      if (e instanceof UncertainResultError) throw e
      throw new UncertainResultError(t('jobs.resultPendingHint'))
    }
    if (hist) {
      const messages: [string, any][] = hist.status?.messages ?? []
      const err = messages.find((m) => m[0] === 'execution_error')
      if (err) {
        const tagged = wsErrorText(err[1]?.ws_kind, err[1]?.ws_charged, err[1]?.ws_task_id)
        if (tagged) throw new Error(tagged)
        const raw = String(err[1]?.exception_message ?? 'execution failed')
        throw new Error(mapUnknownError(raw))
      }
      const interrupted = messages.find((m) => m[0] === 'execution_interrupted')
      if (interrupted) {
        const charged = interrupted[1]?.ws_charged
        if (typeof charged === 'number' && Number.isFinite(charged)) {
          throw new Error(`WaveSpeed task stopped, may have been charged about (quoted price) $${charged}`)
        }
        throw new Error(t('jobs.interrupted'))
      }
      const value = hist.outputs?.[node] ? pick(hist.outputs[node]) : null
      if (value) {
        if (promptId.startsWith(WS_ID)) void refreshKeyStatus()
        return value
      }
      if (hist.status?.completed || hist.status?.status_str === 'error') throw new Error(t('jobs.noOutput'))
      // Authority says the task still exists without terminal output yet.
      onStatus?.('running')
    } else if (promptId.startsWith(WS_ID) || await inQueue(promptId)) {
      misses = 0
      onStatus?.('running')
    } else if (++misses >= 2) {
      throw new UncertainResultError(t('jobs.resultPendingHint'))
    }
    await nap(promptId)
  }
}

export function waitForImages(
  promptId: string,
  node: string,
  onStatus?: (status: JobPollStatus) => void,
): Promise<ImageRef[]> {
  return waitForOutput(promptId, node, (out) => {
    const items = [...(out.images ?? []), ...(out.videos ?? []), ...(out.gifs ?? []), ...(out.audio ?? []), ...(out['3d'] ?? [])]
    return items.length ? items as ImageRef[] : null
  }, onStatus)
}

export function waitForText(promptId: string, node: string): Promise<string> {
  return waitForOutput(promptId, node, (out) => (out.text ? String(out.text.join('')) : null))
}
