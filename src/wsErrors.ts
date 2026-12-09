// #155: WaveSpeed failures are shown as readable zh/en messages, never the raw WaveSpeed error text.
// #721: non-WaveSpeed / unknown raw errors map to wsErr.generic; own validation strings stay via allowlist.
import { t } from './i18n'
import { isOwnSizeError } from './sizeLockPref'

/** #715: text right before the `id` in wsErr.taskRef (zh/en); a code span after one of these renders as .ca-task-id. */
export const TASK_REF_PREFIXES = ['任务编号：', 'Task ID: ']
export const isTaskRefCode = (before: string) => TASK_REF_PREFIXES.some((p) => before.endsWith(p))

export const TOP_UP_URL = 'https://wavespeed.ai/top-up'
const KINDS = ['insufficientCredit', 'moderation', 'rateLimit', 'invalidKey', 'network', 'failed', 'timeout', 'loraUrl', 'loraUnsupported', 'loraTooMany', 'noOutput', 'noTaskId', 'unregisteredModel', 'svgRejected', 'svgEdit', 'svgCount', 'userRatioUnsupported', 'fallbackQuoteChanged'] as const
export type WsErrorKind = typeof KINDS[number]

/** #721: our own short validation strings users can act on — keep as-is (explicit allowlist, no blanket pass-through). */
export const OWN_ERROR_ALLOWLIST = new Set([
  'mask file not found',
  'src must be a /api/view URL',
  'source must be an image with an available canvas asset',
  'destination must be a frame',
  'the destination rectangle must be inside the frame',
  'crop must be ordered normalized bounds inside the original image',
  'the destination aspect ratio must match the cropped image',
  'font_size and font_weight require an editable text shape',
  'font_size must be a finite positive number',
  'font_weight must be an integer from 1 to 1000',
  'export requires a non-empty artboard',
  'export width and height must match the artboard at 1x',
  'exported PNG dimensions do not match the artboard',
  'artboard size changed during export',
  'crop requires exactly one artboard id',
  'crop must be an integer-pixel rectangle inside the artboard',
  'crop requires an upright artboard with an integer export size',
  '1x crop source exceeds the preview limit of 16 megapixels or 8192 pixels on one side',
  'max_px must be a positive integer',
  'crop source does not match the artboard at 1x',
])

/** Log the raw upstream text for debugging; never show it on the card. */
export function logRawGenError(raw: unknown) {
  try {
    console.warn('[gen] raw error:', raw)
  } catch {
    /* ignore */
  }
}

/** Map a raw / unknown user-facing error string to friendly copy (#721). Allowlisted own strings pass through. */
export function mapUnknownError(raw: string): string {
  const msg = raw.trim()
  if (!msg) return t('wsErr.generic')
  // #994: command-bus errors may carry our relay suffix. Preserve only this
  // exact localized own validation copy, never arbitrary provider error text.
  const ratioRefusal = t('wsErr.userRatioUnsupported')
  if (msg === ratioRefusal || msg === agentErrorText(ratioRefusal)) return ratioRefusal
  const fallbackRefusal = t('wsErr.fallbackQuoteChanged')
  if (msg === fallbackRefusal || msg === agentErrorText(fallbackRefusal)) return fallbackRefusal
  const quoteRefusal = t('jobs.confirmPriceChanged')
  if (msg === quoteRefusal || msg === agentErrorText(quoteRefusal)) return quoteRefusal
  if (OWN_ERROR_ALLOWLIST.has(msg) || isOwnSizeError(msg)) return msg
  logRawGenError(msg)
  return t('wsErr.generic')
}

/** The readable message for a backend error kind, or null when the error is not a tagged WaveSpeed failure. */
export function wsErrorText(kind: unknown, charged?: unknown, taskId?: unknown): string | null {
  if (kind === 'approvedQuoteChanged') return t('jobs.confirmPriceChanged')
  if (typeof kind !== 'string' || !(KINDS as readonly string[]).includes(kind)) return null
  // #174: a timed-out task may still be billed; show the quoted amount when known, never auto-retry
  // #712: a run that may be billed with no image (no output / no task id) states the reason and the amount
  if (kind === 'timeout' || kind === 'noOutput' || kind === 'noTaskId') {
    const amt = typeof charged === 'number' && Number.isFinite(charged) ? fmtUsd(charged) : null
    // #715: '$0.00' / '< $0.01' are not estimates -> drop 「约」/'about' in front of them
    const base = amt === null ? t(`wsErr.${kind}NoAmount`)
      : charged as number < 0.01 ? t(`wsErr.${kind}`, amt).replace(`约 ${amt}`, ` ${amt}`).replace(`about ${amt}`, amt) : t(`wsErr.${kind}`, amt)
    // #712: when a task id was obtained (timeout / noOutput) show it for feedback or refunds; noTaskId has none
    return kind !== 'noTaskId' && typeof taskId === 'string' && taskId.trim() ? `${base}\n\n${t('wsErr.taskRef', `\`${taskId.trim()}\``)}` : base  // #715 design: own line; id as `code` (nowrap, copyable)
  }
  return kind === 'insufficientCredit' ? t('wsErr.insufficientCredit', TOP_UP_URL) : t(`wsErr.${kind}`)
}

/** `{ error: { message, kind } }` bodies from /comfyart/wavespeed/* and /comfyart/ocr. */
/** #712: always 2 decimals ($0.10, $0.14); a positive amount under one cent reads '< $0.01'. */
export const fmtUsd = (n: number) => (n > 0 && n < 0.01 ? '< $0.01' : `$${n.toFixed(2)}`)

export function wsBodyError(body: any, fallback: string): string {
  const err = body?.error
  const tagged = wsErrorText(err?.kind, err?.charged_usd, err?.task_id)
  if (tagged) return tagged
  // #721: raw string / err.message → allowlist or wsErr.generic (never dump upstream text / [object Object])
  const raw = typeof err === 'string' && err.trim() ? err.trim()
    : typeof err?.message === 'string' && err.message.trim() ? err.message.trim()
      : null
  if (raw !== null) return mapUnknownError(raw)
  // no usable string: keep the caller's already-localized fallback (err.requestFailed / wsErr.failed / …)
  return fallback
}

export const RELAY_NOTE = 'user_message is already in the user\'s language; reply with it word for word (keep any link), do not paraphrase or quote a raw error'

/** Whether the failure text says this attempt kept a charge, or that the charge was refunded. */
export function deliveryCharge(message: string): { charged: boolean; refunded: boolean } {
  const refunded = /refunded|已退款/.test(message)
  const nothing = /nothing was charged|未扣费|没有扣/.test(message)
  const charged = !nothing && (/may have been charged|charged about|可能已扣费/.test(message) || refunded)
  return { charged, refunded }
}

/** Agent tool result for a failed generation: the agent must relay our zh/en copy verbatim (#155 follow-up). */
export function agentError(message: string) {
  return { error: message, user_message: message, note: RELAY_NOTE }
}

/** Thrown tool errors carry the same relay instruction. */
export function agentErrorText(message: string): string {
  return `${message}\n[${RELAY_NOTE.replace('user_message', 'this message')}]`
}
