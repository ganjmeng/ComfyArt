import type { GeneratorShape } from './shapes/GeneratorShape'
import { atom } from 'tldraw'

import { api, loadModelPaths, readUserJson, writeUserJson } from './comfy'
import { loadCloudModels, type CloudFeature, type DurationRange } from './wavespeed'
import { CUSTOM_GENERATE, workflowConfigAtom } from './customWorkflows'
import { lang, t } from './i18n'

export interface ModelDef {
  id: string
  label: string
  desc: string
  /** WaveSpeed model description, for the agent (the picker shows desc). */
  about?: string
  files: string[]
  video?: boolean
  cloud?: boolean
  refs?: 'qwen' | 'latent' | 'custom'
  prompt?: string
  steps?: [string, Record<string, number>]
  sizes?: string[]
  caption?: string
  control?: string
  negative?: [string, string]
  /** WaveSpeed request-schema fields (#201: negative_prompt shows the negative prompt box). */
  inputs?: string[]
  lora?: string | null
  /** Picker group header (model family), starting price and quality tiers from the WaveSpeed schema (#95). */
  vendor?: string
  price?: number | null
  recommended?: boolean
  qualities?: string[]
  /** #825: GPT Image complexity (low/medium/high). Not a price pin; omitted unless the user picks one. */
  complexities?: string[]
  outputFormats?: string[]
  /** Schema enums and defaults (#95): the settings panel offers only these; switching models keeps what still fits. */
  ratios?: string[]
  durations?: number[]
  durationRange?: DurationRange
  resolutions?: string[]
  maxImages?: number | null
  defaults?: Record<string, string | number>
  /** The 'Auto' entry: the agent / backend default picks the model. */
  auto?: boolean
}

/** Per-feature tabs of the generator's model menu (#95); the first tab's pick is the shape's workflow. */
export const IMAGE_FEATURES = ['text_to_image', 'image_edit']
export const VIDEO_FEATURES = ['text_to_video', 'image_to_video']
export const FEATURE_MODELS: Record<string, ModelDef[]> = {}
/** Feature default from the backend (#134: explicit `default` in api/curated_models.json, not the first dropdown row). */
export const FEATURE_DEFAULTS: Record<string, string> = {}
/** Default model of a feature list: the backend default, else the first entry. Dropdown order is untouched. */
export const defaultOf = (feature: string, list: ModelDef[]) => list.find((m) => m.id === FEATURE_DEFAULTS[feature]) ?? list[0]
const defaultFirst = (feature: string, list: ModelDef[]) => { const d = defaultOf(feature, list); return d ? [d, ...list.filter((m) => m !== d)] : list }

export const AUTO_IMAGE = 'auto'
export const AUTO_VIDEO = 'auto:video'
/** #936 (upstream 1167e454): official WaveSpeed MiniMax H3 Image. Text-to-image and edit are separate picker rows. */
export const MINIMAX_H3_IMAGE = 'minimax/h3-image/text-to-image'
export const MINIMAX_H3_IMAGE_EDIT = 'minimax/h3-image/edit'
const autoDef = (video: boolean): ModelDef => ({ id: video ? AUTO_VIDEO : AUTO_IMAGE, label: t('common.auto'), desc: t('genPanel.autoDesc'), files: [], cloud: true, lora: null, auto: true, ...(video ? { video: true } : { refs: 'qwen' as const, control: 'wavespeed' }) })
export const isAuto = (workflow: string) => workflow === AUTO_IMAGE || workflow === AUTO_VIDEO

export const IMAGE_MODELS: ModelDef[] = []

export const VIDEO_MODELS: ModelDef[] = []

/** #201: the negative prompt box shows only when the model's schema takes negative_prompt. */
export const hasNegative = (m: ModelDef | null | undefined) => !!m && (!!m.negative || !!m.inputs?.includes('negative_prompt'))

export const isVideo = (workflow: string) => workflow === AUTO_VIDEO || VIDEO_MODELS.some((m) => m.id === workflow)
function customModels(): ModelDef[] {
  const file = workflowConfigAtom.get().generate
  return file ? [{ id: CUSTOM_GENERATE, label: file.replace(/\.json$/, ''), desc: t('customWorkflows.customModelDesc'), files: [], cloud: true, lora: null, refs: 'custom' }] : []
}

export const modelOf = (workflow: string) => [autoDef(false), autoDef(true), ...IMAGE_MODELS, ...VIDEO_MODELS, ...customModels()].find((m) => m.id === workflow)

/** #287: `image` / `video` hold the model + settings the image/video composer uses. Home and canvas
 *  read and write this one store (saved to comfyart/models.json), so a change on either side shows on both. */
export interface ModelPrefs { auto: boolean; enabled: string[]; image?: DirectSettings; video?: DirectSettings }
export type DirectSettings = Partial<GeneratorShape['props']>

const FILE = 'comfyart/models.json'
const ALL = [...IMAGE_MODELS, ...VIDEO_MODELS].map((m) => m.id)

export const modelPrefsAtom = atom<ModelPrefs>('model prefs', { auto: true, enabled: ALL })
export const installedAtom = atom<string[] | null>('installed models', null)

/** Per-feature manual picks stored on a generator; Auto on ignores them (#95: never reuse an earlier manual pick). */
export function featurePicks(workflow: string, picks: unknown): Record<string, string> {
  return isAuto(workflow) ? {} : (picks as Record<string, string> | undefined) ?? {}
}

/** Dropdown order from the backend (#95): first curated id, then the reference design's in-app order (#134: the default does not move). */
export function byPickerOrder(f: CloudFeature | undefined) {
  if (!f) return []
  const rank = new Map((f.picker_order ?? []).map((id, i) => [id, i]))
  return [...f.models].sort((a, b) => (rank.get(a.id) ?? 1e9) - (rank.get(b.id) ?? 1e9))
}

/** Swap the local image models for the curated WaveSpeed text-to-image list (api/wavespeed_models.json). */
async function useCloudImageModels() {
  const all = await loadCloudModels().catch(() => ({}) as Awaited<ReturnType<typeof loadCloudModels>>)
  const defs = (names: string[], video: boolean): ModelDef[] => {
    const seen = new Set<string>()
    return names.flatMap((n) => byPickerOrder(all[n])).filter((m) => !seen.has(m.id) && seen.add(m.id)).map((m) => ({
      // reference-style row (#95 design): display name + one-line description; the raw id only in the tooltip
      id: m.id, label: m.name || m.label, price: m.price, vendor: m.vendor, recommended: m.recommended, qualities: m.qualities, complexities: m.complexities, outputFormats: m.output_formats, ratios: m.aspect_ratios, durations: m.durations, durationRange: m.duration_range, resolutions: m.resolutions, maxImages: m.max_images, defaults: m.defaults, inputs: m.inputs, desc: m.blurb?.[lang] ?? '', about: m.desc || undefined, files: [], cloud: true, lora: null,
      // control: structure refs run on WaveSpeed control models (#80), so the ControlNet knobs show like upstream
      // #868: Krea 2 Turbo has no refs (upstream none). Optional cloud `image` is I2I only, not a picker ref.
      ...(video ? { video: true } : (m.id === 'wavespeed-ai/krea-v2/turbo' ? {} : { refs: 'qwen' as const, control: 'wavespeed' })),
    }))
  }
  for (const f of [...IMAGE_FEATURES, ...VIDEO_FEATURES]) {
    FEATURE_MODELS[f] = defs([f], VIDEO_FEATURES.includes(f))
    if (all[f]?.default) FEATURE_DEFAULTS[f] = all[f].default
  }
  const image = defs(['text_to_image'], false)
  const video = defs(['text_to_video', 'image_to_video'], true)
  if (image.length) IMAGE_MODELS.splice(0, IMAGE_MODELS.length, ...image)
  if (video.length) VIDEO_MODELS.splice(0, VIDEO_MODELS.length, ...video)
  const added = [...image, ...video].map((m) => m.id)
  if (!modelPrefsAtom.get().auto) modelPrefsAtom.set({ ...modelPrefsAtom.get(), enabled: [...modelPrefsAtom.get().enabled, ...added] })
}

export const isCloudModel = (id: string) => isAuto(id) || [...IMAGE_MODELS, ...VIDEO_MODELS, ...customModels()].some((m) => m.id === id && m.cloud)

export async function loadModels() {
  const [prefs, files, paths] = await Promise.all([readUserJson<ModelPrefs | null>(FILE, null), api('/models/diffusion_models'), loadModelPaths(), useCloudImageModels()])
  if (prefs) modelPrefsAtom.set(prefs)
  const names: string[] = files.ok ? await files.json() : []
  installedAtom.set([...IMAGE_MODELS, ...VIDEO_MODELS].filter((m) => m.files.every((f) => names.includes(f) || f in paths)).map((m) => m.id))
}

export const directSettings = (key: 'image' | 'video'): DirectSettings => modelPrefsAtom.get()[key] ?? {}

export function saveDirectSettings(key: 'image' | 'video', patch: DirectSettings) {
  const prefs = modelPrefsAtom.get()
  return saveModelPrefs({ ...prefs, [key]: { ...prefs[key], ...patch } })
}

export async function saveModelPrefs(prefs: ModelPrefs) {
  modelPrefsAtom.set(prefs)
  await writeUserJson(FILE, prefs)
}

export function installedModels(video: boolean): ModelDef[] {
  const builtin = (video ? VIDEO_MODELS : IMAGE_MODELS).filter((m) => isInstalled(m.id))
  return video ? builtin : [...builtin, ...customModels()]
}

export function agentModels(video: boolean, frameInput = false): ModelDef[] {
  const { auto, enabled } = modelPrefsAtom.get()
  // the feature default leads (#134) so fallbacks and "Auto off" start on it; the picker keeps its own order
  // Fit an automatic frame job against the same feature that will receive it.
  const feature = video ? (frameInput ? 'image_to_video' : 'text_to_video') : 'text_to_image'
  const list = defaultFirst(feature, installedModels(video))
  const picked = auto ? list : list.filter((m) => enabled.includes(m.id))
  return picked.length ? picked : list.length ? list.slice(0, 1) : (video ? VIDEO_MODELS : IMAGE_MODELS).slice(0, 1)
}

export function isInstalled(_id: string, _runOn?: string): boolean {
  // cloud models need no local files
  return true
}

type GenProps = { ratio: string; duration: number; resolution: string; quality: string }
/** Settings to change when switching to `model` (#95): values the new model also supports are kept,
 * the rest reset to its schema default (else its first option). Empty when nothing needs to change. */
export function adjustForModel(p: GenProps, model: ModelDef | undefined, video: boolean): Partial<GenProps> {
  if (!model || model.auto) return {}
  const out: Partial<GenProps> = {}
  const d = model.defaults ?? {}
  const fit = <T,>(cur: T, opts: T[] | undefined, def: unknown): T | undefined => (opts?.length && !opts.includes(cur) ? (opts.includes(def as T) ? (def as T) : opts[0]) : undefined)
  const ratio = fit(p.ratio, model.ratios?.filter((r) => /^\d+:\d+$/.test(r)), d.aspect_ratio)
  if (ratio !== undefined) out.ratio = ratio
  if (video) {
    const dur = fit(Number(p.duration), model.durations?.map(Number), Number(d.duration))
    if (dur !== undefined) out.duration = dur
    const res = fit(p.resolution, model.resolutions, d.resolution)
    if (res !== undefined) out.resolution = res
  }
  if (!video && (p.resolution === '4K' || p.resolution === '8K') &&
      !model.resolutions?.some((tier) => tier.toUpperCase() === p.resolution)) out.resolution = '1K'
  const q = fit(p.quality, model.qualities, d.quality)
  if (q !== undefined) out.quality = q
  // Upstream samples this model at 2048. WaveSpeed prices 1k and 2k the same, so a 1K card moves to 2K.
  if (!video && (model.id === MINIMAX_H3_IMAGE || model.id === MINIMAX_H3_IMAGE_EDIT) && p.resolution === '1K') out.resolution = '2K'
  return out
}

/** How many reference images this model takes; extra ones are dropped (with a notice) rather than failing the paid job. */
export function refCap(model: ModelDef | undefined, n: number) {
  const fields = model?.inputs
  const limit = fields?.includes('image') && !fields.includes('images') ? 1 : model?.maxImages
  return limit && n > limit ? limit : null
}
