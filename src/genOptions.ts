import type { ModelDef } from './models'
import { t } from './i18n'
import { VIDEO_AREAS } from './videoGraphs'

export const RESOLUTIONS = ['1K', '2K', 'custom']
export const QUALITIES: [string, string][] = [['fast', t('generate.turbo')], ['standard', t('generate.standard')], ['high', t('generate.highQuality')]]
export const SHOTS: [string, string, string][] = [
  ['', t('common.auto'), ''], ['fixed', t('generate.static'), 'static locked-off camera'], ['advance', t('generate.pushIn'), 'slow push-in toward the subject'],
  ['zoom_out', t('generate.pullOut'), 'slow pull-back revealing the scene'], ['orbit', t('generate.orbit'), 'camera orbits around the subject'],
  ['follow', t('generate.follow'), 'tracking shot following the subject'], ['handheld', t('generate.handheld'), 'handheld camera with natural shake'],
  ['left', t('generate.panLeft'), 'camera pans left'], ['right', t('generate.panRight'), 'camera pans right'], ['up', t('generate.tiltUp'), 'camera tilts up'], ['down', t('generate.tiltDown'), 'camera tilts down'],
]

export const STYLES: [string, string, string][] = [
  ['', t('common.none'), ''], ['photo', t('generate.photo'), 'professional photography, natural light, sharp focus'], ['cinematic', t('generate.cinematic'), 'cinematic still, dramatic lighting, film grain'],
  ['illustration', t('common.illustration'), 'editorial illustration, clean shapes'], ['3d', '3D', 'high quality 3D render, soft studio light'], ['anime', t('common.anime'), 'anime style, cel shading'],
  ['minimal', t('generate.minimal'), 'minimalist design, generous negative space'], ['retro', t('generate.retro'), 'retro vintage print, muted colors, halftone texture'],
]
export const RATIOS = ['1:1', '3:2', '2:3', '4:3', '3:4', '16:9', '9:16', '9:21', '4:5', '5:4', '21:9']
/** Keep common presets in their original order. Provider enums can also include
 * non-ratios such as "auto", which cannot be used for canvas geometry. */
export function extraImageRatios(model?: ModelDef) {
  return [...new Set(model?.ratios?.filter((r) => /^[1-9]\d*:[1-9]\d*$/.test(r) && !RATIOS.includes(r)))]
}

export const VIDEO_RATIOS = ['16:9', '9:16', '1:1', '4:3', '3:4', '21:9']
export const DURATIONS = [5, 10, 15]

/** A numeric duration field is not a choice between the fallback presets. */
export function videoSeconds(want: unknown, model: Pick<ModelDef, 'durations' | 'durationRange' | 'inputs'>) {
  const lengths = model.durations?.map(Number)
  const range = model.durationRange
  const n = Number(want)
  if (lengths?.length || (!range && !model.inputs?.includes('duration')) || !Number.isSafeInteger(n) || n <= 0) {
    return { duration: fitDuration(want, lengths), lengths }
  }
  if (!range) return { duration: n, lengths }
  const { min, max, step } = range
  const last = min + Math.floor((max - min) / step) * step
  const duration = Math.min(last, min + Math.ceil((Math.max(n, min) - min) / step) * step)
  return { duration, lengths: [min, last] }
}

/** #128: the shortest allowed duration not below the requested seconds, capped at the longest one. */
export function fitDuration(want: unknown, allowed?: number[]): number {
  const opts = (allowed?.length ? allowed : DURATIONS).map(Number).filter((d) => d > 0).sort((a, b) => a - b)
  const n = Number(want)
  if (!Number.isFinite(n) || n <= 0) return opts[0]
  return opts.find((d) => d >= n) ?? opts[opts.length - 1]
}

/** #128: what the confirm dialog / tool result says when the requested duration is not one the model takes. */
export function durationNote(asked: unknown, actual: number, allowed?: number[], say: (key: string, ...a: (string | number)[]) => string = t): string {
  const n = Number(asked)
  if (!Number.isFinite(n) || n <= 0 || n === actual) return ''
  const opts = (allowed?.length ? allowed : DURATIONS).map(Number)
  const key = n < Math.min(...opts) ? 'genOptions.durationMin' : n > Math.max(...opts) ? 'genOptions.durationMax' : 'genOptions.durationUp'
  return say(key, n, actual)
}
// #159: 480p first, so a video card with no resolution picked shows, quotes and submits 480p (the card keeps the 768p size)
export const VIDEO_RESOLUTIONS = ['480p', ...Object.keys(VIDEO_AREAS)]

/** #159: the video tier a card shows, quotes and submits: the current value when the model takes it, else the model's
 * schema default, else its first option. An image tier like '1K' is never sent for a video. */
export function videoResolution(cur: string | undefined, opts?: string[], def?: unknown): string {
  const list = opts?.length ? opts.map(String) : VIDEO_RESOLUTIONS
  if (cur && list.includes(cur)) return cur
  return def != null && list.includes(String(def)) ? String(def) : list[0]
}
