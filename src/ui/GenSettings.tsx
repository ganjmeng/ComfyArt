import { useCallback, useEffect, useState } from 'react'

import { DURATIONS, extraImageRatios, QUALITIES, RATIOS, RESOLUTIONS, SHOTS, STYLES, VIDEO_RATIOS, VIDEO_RESOLUTIONS, videoResolution } from '../genOptions'
import { clampFrameCount, clampFrameMs, type GifSpec } from '../gifFile'
import type { SvgSpec } from '../svgFile'
import { FEATURE_MODELS, IMAGE_FEATURES, type ModelDef, VIDEO_FEATURES } from '../models'
import type { GeneratorShape } from '../shapes/GeneratorShape'
import { Chips } from './Chips'
import { t } from '../i18n'
import { Icons } from './icons'
import { Popover } from './Popover'
import { Tip } from './Tip'

const COUNTS = [1, 2, 3, 4]
const imageResolutions = (model?: ModelDef) => {
  const tiers = model?.resolutions?.map((tier) => tier.toUpperCase())
  return tiers?.includes('8K') ? [...tiers.filter((t) => /^[1248]K$/.test(t)), 'custom'] : RESOLUTIONS
}

// A fallback menu is not a provider constraint. Only declared presets can
// conflict when a temporary reference changes the edit model.
export function unsupportedEditSize(p: GeneratorShape['props'], edit?: ModelDef) {
  if (!edit || p.resolution === 'custom') return ''
  const tiers = edit.resolutions?.map((r) => r.toUpperCase()).filter((r) => /^[1248]K$/.test(r))
  const ratios = edit.ratios?.filter((r) => /^[1-9]\d*:[1-9]\d*$/.test(r))
  return [
    tiers?.length && !tiers.includes(p.resolution) && p.resolution,
    ratios?.length && !ratios.includes(p.ratio) && p.ratio,
  ].filter(Boolean).join(' · ')
}

const RES_LABELS: Record<string, string> = { '1K': '1K', '2K': '2K', custom: t('common.custom') }

function Dim({ label, value, onCommit }: { label: string; value: number; onCommit: (v: number) => void }) {
  const commit = (input: HTMLInputElement) => {
    const v = Math.round(Number(input.value))
    const next = input.value.trim() && Number.isFinite(v) ? Math.min(4096, Math.max(64, v)) : value
    input.value = String(next)
    if (next !== value) onCommit(next)
  }
  return (
    <label className="ca-num"><span>{label}</span><input key={value} type="number" min={64} max={4096} defaultValue={value} onBlur={(e) => commit(e.currentTarget)} onKeyDown={(e) => { e.stopPropagation(); if (e.key === 'Enter') e.currentTarget.blur() }} /></label>
  )
}

function RatioShape({ ratio }: { ratio: string }) {
  const [a, b] = ratio.split(':').map(Number)
  const k = 14 / Math.max(a, b)
  return <span className="ca-gen__shape" style={{ width: a * k, height: b * k }} />
}

/** #159: the video tier shown is the one written to the shape, quoted and submitted. */
export const shownVideoRes = (p: GeneratorShape['props'], caps?: ModelDef) => videoResolution(p.resolution, caps?.resolutions, caps?.defaults?.resolution)

export function settingsSummary(p: GeneratorShape['props'], video: boolean, caps?: ModelDef) {
  if (video) return `${p.ratio} · ${p.duration}s · ${shownVideoRes(p, caps)}${p.style ? ` · ${SHOTS.find(([k]) => k === p.style)?.[1]}` : ''}`
  const size = p.resolution === 'custom' ? `${p.cw}×${p.ch}` : `${p.resolution} · ${p.ratio}`
  return t('genSettings.summary', size, p.count, p.transparent ? t('genSettings.transparent') : '')
}

type Update = (patch: Partial<GeneratorShape['props']>) => void

export function SettingsPill({ p, video, quality, tiers, caps, update, align, within, side = 'top', complexities, complexity, onComplexity, gif, onGif, svg, onSvg }: { p: GeneratorShape['props']; video: boolean; quality: boolean; tiers?: string[]; caps?: ModelDef; update: Update; align?: 'start' | 'end'; within?: string; side?: 'top' | 'bottom'; complexities?: string[]; complexity?: string; onComplexity?: (v: string) => void; gif?: GifSpec | null; onGif?: (next: GifSpec | null) => void; svg?: SvgSpec | null; onSvg?: (next: SvgSpec | null) => void }) {
  const [open, setOpen] = useState(false)
  // #159: write the displayed video tier back, so the quote and the submit use what the card shows
  const vres = video ? shownVideoRes(p, caps) : null
  useEffect(() => { if (vres && vres !== p.resolution) update({ resolution: vres }) }, [vres, p.resolution]) // eslint-disable-line react-hooks/exhaustive-deps
  // #250: a narrow composer bar drops the trailing part ("1K · 1:1 · 1 image(s)" → "1K · 1:1"); the full text stays in the tooltip
  const full = settingsSummary(p, video, caps)
  const short = video ? `${p.ratio} · ${p.duration}s` : p.resolution === 'custom' ? `${p.cw}×${p.ch}` : `${p.resolution} · ${p.ratio}`
  const rest = full.startsWith(short) && full.length > short.length ? full.slice(short.length) : ''
  return (
    <Popover open={open} onOpenChange={setOpen} side={side} align={align} within={within} viewportCap={side === 'bottom'} trigger={({ open: o, toggle }) => (
      <button type="button" className="ca-gen__pill" data-pill="settings" data-open={o || undefined} title={full} onClick={toggle}><span className="ca-icon ca-gen__pillicon">{Icons.adjust}</span><span className="ca-gen__pilltext">{rest ? <>{short}<span className="ca-gen__pillmore">{rest}</span></> : full}</span><span className="ca-gen__chev">{Icons.chevron}</span></button>
    )}>
      <GenSettings p={p} video={video} quality={quality} tiers={tiers} caps={caps} update={update} complexities={complexities} complexity={complexity} onComplexity={onComplexity} gif={gif} onGif={onGif} svg={svg} onSvg={onSvg} />
    </Popover>
  )
}

/**
 * Generator model menu (#95), in the upstream model-preferences style: an Auto switch (on by default; the
 * agent / feature default picks and the list is greyed), per-feature tabs and a flat list of name + one-line
 * description. The cost is only shown next to send. Quality tiers appear in the settings once a model is picked.
 */
export function ModelPill({ video, model, picks, onPick, onAuto, align = 'end', within, side = 'top' }: {
  video: boolean; model: ModelDef; picks?: Record<string, string>; align?: 'start' | 'end'; within?: string; side?: 'top' | 'bottom'
  onPick: (feature: string, id: string) => void; onAuto: (on: boolean) => void
}) {
  const [open, setOpen] = useState(false)
  // without picks (chat composer) only the main feature's tab is shown
  const all = video ? VIDEO_FEATURES : IMAGE_FEATURES
  const tabs = picks ? all : all.slice(0, 1)
  const [tab, setTab] = useState(tabs[0])
  const feature = tabs.includes(tab) ? tab : tabs[0]
  const auto = !!model.auto
  const list = FEATURE_MODELS[feature] ?? []
  const current = feature === tabs[0] ? model.id : picks?.[feature] ?? list[0]?.id
  // keep the selected row in view when the (scrolling) menu opens
  const selected = useCallback((el: HTMLElement | null) => el?.scrollIntoView({ block: 'nearest' }), [])
  return (
    <Popover open={open} onOpenChange={setOpen} side={side} align={align} within={within} viewportCap={side === 'bottom'} trigger={({ open: o, toggle }) => (
      // #287 final spec: 32x32 icon button (fixed cube), hover tip 模型偏好 · <model> / 自动
      <Tip label={`${t('modelPrefs.modelPreferences')} · ${auto ? t('common.auto') : model.label}`}>
        <button type="button" className="ca-bar__btn ca-bar__btn--icon ca-modelbtn" data-pill="model" data-auto={auto || undefined} data-open={o || undefined} data-model={model.id} aria-label={`${t('modelPrefs.modelPreferences')} · ${auto ? t('common.auto') : model.label}`} onClick={toggle}>
          <span className="ca-icon">{Icons.cube}</span>
        </button>
      </Tip>
    )}>
      <div className="ca-menu ca-modelprefs ca-models" data-testid="model-menu">
        <div className="ca-modelprefs__head">
          <span className="ca-menu__grow">{t('genPanel.model')}</span>
          <span className="ca-chat__hint">{t('common.auto')}</span>
          <button type="button" className="ca-switch" role="switch" aria-checked={auto} data-on={auto || undefined} onClick={() => onAuto(!auto)}><span /></button>
          <span className="ca-switch__state" data-on={auto || undefined}>{auto ? t('common.on') : t('common.off')}</span>
        </div>
        <div className="ca-panel__chips">
          {tabs.map((f) => <button key={f} type="button" className="ca-panel__chip" data-on={f === feature || undefined} onClick={() => setTab(f)}>{t(`genPanel.feature.${f}`)}</button>)}
        </div>
        {auto && <div className="ca-chat__hint">{t('genPanel.autoDesc')}</div>}
        <div className="ca-models__list" data-auto={auto || undefined} aria-disabled={auto}>
          {list.map((m) => {
            const on = !auto && m.id === current
            return (
              <button key={m.id} ref={on ? selected : undefined} type="button" className="ca-menu__item ca-modelprefs__row" title={m.id} disabled={auto} aria-disabled={auto} data-on={on || undefined} onClick={() => { onPick(feature, m.id); if (feature === tabs[0]) setOpen(false) }}>
                <span className="ca-menu__grow ca-model"><span>{m.label}</span><span className="ca-model__desc">{m.desc}</span></span>
                {on && <span className="ca-icon">{Icons.check}</span>}
              </button>
            )
          })}
        </div>
      </div>
    </Popover>
  )
}

function GifFrames({ gif, onGif }: { gif: GifSpec; onGif: (next: GifSpec | null) => void }) {
  const frames = clampFrameCount(gif.frame_count)
  const ms = clampFrameMs(gif.frame_duration_ms)
  useEffect(() => {
    if (gif.frame_count === frames && gif.frame_duration_ms === ms) return
    onGif({ ...gif, frame_count: frames, frame_duration_ms: ms })
  }, [gif, frames, ms, onGif])
  return (
    <>
      <div className="ca-style__row">
        <label className="ca-num"><span>{t('gen.frameCount')}</span><input type="number" min={2} max={16} value={frames} onChange={(e) => onGif({ ...gif, frame_count: clampFrameCount(e.target.value) })} /></label>
        <label className="ca-num"><span>{t('gen.frameDuration')}</span><input type="number" min={20} max={2000} value={ms} onChange={(e) => onGif({ ...gif, frame_duration_ms: clampFrameMs(e.target.value) })} /></label>
      </div>
      <div className="ca-chat__hint">{t('genSettings.gifNote')}</div>
    </>
  )
}

export function GenSettings({ p, video, quality, tiers, caps, update, complexities, complexity = '', onComplexity, gif, onGif, svg, onSvg }: { p: GeneratorShape['props']; video: boolean; quality: boolean; tiers?: string[]; caps?: ModelDef; update: Update; complexities?: string[]; complexity?: string; onComplexity?: (v: string) => void; gif?: GifSpec | null; onGif?: (next: GifSpec | null) => void; svg?: SvgSpec | null; onSvg?: (next: SvgSpec | null) => void }) {
  // only what the selected model's schema accepts (#95); no enum in the schema means the full list
  const only = <T,>(all: T[], ok?: T[]) => (ok?.length ? all.filter((v) => ok.map(String).includes(String(v))) : all)
  const ratios = only(video ? VIDEO_RATIOS : [...RATIOS, ...extraImageRatios(caps)], caps?.ratios)
  const shownRatios = ratios.length ? ratios : (video ? VIDEO_RATIOS : RATIOS)
  const durations = only(DURATIONS, caps?.durations)
  return (
    <div className="ca-menu ca-gen__settings">
      <div className="ca-gen__title">{video ? t('genSettings.videoSettings') : t('genSettings.imageSettings')}</div>
      {!video && (
        <>
          <div className="ca-gen__label">{t('genSettings.resolution')}</div>
          <Chips value={p.resolution} options={imageResolutions(caps).map((r) => [r, RES_LABELS[r] ?? r] as [string, string])} onPick={(r) => update({ resolution: r })} gen />
          {p.resolution === 'custom' && (
            <div className="ca-style__row">
              <Dim label="W" value={p.cw} onCommit={(cw) => update({ cw })} />
              <Dim label="H" value={p.ch} onCommit={(ch) => update({ ch })} />
            </div>
          )}
        </>
      )}
      {(video || p.resolution !== 'custom') && (
        <>
          <div className="ca-gen__label">{t('genSettings.aspectRatio')}</div>
          <div className="ca-gen__ratios">
            {shownRatios.map((r) => (
              <button key={r} type="button" className="ca-gen__ratio" data-on={p.ratio === r || undefined} onClick={() => update({ ratio: r })}>
                <RatioShape ratio={r} />
                <span>{r}</span>
              </button>
            ))}
          </div>
        </>
      )}
      {video && (
        <>
          <div className="ca-gen__label">{t('genSettings.resolution')}</div>
          <Chips value={shownVideoRes(p, caps)} options={(caps?.resolutions?.length ? caps.resolutions.map(String) : VIDEO_RESOLUTIONS).map((r) => [r, r] as [string, string])} onPick={(r) => update({ resolution: r })} gen />
        </>
      )}
      <div className="ca-gen__label">{video ? t('common.duration') : t('genSettings.count')}</div>
      {video
        ? <Chips value={p.duration} options={(durations.length ? durations : DURATIONS).map((d) => [d, `${d}s`] as [number, string])} onPick={(d) => update({ duration: d })} gen />
        : <Chips value={svg ? 1 : p.count} options={(svg ? [1] : COUNTS).map((n) => [n, String(n)] as [number, string])} onPick={(n) => update({ count: svg ? 1 : n })} gen />}
      {video && (
        <>
          <div className="ca-gen__label">{t('genSettings.cameraMotion')}</div>
          <Chips value={p.style} options={SHOTS.map(([k, label]) => [k, label] as [string, string])} onPick={(s) => update({ style: s })} gen />
        </>
      )}
      {!video && (
        <>
          {quality && (
            <>
              <div className="ca-gen__label">{t('genSettings.quality')}</div>
              <Chips value={p.quality} options={QUALITIES} onPick={(q) => update({ quality: q })} gen />
            </>
          )}
          {!!tiers?.length && (
            <>
              <div className="ca-gen__label">{t('genPanel.tiers')}</div>
              <Chips value={p.quality} options={tiers.map((q) => [q, q[0].toUpperCase() + q.slice(1)] as [string, string])} onPick={(q) => update({ quality: q })} gen />
            </>
          )}
          {!!complexities?.length && onComplexity && (
            <>
              <div className="ca-gen__label">{t('genSettings.complexity')}</div>
              <Chips value={complexity} options={[['', t('common.default')], ...complexities.map((c) => [c, c[0].toUpperCase() + c.slice(1)] as [string, string])]} onPick={onComplexity} gen />
              <div className="ca-chat__hint">{t('genSettings.complexityHint')}</div>
            </>
          )}
          {(!!caps?.outputFormats?.includes('gif') || !!caps?.outputFormats?.includes('svg')) && (onGif || onSvg) && (
            <>
              <div className="ca-gen__label">{t('genSettings.format')}</div>
              <Chips value={gif ? 'gif' : svg ? 'svg' : ''} options={[['', t('common.default')], ...(caps?.outputFormats?.includes('gif') ? [['gif', t('gen.outputGif')] as [string, string]] : []), ...(caps?.outputFormats?.includes('svg') ? [['svg', t('gen.outputSvg')] as [string, string]] : [])]} onPick={(v) => {
                if (v === 'gif') { onSvg?.(null); onGif?.({ output_format: 'gif', frame_count: gif?.frame_count ?? 9, frame_duration_ms: gif?.frame_duration_ms ?? 200 }) }
                else if (v === 'svg') { onGif?.(null); onSvg?.({ output_format: 'svg', n: 1 }); update({ count: 1 }) }
                else { onGif?.(null); onSvg?.(null) }
              }} gen />
              {gif && onGif && <GifFrames gif={gif} onGif={onGif} />}
              {svg && (
                <>
                  <div className="ca-chat__hint" data-testid="gen-svg-preview-hint">{t('gen.svgPreviewHint')}</div>
                  <div className="ca-chat__hint">{t('genSettings.svgNote')}</div>
                </>
              )}
            </>
          )}
          <div className="ca-gen__label">{t('refModes.style')}</div>
          <Chips value={p.style} options={STYLES.map(([k, label]) => [k, label] as [string, string])} onPick={(s) => update({ style: s })} gen />
          <label className="ca-panel__row ca-gen__toggle"><span>{t('genSettings.transparentBackground')}</span><input type="checkbox" checked={p.transparent} onChange={(e) => update({ transparent: e.target.checked })} /></label>
        </>
      )}
    </div>
  )
}
