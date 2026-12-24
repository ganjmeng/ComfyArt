import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useValue, type Editor, type TLShapeId } from 'tldraw'

import { agentModeAtom, attachProjectReference, availableDraftReferences, DOC_ACCEPT, docsAtom, draftAtom, eachLine, eachRuns, extraRefsAtom, looseRefsAtom, generateDirect, isRefShape, kitsAtom, refKindOf, sendToAgent, srcOf, uploadRefs, type RefShape } from '../agent'

import { keyMissing, keySettingsOpenAtom, keyStatusAtom, refreshKeyStatus } from '../wavespeedKey'
import { EachButton, EachRole, useEach } from './EachToggle'
import { RefFrameButton } from './RefFrameButton'
import { listAssets, placeAsset, prepareLibraryReference, type AssetItem } from '../assets'
import { imageUrl } from '../comfy'
import { BUILTIN_AGENT, botEnabledAtom, chatIdAtom, llmSourceAtom, loadProviders, loadSettings, messagesAtom, providerLabel, providersStateAtom, settingsAtom, stopTurn } from '../bot'
import { errorText } from '../jobs'
import { readLocal } from '../localPrefs'
import { currentProject } from '../notices'
import { KIND_LABELS, libraryAtom } from '../library'
import type { AudioShape } from '../shapes/EmbedShapes'
import { createSkill, loadListedSkills, skillAtom, skillCreatorAtom, skillNoticeAtom, type Skill } from '../skills'
import { endSkillLinkRestore, persistSkillLinkRestore } from '../home/skillLinkSession'
import { captureReferenceDraftRecovery } from '../projectReferenceDraft'
import { AssetGrid } from './AssetPicker'
import { schedulesOpenAtom } from '../schedules'
import { AgentExtras, AgentItems, shortLabel, useCurrentAgent } from './AgentPicker'
import { llmSourceLabel } from './llmProviders'
import { AgentLogo } from './agentLogos'
import { Icons } from './icons'
import { SkillChip, chipBackspace } from './SkillChip'
import { ModelPrefs } from './ModelPrefs'
import { DirectPills } from './DirectPills'
import { ComposerSlot, useSlot } from './ComposerSlot'
import { ArtiMascot } from './ArtiMascot'
import { SkillForm, skillsOpenAtom } from './SkillsDialog'
import { MODE_OPTIONS, modeOf } from './modeOptions'
import { Popover } from './Popover'
import { t } from '../i18n'
import { mergeRefIds, referenceSourceKey, removeRefId } from '../refDedupe'
import { uuid } from '../id'
import { isEnter } from './keys'
import { IMAGE_MODELS } from '../models'
import { projectReferences, referenceKey, referenceName } from '../projectReferences'
import { revealPreparedReferences, sideAtom } from './SidePanel'

const REVIEW_PROMPT = t('composer.canvasReviewUseGetCanvas')
const SKILL_PROMPT = t('composer.turnTheApproachCompletedIn')

export const FILE_ACCEPT = `image/*,video/*,audio/*,${DOC_ACCEPT}`

/** #362: @ menu shows ≤N rows per group before … More (reference density). */
const AT_GROUP_LIMIT = 3
/** #763: @ Model group shows the first tiers, then More expands in place. */
const AT_MODEL_LIMIT = 3
/** #362 SHOULD: collapse individual capsules when selection exceeds this. */
const CAPSULE_SUMMARY_AT = 10


function imageName(editor: Editor, s: RefShape) {
  if (refKindOf(s) === 'audio') return (s as AudioShape).props.name || t('composer.audio')
  const v = s as Exclude<RefShape, AudioShape>
  const asset = v.props.assetId ? editor.getAsset(v.props.assetId) : null
  return (asset?.type === v.type && asset.props.name) || (v.type === 'video' ? t('common.video') : t('common.image'))
}

function truncateLabel(name: string, max = 8) {
  const chars = [...name]
  return chars.length > max ? `${chars.slice(0, max).join('')}…` : name
}

function RefThumb({ editor, s }: { editor: Editor; s: RefShape }) {
  const kind = refKindOf(s)
  if (kind === 'audio') return <span className="ca-icon">{Icons.music}</span>
  return kind === 'video' ? <video src={srcOf(editor, s) ?? ''} muted preload="metadata" /> : <img src={imageUrl(srcOf(editor, s) ?? '')} alt="" />
}

/** #250: how far the composer bar has to fold so +, voice and send stay inside it.
 *  0 full · 1 settings drops its tail ("1K · 1:1") · 2 settings icon only · 3 model icon only (the mode button always keeps its text).
 *  The group never squeezes its buttons (no cut-off text); it folds one step at a time until nothing overflows. */
function useFootFit(dep: unknown) {
  const ref = useRef<HTMLDivElement>(null)
  const [fit, setFit] = useState(0)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const ro = new ResizeObserver(() => setWidth(Math.round(el.clientWidth)))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  useLayoutEffect(() => { setFit(0) }, [width, dep])
  useLayoutEffect(() => {
    const mid = ref.current?.querySelector('.ca-composer__mid')
    if (mid && fit < 3 && mid.scrollWidth > mid.clientWidth) setFit(fit + 1)
  })
  return { ref, fit }
}

export function Composer({ editor, busy, onError }: { editor: Editor; busy: boolean; onError: (msg: string) => void }) {
  const started = useValue('chat started', () => messagesAtom.get().length > 0, [])
  const draft = useValue(draftAtom)
  const mode = useValue(agentModeAtom)
  const enabled = useValue(botEnabledAtom)
  const agentOff = mode === 'agent' && enabled === false
  const listLoading = useValue('agent list loading', () => providersStateAtom.get().state === 'loading', [])
  const agentLoading = mode === 'agent' && listLoading  // #294: no sending to an Agent until the list has arrived
  const skill = useValue(skillAtom)
  const skillNotice = useValue(skillNoticeAtom)  // #673
  const skillCreator = useValue(skillCreatorAtom)
  const extra = useValue(extraRefsAtom)
  const draftRefs = useValue(looseRefsAtom)  // #644: composer-only refs, no canvas shape
  const preparedRefs = useValue('project references', () => projectReferences(editor), [editor])
  const loose = availableDraftReferences(draftRefs, preparedRefs)
  const kits = useValue(kitsAtom)
  const library = useValue(libraryAtom)
  const docs = useValue(docsAtom)
  const selected = useValue('selected media', () => editor.getSelectedShapes().filter(isRefShape), [editor])
  const images = useValue('canvas media', () => editor.getCurrentPageShapes().filter(isRefShape), [editor])
  const [menu, setMenu] = useState<'plus' | 'skills' | 'assets' | 'mode' | 'create' | null>(null)
  const [skills, setSkills] = useState<Skill[]>([])
  const [atAssets, setAtAssets] = useState<AssetItem[]>([])
  const [atAllProject, setAtAllProject] = useState(false)
  const [atAllModels, setAtAllModels] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const [hidden, setHidden] = useState<TLShapeId[]>([])
  const [drop, setDrop] = useState(false)
  const each = useEach()
  // #250 v2: one action slot on the right. Empty input → voice (waveform); text or an attached image → send (↑).
  // Whitespace-only counts as empty. The slot does not flip while an IME is composing, and stays on voice while recording.
  const [composing, setComposing] = useState(false)
  const content = !!draft.trim()
  const foot = useFootFit(`${mode}|${draft.length > 0}`)

  // #389: selected + @-mentioned → one chip per shape id
  const looseSources = new Set(loose.map((item) => referenceSourceKey(item.src)))
  const hasLooseSource = (shape: RefShape) => {
    const src = srcOf(editor, shape)
    return src !== null && looseSources.has(referenceSourceKey(src))
  }
  const refs = mergeRefIds(selected.map((s) => s.id), hidden, extra)
    .map((id) => selected.find((s) => s.id === id) ?? editor.getShape(id))
    .filter((s): s is RefShape => !!s && isRefShape(s) && !hasLooseSource(s))
  // #710: selected reference images use the same image-N chip text as the user bubble.
  const refChipLabel = (r: RefShape) => {
    if (refKindOf(r) !== 'image') return truncateLabel(imageName(editor, r))
    const at = refs.filter((x) => refKindOf(x) === 'image').indexOf(r)
    return `image-${loose.length + at + 1}`
  }
  const slash = /^\/(\S*)$/.exec(draft)
  const at = /(?:^|\s)@(\S*)$/.exec(draft)

  useEffect(() => {
    if (menu === 'skills' || slash) void loadListedSkills().then(setSkills)
  }, [menu, !!slash])

  // Load library results for @. The prepared references and canvas do not depend on this request.
  useEffect(() => {
    if (!at) {
      setAtAssets([])
      setAtAllProject(false)
      setAtAllModels(false)
      return
    }
    let alive = true
    void listAssets('input,output', at[1] || '')
      .then((page) => { if (alive) setAtAssets(page.items) })
      .catch(() => { if (alive) setAtAssets([]) })
    return () => { alive = false }
  }, [!!at, at?.[1]])

  useEffect(() => {
    setHidden((h) => h.filter((id) => selected.some((s) => s.id === id)))
  }, [selected])

  // #725: while a skill-link restore is active, keep draft + composer refs + skill across refresh
  useEffect(() => { persistSkillLinkRestore() }, [draft, loose, skill, skillNotice])


  const addRef = (id: TLShapeId) => {
    setHidden((h) => h.filter((x) => x !== id))
    extraRefsAtom.set([...extraRefsAtom.get().filter((x) => x !== id), id])
  }
  const removeRef = (id: TLShapeId) => {
    const next = removeRefId(id, selected.map((s) => s.id), hidden, extraRefsAtom.get())
    extraRefsAtom.set(next.extra)
    setHidden(next.hidden)
  }
  const useSkill = (s: Skill) => { skillNoticeAtom.set(null); skillAtom.set(s); setMenu(null); if (slash) draftAtom.set('') }

  const fail = (e: unknown) => onError(errorText(e))
  const upload = (files: File[]) => uploadRefs(editor, files).then(revealPreparedReferences).catch(fail)
  const pickAsset = async (item: AssetItem) => {
    if (mode === 'agent' && item.kind === 'image') {
      const original = prepareLibraryReference(editor, item)
      attachProjectReference(original, { keepExistingPurposeFrom: projectReferences(editor) })
      revealPreparedReferences(true)
      return
    }
    addRef(await placeAsset(editor, item))
  }
  const openReferences = () => { setMenu(null); sideAtom.set('references') }
  const imageFiles = (list: DataTransfer) => Array.from(list.files)
  const { showSend, setVoice } = useSlot(content || refs.length > 0 || loose.length > 0, composing)
  // Invalidate a pending click on unmount, local chip removal or a newer click.
  const sendVersion = useRef(0)
  useLayoutEffect(() => () => { sendVersion.current++ }, [editor, hidden, selected])
  const send = () => {
    const text = draft.trim()
    if ((!text && !refs.length && !loose.length) || agentOff || agentLoading) return  // #268: an image with no text counts as content
    // Provider/key lookups can finish after an edit or even a round trip to another chat.
    // Watch only the attached reference cards, not unrelated changes to the reference panel.
    const version = ++sendVersion.current
    const project = currentProject()
    const user = readLocal('Comfy.userId')
    const inputs = [chatIdAtom, agentModeAtom, draftAtom, looseRefsAtom, extraRefsAtom, docsAtom, kitsAtom, skillAtom, skillCreatorAtom]
    const revisions = inputs.map(input => input.lastChangedEpoch)
    const attached = (cards: typeof preparedRefs) => cards.filter(card => loose.some(ref => ref.src === card.src))
    const originals = attached(preparedRefs)
    const ready = () => {
      if (version !== sendVersion.current || editor.isDisposed || draftAtom.get() !== draft || currentProject() !== project ||
        readLocal('Comfy.userId') !== user || inputs.some((input, i) => input.lastChangedEpoch !== revisions[i])) return false
      const current = attached(projectReferences(editor))
      return current.length === originals.length && current.every((item, i) => {
        const before = originals[i]
        return item.src === before.src && referenceKey(item) === referenceKey(before)
          && item.notes === before.notes && item.name === before.name
      })
    }
    // #294: after a failed Agent-list load, every agent-mode send re-loads the list once first.
    // Still failing → toast the real error and keep the draft; succeeded → send as normal.
    if (mode === 'agent' && providersStateAtom.get().state === 'error') {
      void loadProviders().then(() => {
        if (ready() && botEnabledAtom.get() !== false) send()
      }, (e) => { if (ready()) onError(t('bot.agentListLoadFailed', errorText(e))) })
      return
    }
    // #305: guide once without wiping the draft when Key is missing
    const referenceRecovery = captureReferenceDraftRecovery(editor, draft, loose)
    const go = async () => {
      let key = keyStatusAtom.get()
      if (!key) key = await refreshKeyStatus()
      if (!ready() || (referenceRecovery && !referenceRecovery.isCurrent())) return
      if (keyMissing(key)) {
        keySettingsOpenAtom.set(true)
        return
      }
      const keptRefs = refs
      const keptSkill = skill
      const keptKits = kits
      const keptDocs = docs
      const keptLoose = loose
      const creating = skillCreatorAtom.get().on
      // #491 A3: the user's words go in the bubble; the creator instruction rides in the hidden context
      const creatorContext = creating && text ? t('composer.skillCreatorPrefill', text) : ''
      const creatorChip = creating ? t(skillCreatorAtom.get().chip ?? 'composer.skillCreator') : ''
      draftAtom.set('')
      extraRefsAtom.set([])
      looseRefsAtom.set([])
      endSkillLinkRestore()
      kitsAtom.set([])
      if (creating) skillCreatorAtom.set({ on: false })
      if (mode === 'agent') {
        skillAtom.set(null)
        docsAtom.set([])
      }
      const targets = keptRefs.length > 1 ? each.targets(keptRefs) : []
      each.reset()
      try {
        if (mode === 'agent') await sendToAgent(editor, text, keptRefs, creating ? null : keptSkill, keptKits, keptDocs, [targets.length ? eachLine(keptRefs, targets) : '', creatorContext].filter(Boolean).join('\n'), { ...(creatorChip ? { chip: creatorChip } : undefined), loose: keptLoose })
        else await generateDirect(editor, text, eachRuns(keptRefs, targets, () => text).map((run) => ({ ...run, loose: keptLoose.map((l) => l.src) })), mode === 'video', onError)
      } catch (e) {
        // restore composer content if the send never reached the chat / job
        if (referenceRecovery) referenceRecovery.restore()
        else {
          draftAtom.set(text || draftAtom.get())
          if (keptLoose.length) looseRefsAtom.set(keptLoose)
        }
        fail(e)
      }
    }
    void go().catch(e => { if (ready()) fail(e) })
  }

  const filtered = slash ? skills.filter((s) => s.name.toLowerCase().includes(slash[1].toLowerCase())) : skills  // #673: '/ppt' finds PPT
  // Project references and canvas items have separate limits in the @ menu.
  const atQ = (at?.[1] ?? '').toLowerCase()
  const atPrepared = at ? preparedRefs.filter((item) => referenceName(item).toLowerCase().includes(atQ)
    && !loose.some((r) => r.src === item.src && r.referenceKey === referenceKey(item))) : []
  const atRefs = at ? library.filter((k) => k.name.toLowerCase().includes(atQ) && !kits.some((x) => x.id === k.id)) : []
  const atProject = at ? images.filter((s) => !hasLooseSource(s) && imageName(editor, s).toLowerCase().includes(atQ)) : []
  const atMats = at ? atAssets.filter((a) => a.name.toLowerCase().includes(atQ)) : []
  const atModels = at ? IMAGE_MODELS.filter((m) => m.label.toLowerCase().includes(atQ)) : []
  const atOpen = !!at
  const clearAt = () => draftAtom.set(draft.slice(0, at!.index) + (at!.index ? ' ' : ''))
  const clearAllCapsules = () => {
    extraRefsAtom.set([])
    looseRefsAtom.set([])
    setHidden(selected.map((s) => s.id))
  }
  const modeInfo = modeOf(mode)
  const agent = useCurrentAgent()
  const llmSource = useValue(llmSourceAtom)
  const botSettings = useValue(settingsAtom)

  // #371: typing = non-empty draft (CN --typing); play = busy after send
  const typing = content

  return (
    <>
    {/* #644: the #673 notice sits in normal flow ABOVE the composer (clear of the mascot peek), so it never overlaps the chat's start buttons */}
    {skillNotice && (
        <div className="ca-chat__hint ca-composer__notice" role="status" data-testid="skill-hidden-notice">
          <span className="ca-menu__grow">{skillNotice}</span>
          <button type="button" className="ca-history__del" title={t('common.close')} data-testid="skill-hidden-notice-close" onClick={() => skillNoticeAtom.set(null)}>{Icons.close}</button>
        </div>
      )}
    <div
      className="ca-composer"
      data-drop={drop || undefined}
      onDragOver={(e) => { if (e.dataTransfer.types.includes('Files')) { e.preventDefault(); setDrop(true) } }}
      onDragLeave={() => setDrop(false)}
      onDrop={(e) => { setDrop(false); const files = imageFiles(e.dataTransfer); if (files.length) { e.preventDefault(); void upload(files) } }}
    >
      {/* #371 P1-mascot: left-top peek; idle static frame 0; --play/--typing animate */}
      <ArtiMascot busy={busy} typing={typing} />
      {(slash && filtered.length > 0) && (
        <div className="ca-menu ca-composer__suggest" data-testid="slash-menu">
          {filtered.slice(0, 8).map((s) => (
            <button key={s.id} data-skill={s.id} type="button" className="ca-menu__item" onClick={() => useSkill(s)}>
              <span className="ca-icon">{Icons.skill}</span><span className="ca-menu__grow">{s.name}</span>
            </button>
          ))}
        </div>
      )}
      {/* #362: @ capsule menu. Each source has its own results and expansion. */}
      {atOpen && (
        <div className="ca-menu ca-composer__suggest ca-at-menu" data-testid="at-menu" data-at-capsule="362">
          {atPrepared.length > 0 && (
            <div className="ca-at-menu__group" data-at-group="references">
              <div className="ca-at-menu__title">{t('common.reference')}</div>
              {atPrepared.slice(0, AT_GROUP_LIMIT).map((item) => (
                <button key={referenceKey(item)} type="button" className="ca-menu__item ca-at-menu__row"
                  onClick={() => { attachProjectReference(item); clearAt() }}>
                  <img className="ca-at-menu__thumb" src={imageUrl(item.src)} alt="" />
                  <span className="ca-menu__grow">{referenceName(item)}</span>
                </button>
              ))}
              {atPrepared.length > AT_GROUP_LIMIT && <button type="button" className="ca-menu__item ca-at-menu__more"
                onClick={() => { clearAt(); openReferences() }}><span className="ca-menu__grow">{t('composer.atMore')}</span></button>}
            </div>
          )}
          {atProject.length > 0 && (
            <div className="ca-at-menu__group" data-at-group="project">
              <div className="ca-at-menu__title">{t('composer.atGroupProject')}</div>
              {atProject.slice(0, atAllProject ? undefined : AT_GROUP_LIMIT).map((s) => (
                <button key={`s-${s.id}`} type="button" className="ca-menu__item ca-at-menu__row" onClick={() => { addRef(s.id); clearAt() }}>
                  <span className="ca-at-menu__thumb">
                    {refKindOf(s) === 'audio'
                      ? <span className="ca-icon">{Icons.music}</span>
                      : refKindOf(s) === 'video'
                        ? <><video src={srcOf(editor, s) ?? ''} muted preload="metadata" /><span className="ca-at-menu__play">{Icons.play}</span></>
                        : <img src={imageUrl(srcOf(editor, s) ?? '')} alt="" />}
                  </span>
                  <span className="ca-menu__grow">{imageName(editor, s)}</span>
                </button>
              ))}
              {!atAllProject && atProject.length > AT_GROUP_LIMIT && (
                <button type="button" className="ca-menu__item ca-at-menu__more" onClick={() => setAtAllProject(true)}>
                  <span className="ca-at-menu__more-mark" aria-hidden="true">…</span><span className="ca-menu__grow">{t('composer.atMore')}</span>
                </button>
              )}
            </div>
          )}
          <div className="ca-at-menu__group" data-at-group="assets">
            <div className="ca-at-menu__title">{t('composer.atGroupAssets')}</div>
            {[
              ...atRefs.map((k) => (
                <button key={`k-${k.id}`} type="button" className="ca-menu__item ca-at-menu__row" onClick={() => { kitsAtom.set([...kits, k]); clearAt() }}>
                  {k.images?.[0]
                    ? <img className="ca-at-menu__thumb" src={k.images[0]} alt="" />
                    : <span className="ca-at-menu__thumb ca-at-menu__thumb--empty"><span className="ca-icon">{Icons.assets}</span></span>}
                  <span className="ca-menu__grow">{k.name}</span>
                </button>
              )),
              ...atMats.map((a) => (
                <button key={`a-${a.id}`} type="button" className="ca-menu__item ca-at-menu__row" onClick={() => {
                  clearAt()
                  void pickAsset(a).catch(fail)
                }}>
                  <span className="ca-at-menu__thumb">
                    {a.kind === 'video'
                      ? <><img src={a.src} alt="" /><span className="ca-at-menu__play">{Icons.play}</span></>
                      : <img src={imageUrl(a.src)} alt="" />}
                  </span>
                  <span className="ca-menu__grow">{a.name || t('common.image')}</span>
                </button>
              )),
            ].slice(0, AT_GROUP_LIMIT)}
            <button type="button" className="ca-menu__item ca-at-menu__more" onClick={() => setMenu('assets')}>
              <span className="ca-at-menu__more-mark">…</span><span className="ca-menu__grow">{t('composer.atMore')}</span>
            </button>
          </div>
          <div className="ca-at-menu__sep" />
          <div className="ca-at-menu__group" data-at-group="model">
            <div className="ca-at-menu__title">{t('composer.atGroupModel')}</div>
            {atModels.slice(0, atAllModels ? undefined : AT_MODEL_LIMIT).map((m) => (
              <button key={m.id} type="button" className="ca-menu__item ca-at-menu__row" title={m.desc} onClick={() => draftAtom.set(`${draft.slice(0, at!.index)}${at!.index ? ' ' : ''}@${m.label} `)}>
                <span className="ca-at-menu__thumb ca-at-menu__thumb--icon"><span className="ca-icon">{Icons.sparkles}</span></span>
                <span className="ca-menu__grow">{m.label}</span>
              </button>
            ))}
            {!atAllModels && atModels.length > AT_MODEL_LIMIT && (
              <button type="button" className="ca-menu__item ca-at-menu__more" onClick={() => setAtAllModels(true)}>
                <span className="ca-at-menu__more-mark">…</span><span className="ca-menu__grow">{t('composer.atMore')}</span>
              </button>
            )}
          </div>
        </div>
      )}
      {(refs.length > 0 || loose.length > 0 || skill || skillCreator.on || kits.length > 0 || (mode === 'agent' && docs.length > 0)) && (
        <div className="ca-composer__chips">
          {kits.map((k) => (
            <span key={k.id} className="ca-chip">
              <span className="ca-icon">{Icons.assets}</span>{k.name || t('kitEditor.untitled', KIND_LABELS[k.kind])}
              <button type="button" title={t('common.remove')} onClick={() => kitsAtom.set(kits.filter((x) => x.id !== k.id))}>{Icons.close}</button>
            </span>
          ))}
          {skill && (
            <SkillChip name={skill.name} testId="composer-skill-chip" />
          )}
          {skillCreator.on && (
            <SkillChip name={t(skillCreator.chip ?? 'composer.skillCreator')} testId="skill-creator-chip" />
          )}
          {mode === 'agent' && docs.map((d) => (
            <span key={d.src} className="ca-chip" title={d.name}>
              <span className="ca-icon">{Icons.page}</span><span className="ca-chip__name">{d.name}</span>
              <button type="button" title={t('common.remove')} onClick={() => docsAtom.set(docs.filter((x) => x.src !== d.src))}>{Icons.close}</button>
            </span>
          ))}
          {/* #644: composer-only refs (old hidden-skill link) — same capsule look, never a canvas shape.
              #710: image refs read image-1 / image-2 (same chip text as the user bubble). */}
          {loose.map((l, i) => (
            <span key={`loose-${i}`} className="ca-chip ca-chip--capsule" data-testid="composer-capsule" data-loose title={l.name}>
              <span className="ca-chip__thumb"><img src={l.src} alt="" /></span>
              <span className="ca-chip__name" data-testid="user-ref-chip">{`image-${i + 1}`}</span>
              <button type="button" title={t('common.remove')} onClick={() => looseRefsAtom.set(loose.filter((_, j) => j !== i))}>{Icons.close}</button>
            </span>
          ))}
          {/* #362: canvas multi-select → composer capsules (thumb + truncated label); removable; no auto-send */}
          {refs.length > CAPSULE_SUMMARY_AT ? (
            <span className="ca-chip ca-chip--capsule ca-chip--summary" data-testid="capsule-summary" title={t('composer.selectedCount', refs.length)}>
              <span className="ca-chip__name">{t('composer.selectedCount', refs.length)}</span>
              <button type="button" title={t('common.remove')} onClick={clearAllCapsules}>{Icons.close}</button>
            </span>
          ) : refs.map((r) => (
            <span
              key={r.id}
              className="ca-chip ca-chip--capsule"
              data-testid="composer-capsule"
              data-audio={refKindOf(r) === 'audio' || undefined}
              title={imageName(editor, r)}
            >
              <span className="ca-chip__thumb"><RefThumb editor={editor} s={r} /></span>
              <span className="ca-chip__name" data-testid={refKindOf(r) === 'image' ? 'user-ref-chip' : undefined}>{refChipLabel(r)}</span>
              <button type="button" title={t('common.remove')} onClick={() => removeRef(r.id)}>{Icons.close}</button>
              {each.on && refs.length > 1 && <EachRole shared={each.isShared(r.id)} onToggle={() => each.toggleShared(r.id)} />}
            </span>
          ))}
        </div>
      )}
      {/* #763: while typing `@`, the search hint trails the typed text (same font box as the textarea) */}
      <div className="ca-composer__field">
      {atOpen && !at![1] && (
        <div className="ca-composer__ghost" aria-hidden="true" data-testid="at-search-hint"><span className="ca-composer__ghost-typed">{draft}</span>{t('composer.atSearchPlaceholder')}</div>
      )}
      <textarea
        className="ca-composer__input"
        value={draft}
        placeholder={skillCreator.on ? '' : atOpen ? t('composer.atSearchPlaceholder') : t('composer.describeYourDesignNeedsFor')} /* #650: gold creator input is empty */
        onChange={(e) => draftAtom.set(e.target.value)}
        onCompositionStart={() => setComposing(true)}
        onCompositionEnd={() => setComposing(false)}
        onPaste={(e) => { const files = imageFiles(e.clipboardData); if (!files.length) return; e.preventDefault(); e.stopPropagation(); void upload(files) }}
        onKeyDown={(e) => {
          e.stopPropagation()
          // #491: chips have no ×; Backspace at the start of the input removes them (Skill Creator first, then the skill)
          if ((skillCreator.on || skill) && chipBackspace(e)) {
            e.preventDefault()
            if (skillCreator.on) skillCreatorAtom.set({ on: false })
            else skillAtom.set(null)
            return
          }
          if (isEnter(e) && !e.shiftKey && !slash && !atOpen) {
            e.preventDefault()
            send()
          }
        }}
      />
      </div>
      <div ref={foot.ref} className="ca-composer__foot" data-fit={foot.fit || undefined}>
        <input ref={file} type="file" accept={FILE_ACCEPT} multiple hidden onChange={(e) => { void upload(Array.from(e.currentTarget.files ?? [])); e.currentTarget.value = '' }} />
        <Popover
          open={menu === 'plus' || menu === 'skills' || menu === 'assets' || menu === 'create'}
          onOpenChange={(o) => setMenu(o ? 'plus' : null)}
          side="top"
          contentKey={menu ?? ''}
          trigger={({ open, toggle }) => (
            <button type="button" className="ca-bar__btn ca-bar__btn--icon" title={t('common.add')} data-open={open || undefined} onClick={toggle}>
              <span className="ca-icon">{Icons.plus}</span>
            </button>
          )}
        >
          {menu === 'plus' && (
            <div className="ca-menu">
              <button type="button" className="ca-menu__item" onClick={() => { setMenu(null); file.current?.click() }}>
                <span className="ca-icon">{Icons.upload}</span><span className="ca-menu__grow">{t('common.uploadFile')}</span>
              </button>
              <button type="button" className="ca-menu__item" data-testid="composer-project-references" onClick={openReferences}>
                <span className="ca-icon">{Icons.refs}</span><span className="ca-menu__grow">{t('common.reference')}</span>
              </button>
              <div className="ca-menu__sep" />
              <button type="button" className="ca-menu__item" onClick={() => { setMenu(null); void sendToAgent(editor, REVIEW_PROMPT, [], null).catch(fail) }}>
                <span className="ca-icon">{Icons.search}</span><span className="ca-menu__grow">{t('composer.canvasReview')}</span>
              </button>
              <button type="button" className="ca-menu__item" onClick={() => { setMenu(null); schedulesOpenAtom.set(draft.trim() ? { prompt: draft.trim() } : {}) }}>
                <span className="ca-icon">{Icons.bell}</span><span className="ca-menu__grow">{t('composer.scheduledTask')}</span>
              </button>
              <button type="button" className="ca-menu__item" onClick={() => setMenu('skills')}>
                <span className="ca-icon">{Icons.skill}</span><span className="ca-menu__grow">Skill</span><span className="ca-icon">{Icons.next}</span>
              </button>
              <button type="button" className="ca-menu__item" onClick={() => setMenu('assets')}>
                <span className="ca-icon">{Icons.files}</span><span className="ca-menu__grow">{t('composer.addAssets')}</span><span className="ca-icon">{Icons.next}</span>
              </button>
            </div>
          )}
          {menu === 'skills' && (
            <div className="ca-menu ca-skills">
              <button type="button" className="ca-menu__item" data-testid="skill-creator-start" onClick={() => { setMenu(null); skillCreatorAtom.set({ on: true }); agentModeAtom.set('agent') }}>
                <span className="ca-icon">{Icons.plus}</span><span className="ca-menu__grow">{t('composer.skillCreator')}</span>
              </button>
              <button type="button" className="ca-menu__item" disabled={!started} onClick={() => { setMenu(null); void sendToAgent(editor, SKILL_PROMPT, [], null).catch(fail) }}>
                <span className="ca-icon">{Icons.agent}</span><span className="ca-menu__grow">{t('composer.createSkillFromThisChat')}</span>
              </button>
              <button type="button" className="ca-menu__item" onClick={() => setMenu('create')}>
                <span className="ca-icon">{Icons.files}</span><span className="ca-menu__grow">{t('composer.skillCreatorForm')}</span>
              </button>
              <button type="button" className="ca-menu__item" onClick={() => { setMenu(null); skillsOpenAtom.set(true) }}>
                <span className="ca-icon">{Icons.files}</span><span className="ca-menu__grow">{t('composer.manageSkills')}</span>
              </button>
              <div className="ca-menu__sep" />
              {skills.map((s) => (
                <button key={s.id} type="button" className="ca-menu__item" title={s.instructions} onClick={() => useSkill(s)}>
                  <span className="ca-menu__grow">{s.name}</span>
                  {s.custom && <span className="ca-menu__key">{t('composer.personal')}</span>}
                </button>
              ))}
            </div>
          )}
          {menu === 'assets' && (
            <div className="ca-menu ca-assets-pop">
              <AssetGrid only="image" onPick={(item) => { setMenu(null); void pickAsset(item).catch(fail) }} />
            </div>
          )}
          {menu === 'create' && (
            <div className="ca-menu ca-skilled" data-testid="skill-creator-form-fallback">
              <div className="ca-gen__title">{t('composer.skillCreator')} · {t('composer.skillCreatorForm')}</div>
              <SkillForm
                initial={{ id: uuid().slice(0, 8), name: '', instructions: '', custom: true }}
                onDone={(s) => {
                  setMenu(null)
                  if (!s) return
                  void createSkill(s).then((created) => skillAtom.set(created)).catch((e) => onError(String(e)))
                }}
              />
            </div>
          )}
        </Popover>
        {/* #250: mode / settings / model share one shrinkable group, so +, voice and send always stay inside the bar */}
        <div className="ca-composer__mid">
        <Popover
          open={menu === 'mode'}
          onOpenChange={(o) => { setMenu(o ? 'mode' : null); if (o) void Promise.all([loadProviders(), loadSettings()]).catch(fail) }}
          side="top"
          within=".ca-composer"
          trigger={({ open, toggle }) => (
            <button type="button" className="ca-bar__btn ca-composer__mode" title={mode === 'agent' && agent?.id === BUILTIN_AGENT ? llmSourceLabel(llmSource, botSettings) : mode === 'agent' && agent ? providerLabel(agent) : modeInfo[1]} data-agent={mode === 'agent' && agent ? agent.id : undefined} data-open={open || undefined} onClick={toggle}>
              {/* Ashley: agent pill shows product shortLabel (e.g. ComfyArt); image/video keep mode name. Home matches. */}
              {mode === 'agent' && agent ? <><AgentLogo id={agent.id} /><span className="ca-composer__modetext">{shortLabel(agent)}</span></> : <><span className="ca-icon">{Icons[modeInfo[2]]}</span><span className="ca-composer__modetext">{modeInfo[1]}</span></>}<span className="ca-icon">{Icons.chevron}</span>
            </button>
          )}
        >
          <div className="ca-menu ca-agentpick">
            <AgentItems onError={onError} current={mode === 'agent'} close={() => setMenu(null)} onChosen={() => agentModeAtom.set('agent')} />
            <div className="ca-menu__sep" />
            {MODE_OPTIONS.filter(([m]) => m !== 'agent').map(([m, label, icon]) => (
              <button key={m} type="button" className="ca-menu__item" onClick={() => { agentModeAtom.set(m); setMenu(null) }}>
                <span className="ca-icon">{Icons[icon]}</span><span className="ca-menu__grow">{label}</span>
                {m === mode && <span className="ca-icon">{Icons.check}</span>}
              </button>
            ))}
            {mode === 'agent' && <><div className="ca-menu__sep" /><AgentExtras onError={onError} close={() => setMenu(null)} /></>}
          </div>
        </Popover>
        {mode !== 'agent' && <DirectPills video={mode === 'video'} />}
        </div>
        {/* #268: right group = reference / preferences (agent) or settings, next to voice/send */}
        <div className="ca-gen__spacer" />
        {refs.length > 1 && <EachButton compact on={each.on} onChange={each.setOn} />}
        {mode === 'agent' && !agentOff && <RefFrameButton editor={editor} />}
        {mode === 'agent' && <ModelPrefs onError={onError} />}
        <ComposerSlot showSend={showSend} setVoice={setVoice} canSend={(content || refs.length > 0 || loose.length > 0) && !agentOff && !agentLoading} onSend={send}
          title={agentLoading ? t('bot.agentListLoading') : busy && mode === 'agent' ? t('composer.sendQueuedAfterTheCurrent') : t('composer.send')} onError={onError}
          onStop={busy ? () => void stopTurn().catch((e) => onError(errorText(e))) : undefined}
          onText={(t) => draftAtom.set(`${draftAtom.get()}${draftAtom.get() ? ' ' : ''}${t}`)} />
      </div>
    </div>
    </>
  )
}
