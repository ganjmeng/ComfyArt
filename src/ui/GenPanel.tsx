import { usd } from '../usd'
import { useEffect, useMemo, useRef, useState } from 'react'
import { useEditor, useValue } from 'tldraw'

import { refKind, thumbUrl, uploadImage, viewUrl, type RefKind } from '../comfy'
import { planStoryboard } from '../agent'
import { baseOf, cardRefConflict, colorsOf, editSizeModel, estimateInputsOf, featureModelsOf, generate, imageReferencePlan, lastFrameOf, motionOf, refsOf, scenesOf, speechOf, targetSize, videoModeOf } from '../generate'
import { canvasPickAtom, fillTarget, isMediaRefs, maxRefsOf, type Target } from '../genInputs'
import { itemImages, libraryAtom } from '../library'
import { filterRefs, modeOf, modesFor, packRefs, refControlsOf, refModeFor, refModesOf, refStrengthsOf } from '../refModes'
import { RefControls } from './RefControls'
import { errorText, jobOf } from '../jobs'
import type { GeneratorShape } from '../shapes/GeneratorShape'
import { adjustForModel, agentModels, AUTO_IMAGE, AUTO_VIDEO, isVideo, modelOf } from '../models'
import { AssetGrid } from './AssetPicker'
import { ColorPicker } from './ColorPicker'
import { AdvancedPill } from './GenAdvanced'
import { ModelPill, SettingsPill, unsupportedEditSize } from './GenSettings'
import { Icons } from './icons'
import { manualModelChoice, type ModelChoice } from '../autoPill'
import { StoryboardEditor } from './StoryboardEditor'
import { Popover } from './Popover'
import { useElementSize, useSelectedGenerator, useSelectionRect } from './selection'
import { t } from '../i18n'
import { isEnter } from './keys'
import { estimateCost, keyStatusAtom, outOfCredit, type Estimate } from '../wavespeedKey'
import { gifSpec } from '../gifFile'
import { svgSpec } from '../svgFile'

const GAP = 12
const EDGE = 8

const TAGS: Record<RefKind, string> = { image: 'genPanel.tagImage', video: 'genPanel.tagVideo', audio: 'genPanel.tagAudio' }

function RefMedia({ src }: { src: string }) {
  const kind = refKind(src)
  if (kind === 'video') return <video src={src} muted preload="metadata" />
  if (kind === 'audio') return <span className="ca-gen__refaudio ca-icon">{Icons.music}</span>
  return <img src={src} alt="" />
}

export function GenPanel({ onError }: { onError: (msg: string) => void }) {
  const editor = useEditor()
  const shape = useSelectedGenerator()
  const rect = useSelectionRect()
  const panel = useRef<HTMLDivElement>(null)
  const prompt = useRef<HTMLTextAreaElement>(null)
  const size = useElementSize(panel, { w: 540, h: 160 })
  const [pick, setPick] = useState<{ to: Target; view: 'menu' | 'assets' | 'library' } | null>(null)
  const [modeOpen, setModeOpen] = useState<number | null>(null)
  const [adjusted, setAdjusted] = useState(false)
  const [smart, setSmart] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const uploadTo = useRef<Target>('ref')
  const running = useValue('gen running', () => !!(shape && jobOf(editor.getShape(shape.id) ?? shape)), [editor, shape])
  const canvasPick = useValue(canvasPickAtom)
  const library = useValue('library images', () => libraryAtom.get().filter((x) => itemImages(x).length), [])

  useEffect(() => { prompt.current?.focus() }, [shape?.id])

  const noCredit = outOfCredit(useValue(keyStatusAtom))
  const estKey = useValue('gen estimate inputs', () => {
    const s = shape && editor.getShape<GeneratorShape>(shape.id)
    const inputs = s ? estimateInputsOf(s) : null
    return inputs ? JSON.stringify(inputs) : ''
  }, [editor, shape?.id])
  const inputs = useMemo(() => estKey ? JSON.parse(estKey) : null, [estKey])
  // A reference can change the route without changing the primary model.
  // Don't quote or submit a different format while the user still sees the old one.
  const sizeModel = shape ? editSizeModel(shape, inputs) : undefined
  const refConflict = shape ? cardRefConflict(shape) : ''
  const sizeConflict = shape ? unsupportedEditSize(shape.props, sizeModel) : ''
  const [estimate, setEstimate] = useState<number | null>(null)
  const [estimated, setEstimated] = useState(false)
  const [estDetail, setEstDetail] = useState<Estimate | null>(null)
  const [unpriced, setUnpriced] = useState(false)  // #159: no price for this tier: no $ number at all
  useEffect(() => {
    setEstimate(null); setUnpriced(false); setEstDetail(null)
    if (!inputs || sizeConflict) return
    let live = true
    // debounced; the backend caches each WaveSpeed quote for 5 minutes
    const timer = setTimeout(() => { estimateCost(inputs).then((e) => {
      if (!live) return
      setEstDetail(e); setEstimate(e?.price ?? null); setEstimated(e?.source === 'estimate'); setUnpriced(e?.source === 'unpriced')
      // #825: same model_choice estimate quotes → confirm → card
      // #953: the backend now derives the source from the current pick and the card's Auto
      // state, so the estimate is authoritative even for the same model id. Writing it keeps
      // a stale Auto record from surviving a manual pick.
      if (e?.model_choice && shape) {
        editor.updateShape<GeneratorShape>({ id: shape.id, type: shape.type, meta: { ...editor.getShape(shape.id)?.meta, modelChoice: e.model_choice } as GeneratorShape['meta'] })
      }
    }).catch(() => {}) }, 300)
    return () => { live = false; clearTimeout(timer) }
  }, [inputs, sizeConflict, editor, shape?.id])
  if (!shape || !rect || running || canvasPick) return null
  const p = shape.props
  const update = (patch: Partial<GeneratorShape['props']>) => {
    const next = { ...p, ...patch }
    if (patch.ratio || patch.cw || patch.ch || patch.resolution || patch.workflow) {
      const [w, h] = targetSize(next)
      Object.assign(next, { w, h })
    }
    editor.updateShape<GeneratorShape>({ id: shape.id, type: shape.type, props: next,
      ...(patch.resolution && shape.meta.editResolution ? { meta: { ...shape.meta, editResolution: null } } : {}),
    })
  }
  // #953: the source follows the user's action, not the model id. A model-menu pick or Auto
  // off is a manual pick even when the id equals the earlier Auto pick; Auto on drops the
  // cached record so the next estimate derives Auto again. The submitted model is unchanged.
  const choiceAfter = (props: Partial<GeneratorShape['props']> = {}, meta: Record<string, unknown> = {}): ModelChoice | null => {
    const next = { ...shape, props: { ...p, ...props }, meta: { ...shape.meta, ...meta } } as GeneratorShape
    const inputs = estimateInputsOf(next)
    const model = inputs && typeof inputs.model === 'string' && inputs.model ? inputs.model : ''
    return model ? manualModelChoice(model) : null
  }
  const video = isVideo(p.workflow)
  const refs = refsOf(shape)
  const vmode = video ? (Array.isArray(shape.meta.scenes) ? 'story' : videoModeOf(shape)) : null
  const maxRefs = maxRefsOf(shape)
  const motion = motionOf(shape)
  const speech = speechOf(shape)
  const modes = refModesOf(shape, refs)
  const strengths = refStrengthsOf(shape, refs)
  const controls = refControlsOf(shape, refs)
  const colors = colorsOf(shape)
  const setMeta = (patch: Record<string, unknown>) => editor.updateShape<GeneratorShape>({ id: shape.id, type: shape.type, meta: { ...shape.meta, ...patch } as GeneratorShape['meta'] })
  const removeRef = (index: number) => {
    setModeOpen(null)
    setMeta(filterRefs(shape, refs, (_, i) => i !== index))
  }
  const setColors = (next: string[]) => setMeta({ colors: next })
  const base = baseOf(shape)
  const last = lastFrameOf(shape)
  const media = isMediaRefs(shape)
  const firstImage = refs.filter((x) => refKind(x) === 'image').slice(0, 1)
  const fill = (to: Target, srcs: string[]) => fillTarget(editor, shape.id, to, srcs)
  const upload = async (files: FileList | null) => {
    const to = uploadTo.current
    const srcs: string[] = []
    for (const f of Array.from(files ?? []).slice(0, to === 'ref' ? undefined : 1)) srcs.push(viewUrl(await uploadImage(f, f.name)))
    await fill(to, srcs)
  }
  const accepts: Partial<Record<Target, string>> = { motion: 'video/*', speech: 'audio/*', ...(media ? { ref: 'image/*,video/*,audio/*' } : {}) }
  const assetKind = (to: Target) => (to === 'motion' ? 'video' : to === 'speech' ? null : to === 'ref' && media ? 'all' : 'image')
  const pickFailed = (e: unknown) => onError(errorText(e))
  const imagePicker = (to: Target, label: string) => {
    const kind = assetKind(to)
    const icon = to === 'motion' ? Icons.video : to === 'speech' ? Icons.music : Icons.image
    return (
      <Popover
        open={pick?.to === to}
        onOpenChange={(o) => setPick(o ? { to, view: 'menu' } : null)}
        contentKey={pick?.to === to ? pick.view : 'menu'}
        trigger={({ toggle }) => (
          <button type="button" className="ca-gen__refadd" title={label} onClick={toggle}>
            <span className="ca-icon">{icon}</span><span>{label}</span>
          </button>
        )}
      >
        {pick?.view === 'assets' && kind ? (
          <div className="ca-menu ca-assets-pop"><AssetGrid only={kind === 'all' ? undefined : kind} onPick={(item) => { setPick(null); fill(to, [item.src]).catch(pickFailed) }} /></div>
        ) : pick?.view === 'library' ? (
          <div className="ca-menu ca-assets-pop ca-libpick">
            {library.map((item) => (
              <div key={item.id}>
                <div className="ca-gen__label">{item.name}</div>
                <div className="ca-assets__grid">
                  {itemImages(item).map((src) => (
                    <button key={src} type="button" className="ca-side__cell" onClick={() => { setPick(null); fill(to, [src]).catch(pickFailed) }}><img src={thumbUrl(src)} alt="" loading="lazy" /></button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="ca-menu">
            <button type="button" className="ca-menu__item" onClick={() => { setPick(null); uploadTo.current = to; if (file.current) { file.current.multiple = to === 'ref'; file.current.accept = accepts[to] ?? 'image/*'; file.current.click() } }}>
              <span className="ca-icon">{Icons.upload}</span><span className="ca-menu__grow">{kind === 'image' ? t('genPanel.uploadImage') : t('genPanel.uploadFile')}</span>
            </button>
            {kind && (
              <button type="button" className="ca-menu__item" onClick={() => setPick({ to, view: 'assets' })}>
                <span className="ca-icon">{Icons.files}</span><span className="ca-menu__grow">{t('genPanel.chooseFromAssets')}</span><span className="ca-icon">{Icons.next}</span>
              </button>
            )}
            {(kind === 'image' || kind === 'all') && library.length > 0 && (
              <button type="button" className="ca-menu__item" onClick={() => setPick({ to, view: 'library' })}>
                <span className="ca-icon">{Icons.folder}</span><span className="ca-menu__grow">{t('genPanel.chooseFromLibrary')}</span><span className="ca-icon">{Icons.next}</span>
              </button>
            )}
            <button type="button" className="ca-menu__item" onClick={() => { setPick(null); canvasPickAtom.set({ id: shape.id, to }) }}>
              <span className="ca-icon">{Icons.select}</span><span className="ca-menu__grow">{t('genPanel.chooseFromCanvas')}</span>
            </button>
          </div>
        )}
      </Popover>
    )
  }
  const slot = (src: string, label: string, clear: () => void, numbered = false) => (
    <span className="ca-gen__ref">
      <RefMedia src={src} />
      {numbered && <span className="ca-gen__refnum">1</span>}
      <span className="ca-gen__refmode">{label}</span>
      <button type="button" title={t('common.remove')} onClick={clear}>{Icons.close}</button>
    </span>
  )

  const story = video && Array.isArray(shape.meta.scenes)
  const scenes = scenesOf(shape)
  const ready = story ? scenes.some((sc) => sc.prompt.trim())
    : vmode === 'motion' ? !!(refs[0] && motion)
      : vmode === 'lipsync' ? !!(refs[0] && speech)
        : !!p.prompt.trim()
  const setScenes = (next: typeof scenes | null) => setMeta({ scenes: next })
  const smartSplit = async () => {
    setSmart(true)
    try {
      const planned = await planStoryboard(scenes.map((sc) => sc.prompt).filter(Boolean).join('\n'))
      if (planned.length) setScenes(planned)
    } catch (e) {
      onError(errorText(e))
    } finally {
      setSmart(false)
    }
  }
  const gifBlocked = !!gifSpec(shape.meta) && (refs.length > 0 || !!base)
  const submit = () => {
    if (!ready || sizeConflict || refConflict) return
    if (gifBlocked) {
      onError(t('imageToolbar.gifUnsupported'))
      return
    }
    generate(editor, shape, onError).catch((e) => onError(errorText(e)))
  }

  const host = editor.getContainer().getBoundingClientRect()
  const left = Math.min(Math.max((rect.l + rect.r) / 2 - size.w / 2, EDGE), host.width - size.w - EDGE)
  // #307: never cover the bottom dock (style/doodle bars can make it taller than 72px)
  const dock = editor.getContainer().querySelector('.ca-dock') as HTMLElement | null
  const dockTop = dock ? dock.getBoundingClientRect().top - host.top : host.height - 80
  const floor = dockTop - GAP - size.h
  const top = Math.max(EDGE, Math.min(rect.b + GAP, floor))
  const model = modelOf(p.workflow) ?? modelOf(video ? AUTO_VIDEO : AUTO_IMAGE)!
  const { picked, offset, overflow } = video || refConflict ? { picked: [], offset: 0, overflow: null } : imageReferencePlan(shape, model)
  const available = modesFor(model)
  const modeFor = (index: number) => refModeFor(model, modes[index])?.id
  const slots = new Map(picked.map((r, i) => [r.index, offset + i + 1]))
  const unusedReason = (index: number) => {
    if (!available.length) return t('genPanel.refNotSupported', model.label)
    if (!modeFor(index)) return t('genPanel.refModeNotSupported', model.label, modeOf(modes[index]).label)
    return overflow != null ? t('genPanel.refsCapped', overflow) : t('genPanel.refUnused')
  }

  return (
    <div ref={panel} className="ca-gen" style={{ left, top }} onPointerDown={(e) => e.stopPropagation()} onWheel={(e) => e.stopPropagation()}>
      <div className="ca-gen__refs">
        {refs.map((src, index) => (
          <span key={index + src} className="ca-gen__ref" data-off={video || slots.has(index) ? undefined : true} title={video || slots.has(index) ? undefined : unusedReason(index)}>
            <RefMedia src={src} />
            {!video && slots.has(index) && <span className="ca-gen__refnum">{slots.get(index)}</span>}
            {media && <span className="ca-gen__refnum">{t(TAGS[refKind(src)], refs.filter((x) => refKind(x) === refKind(src)).indexOf(src) + 1)}</span>}
            <button type="button" title={t('common.remove')} onClick={() => removeRef(index)}>{Icons.close}</button>
            {!video && !available.length && <span className="ca-gen__refmode">{t('genPanel.refUnused')}</span>}
            {!video && available.length > 0 && (
              <Popover
                open={modeOpen === index}
                onOpenChange={(o) => setModeOpen(o ? index : null)}
                trigger={({ toggle }) => <span className="ca-gen__refmode" onClick={toggle}>{slots.has(index) ? modeOf(modeFor(index)).label : t('genPanel.refUnused')}</span>}
              >
                <div className="ca-menu ca-refmodes">
                  {[t('common.reference'), t('refModes.structure'), t('refModes.color')].map((group) => available.some((m) => m.group === group) && (
                    <div key={group}>
                      <div className="ca-gen__label">{group}</div>
                      {available.filter((m) => m.group === group).map((m) => (
                        <button key={m.id} type="button" className="ca-menu__item" onClick={() => setMeta({ refModes: packRefs(refs, modes.map((mode, i) => i === index ? m.id : mode)) })}>
                          <span className="ca-menu__grow">{m.label}</span>
                          {modeFor(index) === m.id && <span className="ca-icon">{Icons.check}</span>}
                        </button>
                      ))}
                    </div>
                  ))}
                  {model.control && modeOf(modeFor(index)).control && (
                    <>
                      <label className="ca-panel__row">
                        <span>{t('genPanel.referenceStrength')}</span>
                        <input type="range" min={10} max={150} value={strengths[index]} onChange={(e) => setMeta({ refStrengths: packRefs(refs, strengths.map((v, i) => i === index ? Number(e.target.value) : v)) })} />
                        <span className="ca-panel__val">{strengths[index]}</span>
                      </label>
                      <RefControls src={src} mode={modeOf(modeFor(index))} value={controls[index]} onChange={(c) => setMeta({ refControls: packRefs(refs, controls.map((v, i) => i === index ? c : v)) })} onError={onError} />
                    </>
                  )}
                </div>
              </Popover>
            )}
          </span>
        ))}
        {refs.length < maxRefs && (video || available.length > 0) && imagePicker('ref', media ? t('genPanel.addReference')
          : vmode === 'motion' ? t('genPanel.character')
            : vmode === 'lipsync' ? t('genPanel.portrait')
              : video ? t('genPanel.firstFrame') : t('genPanel.referenceImage'))}
        {!video && (
          <div className="ca-gen__colors">
            {colors.map((c, i) => (
              <span key={i} className="ca-gen__color">
                <ColorPicker value={c} title={t('genPanel.colorReference')} onChange={(v) => setColors(colors.map((x, j) => (j === i ? v : x)))} />
                <button type="button" title={t('common.remove')} onClick={() => setColors(colors.filter((_, j) => j !== i))}>{Icons.close}</button>
              </span>
            ))}
            <button type="button" className="ca-gen__refadd" title={t('genPanel.colorReference')} onClick={() => setColors([...colors, '#1E88E5'])}>
              <span className="ca-icon">{Icons.palette}</span><span>{t('genPanel.colorReference')}</span>
            </button>
          </div>
        )}
        {vmode === 'frames' && (last ? slot(last, t('genPanel.lastFrame'), () => setMeta({ lastFrame: null })) : imagePicker('last', t('genPanel.lastFrame')))}
        {vmode === 'motion' && (motion ? slot(motion, t('genPanel.motionVideo'), () => setMeta({ motion: null })) : imagePicker('motion', t('genPanel.motionVideo')))}
        {vmode === 'lipsync' && (speech ? slot(speech, t('genPanel.speechAudio'), () => setMeta({ speech: null })) : imagePicker('speech', t('genPanel.speechAudio')))}
        {!video && (base ? slot(base.src, t('genPanel.baseImage'), () => setMeta({ base: null }), offset === 1) : imagePicker('base', t('genPanel.baseImage')))}
        <input ref={file} type="file" accept="image/*" hidden onChange={(e) => { void upload(e.target.files).catch((err) => onError(String(err))); e.target.value = '' }} />
      </div>
      {video && (
        <div className="ca-panel__chips ca-gen__modes">
          <button type="button" className="ca-panel__chip" data-on={vmode === 'frames' || undefined} onClick={() => setMeta({ scenes: null, videoMode: null, refs: firstImage })}>{t('genPanel.firstLastFrame')}</button>
          <button type="button" className="ca-panel__chip" data-on={media || undefined} onClick={() => setMeta({ scenes: null, videoMode: 'refs', lastFrame: null })}>{t('genPanel.referenceToVideo')}</button>
          <button type="button" className="ca-panel__chip" data-on={vmode === 'motion' || undefined} onClick={() => setMeta({ scenes: null, videoMode: 'motion', lastFrame: null, refs: firstImage })}>{t('genPanel.motionControl')}</button>
          <button type="button" className="ca-panel__chip" data-on={vmode === 'lipsync' || undefined} onClick={() => setMeta({ scenes: null, videoMode: 'lipsync', lastFrame: null, refs: firstImage })}>{t('genPanel.lipSync')}</button>
          <button type="button" className="ca-panel__chip" data-on={story || undefined} onClick={() => setMeta({ videoMode: null, scenes: scenes.length ? scenes : [{ prompt: p.prompt, duration: p.duration }] })}>{t('genPanel.storyboard')}</button>
        </div>
      )}
      {base && !video && (
        <label className="ca-panel__row"><span>{t('genPanel.strength')}</span><input type="range" min={10} max={100} value={base.strength} onChange={(e) => setMeta({ strength: Number(e.target.value) })} /><span className="ca-panel__val">{base.strength}</span></label>
      )}
      {story ? <StoryboardEditor scenes={scenes} onChange={setScenes} onSmart={() => void smartSplit()} smartBusy={smart} /> : <textarea
        ref={prompt}
        className="ca-gen__prompt"
        value={p.prompt}
        placeholder={t('genPanel.whatDoYouWantTo')}
        onChange={(e) => update({ prompt: e.target.value })}
        onKeyDown={(e) => {
          e.stopPropagation()
          if (isEnter(e) && !e.shiftKey) {
            e.preventDefault()
            submit()
          }
        }}
      />}
      {(refConflict || sizeConflict || adjusted || overflow != null || gifBlocked) && (
        <div className="ca-gen__notice" role="status" data-testid={gifBlocked ? 'gif-still-unsupported' : 'gen-notice'}>
          {[refConflict, sizeConflict && t('genPanel.editSize', sizeConflict), gifBlocked && t('imageToolbar.gifUnsupported'), adjusted && t('genPanel.adjusted'), overflow != null && t('genPanel.refsCapped', overflow)].filter(Boolean).join(' · ')}
        </div>
      )}
      <div className="ca-gen__foot">
        <SettingsPill p={p} video={video} quality={!!model.steps} tiers={model.qualities} caps={sizeModel ?? model} update={update} complexities={model.complexities} complexity={typeof shape.meta.complexity === 'string' ? shape.meta.complexity : ''} onComplexity={(c) => setMeta({ complexity: c || null })} gif={gifSpec(shape.meta)} onGif={(g) => setMeta({ gif: g, ...(g ? { svg: null } : {}) })} svg={svgSpec(shape.meta)} onSvg={(s) => { setMeta({ svg: s, ...(s ? { gif: null } : {}) }); if (s) update({ count: 1 }) }} />
        <AdvancedPill shape={shape} model={model} setMeta={setMeta} />
        <div className="ca-gen__spacer" />
        <ModelPill video={video} model={model} picks={featureModelsOf(shape)}
          onPick={(f, id) => {
            if (f !== 'text_to_image' && f !== 'text_to_video') {
              const featureModels = { ...featureModelsOf(shape), [f]: id }
              setMeta({ featureModels, modelChoice: choiceAfter({}, { featureModels }) })
              return
            }
            const patch = adjustForModel(p, modelOf(id), video)
            setAdjusted(Object.keys(patch).length > 0)
            update({ workflow: id, ...patch })
            // #953: the user picked this model: drop the old Auto/skill record and record a manual source.
            setMeta({ modelChoice: choiceAfter({ workflow: id, ...patch }) })
          }}
          onAuto={(on) => {
            const id = on ? (video ? AUTO_VIDEO : AUTO_IMAGE) : agentModels(video)[0].id
            const patch = adjustForModel(p, modelOf(id), video)
            setAdjusted(Object.keys(patch).length > 0)
            update({ workflow: id, ...patch })
            // #953: Auto on re-derives the source from the estimate; Auto off makes the shown model manual.
            setMeta({
              ...(on ? { featureModels: {} } : {}),
              modelChoice: on ? null : choiceAfter({ workflow: id, ...patch }),
            })
          }} />
        {unpriced && estimate == null && <span className="ca-gen__est" data-testid="ws-estimate" title={t('wsKey.unpriced')}>{t('wsKey.unpricedTag')}</span>}
        {estimate != null && <span className="ca-gen__est" data-testid="ws-estimate" title={[estDetail?.provider && estDetail?.model ? `${estDetail.provider}/${estDetail.model}` : estDetail?.model, estimated ? t('wsKey.estimated', `$${estimate}`) : t('wsKey.estimate', `$${estimate}`), estDetail?.tier].filter(Boolean).join(' · ')}>{`${estimated ? `${t('wsKey.estimatedTag')} ` : ''}≈$${usd(estimate)}${estDetail?.tier ? ` · ${estDetail.tier}` : ''}`}</span>}
        <button type="button" className="ca-gen__send" disabled={!ready || noCredit || !!sizeConflict || !!refConflict} title={noCredit ? t('wsKey.needCredit') : estimate != null ? `${t('common.generate')} · ${t('wsKey.estimate', `$${estimate}`)}` : t('common.generate')} onClick={submit}>
          <span className="ca-icon">{Icons.send}</span>
        </button>
      </div>
    </div>
  )
}
