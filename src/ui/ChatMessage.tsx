import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { useValue, type Editor } from 'tldraw'

import { answerAsk, chatIdAtom, quoteAnswer, continueRun, outputsOf, reviewedOptionImage, sendMessage, toolLabel, toolName, type AskAnswer, type AskAnswers, type AskOption, type AskQuestion, type BotBlock, type BotMessage } from '../bot'
import { AngleProgress, type AngleSlot } from './AngleProgress'
import { openBotSettingsWithLlmMode } from './AgentPicker'
import { refFromUrl, setAgentPlanConfirmed } from '../comfy'
import { draftAtom } from '../agent'
import { errorText } from '../jobs'
import { ChatInlineConfirm } from './ChatInlineConfirm'
import OVER_QUOTE from '../../bot/over_quote.json'
import { schedulesOpenAtom } from '../schedules'
import { Icons } from './icons'
import { SkillChip } from './SkillChip'
import { Markdown } from './Markdown'
import { Thumb } from './TaskDetails'
import { CopyButton } from './CopyButton'
import { lang, t } from '../i18n'
import { openMemoryDialog } from './MemoryDialog'
import { stepState } from './stepState'
import { readLocal, writeLocal } from '../localPrefs'
import { attachSkill, loadSkills, skillCreatorAtom } from '../skills'
import { openSkillEditor } from './SkillsDialog'
import { Tip } from './Tip'
import { autoPillLabel, autoPillTooltip, inputIsAuto, modelChoiceOfResult, skillPinReason } from '../autoPill'
import { visibleToolError } from './toolErrorLine'
import { chatGenerationOutputs } from '../chatGenerationOutputs'
import { ReviewedArtboardPreview, type ReviewedArtboardImage } from './ReviewedArtboardPreview'

function CustomLlmFailNotice({ text, action }: { text?: string; action?: string }) {
  return (
    <div className="ca-chat__notice" data-level="error" data-testid="custom-llm-fail">
      <span>{text}</span>
      {action === 'use_official_llm' && (
        <button
          type="button"
          className="ca-panel__secondary"
          data-testid="use-official-llm"
          onClick={() => openBotSettingsWithLlmMode('official')}
        >
          {t('botSettings.useOfficialDefault')}
        </button>
      )}
    </div>
  )
}

const GEN_TOOLS = new Set(['generate_image', 'generate_video', 'edit_image', 'animate_image', 'upscale_image', 'remove_background', 'expand_image', 'split_layers', 'change_angle', 'replace_text', 'edit_region', 'erase_region', 'move_object', 'style_transfer', 'extend_video', 'upscale_video', 'remove_video_background', 'generate_music', 'generate_sound_effect', 'text_to_speech', 'image_to_3d', 'edit_elements', 'create_mockup', 'create_slides'])

/** #326/#348/#420 process-timeline kinds (multi-step process rail). */
type ProcessKind =
  | 'thought' | 'outputting' | 'skill' | 'skill_created' | 'skill_file_read' | 'search' | 'search_pages'
  | 'image' | 'video'
  | 'ref_analysis'
  | 'code' | 'code_generated' | 'code_updated' | 'design_validated' | 'preview_artifact'
  | 'memory_retrieved' | 'memory_updating' | 'memory_updated'
  | 'tool'

const VIDEO_TOOLS = new Set(['generate_video', 'animate_image', 'extend_video', 'upscale_video', 'remove_video_background'])
const SEARCH_TOOLS = new Set(['WebSearch', 'web_search', 'google_web_search', 'WebFetch', 'web_fetch', 'websearch'])
const IMAGE_PROCESS_TOOLS = new Set([
  'generate_image', 'edit_image', 'upscale_image', 'remove_background', 'expand_image', 'split_layers',
  'change_angle', 'replace_text', 'edit_region', 'erase_region', 'move_object', 'style_transfer',
  'edit_elements', 'create_mockup', 'create_slides', 'wait_generation', 'image_to_3d', 'vectorize_image',
])
const CODE_GENERATED_TOOLS = new Set(['Write', 'write_file', 'create_file', 'WriteFile', 'code_generated'])
const CODE_UPDATED_TOOLS = new Set(['Edit', 'str_replace', 'apply_patch', 'NotebookEdit', 'code_updated'])
const DESIGN_VALIDATED_TOOLS = new Set(['validate_workflow', 'design_validated', 'validate_design'])
const PREVIEW_ARTIFACT_TOOLS = new Set(['preview_artifact', 'place_html'])
const CODE_HEADER_TOOLS = new Set(['writing_code', 'write_code', 'WritingCode', 'code'])
const CODE_SUB_KINDS = new Set<ProcessKind>(['code_generated', 'code_updated', 'design_validated', 'preview_artifact'])

const PROCESS_ICONS: Record<ProcessKind, ReactNode> = {
  thought: Icons.think,
  outputting: Icons.think,
  // #627: stacked docs (live CN step-rail); was scrollText
  skill: Icons.files,
  // #650 follow-up: 「Skill Created」 row after a successful skill save
  skill_created: Icons.files,
  skill_file_read: Icons.fileSearch,
  search: Icons.globe,
  search_pages: Icons.globe,
  image: Icons.sparkleImage,
  video: Icons.videoLine,
  // #627: ref card; chevron sits on the label like memory_updated
  ref_analysis: Icons.refAnalysis,
  code: Icons.squareCode,
  code_generated: Icons.fileCode,
  code_updated: Icons.filePenLine,
  design_validated: Icons.listChecks,
  preview_artifact: Icons.sparkles,
  // #435/#437: memory rows share the in-house memoryHead icon
  memory_retrieved: Icons.memoryHead,
  memory_updating: Icons.memoryHead,
  memory_updated: Icons.memoryHead,
  tool: Icons.agent,
}

function skillActionIsFileRead(input?: Record<string, any>): boolean {
  const action = String(input?.action ?? '').toLowerCase()
  // #462: read without a path loads the whole skill (技能加载完成); read with a path reads one of its files
  return (action === 'read' && !!input?.path) || action === 'file' || action === 'read_file' || action === 'file_read'
}

function processModelName(input?: Record<string, any>): string | undefined {
  const m = input?.model ?? input?.model_name ?? input?.modelName
  return typeof m === 'string' && m.trim() ? m.trim() : undefined
}

function processAspectRatio(input?: Record<string, any>): string | undefined {
  const raw = input?.aspect_ratio ?? input?.aspectRatio ?? input?.ratio ?? input?.params?.aspect_ratio
  if (typeof raw === 'string' && raw.trim()) {
    const s = raw.trim().replace(':', ' / ')
    if (/^\d+(\.\d+)?\s*\/\s*\d+(\.\d+)?$/.test(s)) return s
  }
  const w = Number(input?.width ?? input?.w)
  const h = Number(input?.height ?? input?.h)
  if (w > 0 && h > 0) return `${w} / ${h}`
  return undefined
}

/** #437: the source favicon; on error (offline / blocked) it unmounts, leaving only the globe icon. */
function Favicon({ src }: { src: string }) {
  const [failed, setFailed] = useState(false)
  if (failed) return null
  return <img className="ca-process__favicon" src={src} alt="" aria-hidden="true" data-testid="search-favicon" onError={() => setFailed(true)} />
}

/** #437: favicon of the search source (first result's site), else the engine's own mark. */
function searchFavicon(result?: BotBlock): string {
  const host = (result?.text ?? '').match(/https?:\/\/([^/"\s\\]+)/)?.[1] ?? 'www.google.com'
  return `https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&sz=32`
}

function searchResultCount(use: BotBlock, result?: BotBlock): number | undefined {
  const raw = use.input?.num_results ?? use.input?.count ?? use.input?.n ?? result?.detail?.count ?? result?.detail?.num_results
  if (typeof raw === 'number' && raw > 0) return raw
  if (typeof raw === 'string' && /^\d+$/.test(raw) && Number(raw) > 0) return Number(raw)
  const text = result?.text ?? ''
  const urls = text.match(/https?:\/\//g)
  if (urls && urls.length > 0) return urls.length
  return undefined
}

function processKindOf(b: BotBlock, opts?: { result?: BotBlock; live?: boolean }): ProcessKind | null {
  if (b.type === 'thinking') return 'thought'
  if (b.type === 'memory_updated') return 'memory_updated'
  if (b.type !== 'tool_use') return null
  const n = toolName(b.name)
  if ((n === 'skill' || n === 'Skill') && skillCreatedOf(b, opts?.result)) return 'skill_created'
  if (n === 'skill' || n === 'Skill') return skillActionIsFileRead(b.input) ? 'skill_file_read' : 'skill'
  if (SEARCH_TOOLS.has(n) || (/search|fetch/i.test(n) && /web/i.test(n))) {
    if (!opts?.live) {
      const nPages = searchResultCount(b, opts?.result)
      if (nPages != null) return 'search_pages'
    }
    return 'search'
  }
  if (CODE_HEADER_TOOLS.has(n) || /^writing[_-]?code$/i.test(n)) return 'code'
  if (CODE_GENERATED_TOOLS.has(n)) return 'code_generated'
  if (CODE_UPDATED_TOOLS.has(n)) return 'code_updated'
  if (DESIGN_VALIDATED_TOOLS.has(n)) return 'design_validated'
  if (PREVIEW_ARTIFACT_TOOLS.has(n)) return 'preview_artifact'
  if (VIDEO_TOOLS.has(n)) return 'video'
  if (IMAGE_PROCESS_TOOLS.has(n)) return 'image'
  // Other generation-ish tools still join the rail with a generic icon
  if (GEN_TOOLS.has(n)) return n.includes('video') || n.includes('animate') ? 'video' : 'image'
  // #420: canvas tools (get_canvas / create_frame / add_text / …) and any other
  // previously off-rail tool_use stay on the process spine — never flush into ca-chat__tool Step.
  return 'tool'
}

/** #650 follow-up: a finished `skill` save (action="save") returns { saved, id, description } → the reference-design
 *  creation-complete card (Skill ready / Skill Created rows + card with Preview / Try this skill). */
export type CreatedSkill = { id: string; name: string; description: string }
export function skillCreatedOf(b: BotBlock, result?: BotBlock): CreatedSkill | null {
  if (b.type !== 'tool_use' || (b.input as { action?: string } | undefined)?.action !== 'save' || !result || stepState(result) !== 'done') return null
  try {
    const r = JSON.parse(result.text ?? '') as { saved?: string; id?: string; description?: string }
    return r.id && r.saved ? { id: r.id, name: r.saved, description: r.description ?? '' } : null
  } catch { return null }
}

export function SkillCreatedCard({ skill }: { skill: CreatedSkill }) {
  const tryIt = () => void loadSkills().then((all) => {
    const s = all.find((x) => x.id === skill.id)
    if (!s) return
    skillCreatorAtom.set({ on: false })
    attachSkill(s)  // #673: a hidden skill shows the notice instead of a chip
  })
  return (
    <div className="ca-chat__skillcard" data-testid="skill-created-card" data-skill={skill.id}>
      <span className="ca-chat__skillcard-thumb" aria-hidden><span className="ca-icon">{Icons.files}</span></span>
      <span className="ca-chat__skillcard-meta">
        <span className="ca-chat__skillcard-name" data-testid="skill-created-name">{skill.name}</span>
        {skill.description && <span className="ca-chat__skillcard-desc" data-testid="skill-created-desc">{skill.description}</span>}
      </span>
      <button type="button" className="ca-chat__skillcard-btn" data-testid="skill-created-preview" onClick={() => openSkillEditor(skill.id)}>{t('chatMessage.skillPreview')}</button>
      <button type="button" className="ca-chat__skillcard-btn" data-variant="primary" data-testid="skill-created-try" onClick={tryIt}>{t('chatMessage.tryThisSkill')}</button>
    </div>
  )
}

/**
 * #437: a reasoning turn in progress reads 思考中 (one key, chatMessage.thinking) until the reference is
 * measured on a memory-writing, tool-calling turn. Set to false to drop it: the row then reads 输出中….
 */
export const SHOW_THINKING_ROW = true

function liveThoughtLabel(): string {
  return SHOW_THINKING_ROW ? t('chatMessage.thinking') : t('chatMessage.outputting')
}

function processLabel(
  kind: ProcessKind,
  live: boolean,
  opts?: { fallback?: string; model?: string; pages?: number },
): string {
  if (kind === 'thought') return live ? liveThoughtLabel() : t('chatMessage.thought')
  // #627: post-image rail = 参考素材分析结束 / Reference analysis done (not a second 思考完成)
  if (kind === 'ref_analysis') return live ? t('chatMessage.referenceAnalysisLive') : t('chatMessage.referenceAnalysisDone')
  if (kind === 'outputting') return live ? t('chatMessage.outputting') : t('chatMessage.thought')
  if (kind === 'skill') return t('chatMessage.skillReady')
  if (kind === 'skill_created') return t('chatMessage.skillCreated')
  if (kind === 'skill_file_read') return live ? t('chatMessage.skillFileReadLive') : t('chatMessage.skillFileRead')
  if (kind === 'search') return live ? t('chatMessage.searchingWeb') : t('chatMessage.webSearchDone')
  // #437: the done search row keeps the page count (1 web page / N web pages); the card below it carries 联网搜索结果
  if (kind === 'search_pages') return t((opts?.pages ?? 0) === 1 ? 'chatMessage.webPage' : 'chatMessage.webPages', opts?.pages ?? 0)
  // #437: the generation row reads the model name itself (no 已生成图片/已生成视频 copy, #432 folded in)
  if (kind === 'image' || kind === 'video') {
    if (opts?.model) return opts.model
    if (live) return t(kind === 'image' ? 'chatMessage.generatingImages' : 'chatMessage.generatingVideo')
    return opts?.fallback || t('chatMessage.inProgress')
  }
  if (kind === 'code') return live ? t('chatMessage.writingCodeLive') : t('chatMessage.writingCode')
  if (kind === 'code_generated') return t('chatMessage.codeGenerated')
  if (kind === 'code_updated') return t('chatMessage.codeUpdated')
  if (kind === 'design_validated') return t('chatMessage.designValidated')
  if (kind === 'preview_artifact') return t('chatMessage.previewArtifact')
  if (kind === 'memory_retrieved') return t('chatMessage.memoryRetrieved')
  if (kind === 'memory_updating') return t('chatMessage.memoryUpdating')
  if (kind === 'memory_updated') return t('chatMessage.memoryUpdated')
  return opts?.fallback || t('chatMessage.inProgress')
}

/** #926: a tool result that only asks the user for input (status needs_input, submitted false, e.g.
 * portrait-studio without a reference photo). Nothing ran, so its call paints no tool row. */
export function needsInputOnly(result?: BotBlock): boolean {
  if (!result?.text) return false
  try {
    const data = JSON.parse(result.text) as { status?: unknown; submitted?: unknown }
    return data?.status === 'needs_input' && data.submitted === false
  } catch {
    return false
  }
}

export function textOf(m: BotMessage): string {
  return m.blocks.filter((b) => b.type === 'text').map((b) => b.text ?? '').join('').trim()
}

function summary(b: BotBlock): string {
  const input = b.input ?? {}
  const name = toolName(b.name)
  if (name === 'memory') return [input.action, input.text ?? input.new].filter(Boolean).join(t('chatMessage.colon'))
  if (name === 'skill') return [input.action, input.name].filter(Boolean).join(' ')
  return String(input.prompt ?? input.text ?? input.name ?? input.title ?? '').slice(0, 80)
}

function Step({ editor, use, result, thumbs = true }: { editor: Editor; use: BotBlock; result?: BotBlock; thumbs?: boolean }) {
  const [open, setOpen] = useState(false)
  const outputs = result && thumbs ? outputsOf([result]) : []
  const kind = stepState(result)
  const state = kind === 'running' ? t('chatMessage.inProgress') : kind === 'cancelled' ? t('chatMessage.cancelled') : kind === 'error' ? t('chatMessage.failed') : result?.duration_ms != null ? `${(result.duration_ms / 1000).toFixed(1)}s` : ''
  return (
    <div className="ca-chat__tool" data-error={kind === 'error' || undefined} data-cancelled={kind === 'cancelled' || undefined}>
      <button type="button" className="ca-chat__step" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="ca-icon">{GEN_TOOLS.has(toolName(use.name)) ? Icons.genImage : kind === 'error' ? Icons.close : kind === 'done' ? Icons.check : Icons.agent}</span>
        <span>{toolLabel(use.name)}</span>
        <span className="ca-chat__arg">{summary(use)}</span>
        <span className="ca-chat__status">{state}</span>
      </button>
      {open && (
        <div className="ca-chat__io">
          <pre>{JSON.stringify(use.input ?? {}, null, 2)}</pre>
          {result?.text && <pre>{result.text}</pre>}
        </div>
      )}
      {outputs.length > 0 && <div className="ca-chat__thumbs">{outputs.map((s) => <Thumb key={s} editor={editor} src={s} />)}</div>}
    </div>
  )
}

/** #232: an LLM timeout / 429 / 5xx retry, drawn as an ordinary tool row; 429 counts down to the retry. */
function Retry({ b: block, live }: { b: BotBlock; live: boolean }) {
  const b = block as BotBlock & { kind?: string; attempt?: number; max?: number; until?: number; http_status?: number }
  const [now, setNow] = useState(() => Date.now())
  const left = Math.ceil(((b.until ?? 0) - now) / 1000)
  const waiting = live && left > 0
  useEffect(() => {
    if (!waiting) return
    const id = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(id)
  }, [waiting])
  const reason = b.kind === '429' ? t('chatMessage.retryRateLimited', b.attempt ?? 1, b.max ?? 2) : b.kind === 'timeout' ? t('chatMessage.retryTimeout', b.attempt ?? 1, b.max ?? 2) : t('chatMessage.retryServer', b.http_status || '5xx', b.attempt ?? 1, b.max ?? 2)
  return (
    <div className="ca-chat__tool" data-retry={b.kind}>
      <div className="ca-chat__step" style={{ cursor: 'default' }}>
        <span className="ca-icon">{Icons.agent}</span>
        <span>{t('chatMessage.retry')}</span>
        <span className="ca-chat__arg">{reason}</span>
        <span className="ca-chat__status">{waiting ? t('chatMessage.retryIn', left) : live ? t('chatMessage.inProgress') : t('chatMessage.retried')}</span>
      </div>
    </div>
  )
}

/** #391 stop card (locked copy): one sentence + buttons; 「详情」 fold with actual usage only (no caps, no bars). */
/** #419: paid jobs this turn had already sent when the user stopped (they still finish and are charged). */
export function stoppedSubmitted(m: BotMessage): number {
  return m.blocks.reduce((n, b) => (b.type === 'run_stop' ? Math.max(n, b.submitted ?? 0) : n), 0)
}

export function RunStop({ b, latest }: { b: BotBlock; latest: boolean }) {
  const [busy, setBusy] = useState(false)
  const [closed, setClosed] = useState(false)
  const [error, setError] = useState('')
  const reason = b.stop?.reason ?? 'error'
  // #492: normal-complete (reason=done) stop card is never shown — product AC #492; backend still emits.
  // Filter here so ChatMessage path, reloaded chats, and the #393 RunStop harness all stay empty.
  if (reason === 'done') return null
  const lk = lang === 'zh' ? 'zh' : 'en'
  const copy = b.copy?.[lk]
  const stillGenerating = b.copy?.key === 'stuck:timeout'
  const title = stillGenerating ? (copy?.title || t('runStop.stillGenerating')) : (copy?.title ?? t(`runStop.reason.${reason}`))
  const body = stillGenerating ? (copy?.body ?? '') : (copy?.body ?? '')
  const details = stillGenerating ? [] : (b.details?.[lk] ?? [])
  const go = () => {
    if (!b.run_id) return
    setBusy(true)
    continueRun(b.run_id, lang).catch((e) => { setError(errorText(e)); setBusy(false) })
  }
  return (
    <div className="ca-run" data-reason={reason} data-key={b.copy?.key} data-tone={b.copy?.tone} data-testid={stillGenerating ? 'run-stop-still-generating' : undefined}>
      <div className="ca-run__head">
        <span className="ca-icon">{Icons.agent}</span>
        <span className="ca-run__title">{title}</span>
      </div>
      {body && <div className="ca-run__body">{body}</div>}
      {!stillGenerating && copy?.reason && copy.reason !== body && <div className="ca-run__body" data-run-reason="">{copy.reason}</div>}
      {details.length > 0 && (
        <details className="ca-run__details">
          <summary>{t('runStop.details')}</summary>
          {details.map((line) => <div key={line}>{line}</div>)}
        </details>
      )}
      {error && <div className="ca-chat__hint">{error}</div>}
      {!stillGenerating && b.can_continue && latest && !closed && copy?.primary && (
        <div className="ca-panel__foot">
          {copy.secondary && <button type="button" className="ca-panel__secondary" disabled={busy} onClick={() => setClosed(true)}>{copy.secondary}</button>}
          {/* #709: when the card offers 继续生成, it is THE primary action; the locked primary steps back */}
          <button type="button" className="ca-panel__primary" data-action={b.copy?.action} disabled={busy} onClick={go}>{copy.primary}</button>
        </div>
      )}
    </div>
  )
}

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'

/** #710: a plan card prompt is N shot lines plus 「是否生成这 N 张？」. */
export function planPromptParts(prompt: string): { lines: string[]; question: string } | null {
  const parts = (prompt || '').split('\n').map((s) => s.trim()).filter(Boolean)
  if (parts.length < 2) return null
  const question = parts[parts.length - 1] ?? ''
  if (!/^是否生成这\s*\d+\s*张？$/.test(question)) return null
  return { lines: parts.slice(0, -1), question }
}

function planAnswerText(b: BotBlock): string {
  const q = askQuestions(b)[0]
  const stored = q ? b.answers?.[q.id] : undefined
  const selected = stored?.selected ?? b.selected ?? []
  const other = (stored?.other_text ?? b.other_text ?? '').trim()
  const options = q?.options ?? b.options ?? []
  if (!selected.length && other) {
    const letter = LETTERS[options.length] ?? 'C'
    return `${letter}: ${other}`
  }
  if (!selected.length) return t('chatMessage.skipThisQuestion')
  const i = Math.max(0, options.findIndex((o) => o.id === selected[0]))
  const letter = LETTERS[i] ?? 'A'
  const label = options.find((o) => o.id === selected[0])?.label ?? selected[0]
  return `${letter}: ${label}`
}

type QState = { selected: string[]; other: string; reasons?: Record<string, string> }

function askQuestions(b: BotBlock): AskQuestion[] {
  if (b.questions?.length) return b.questions
  return [{
    id: '_',
    prompt: b.prompt ?? '',
    options: b.options ?? [],
    min_selections: b.min_selections,
    max_selections: b.max_selections,
    allow_other: b.allow_other,
    defaults: b.defaults,
    page: b.page ?? 1,
  }]
}

function askPageCount(b: BotBlock, questions: AskQuestion[]): number {
  if (b.page_count && b.page_count > 0) return b.page_count
  return Math.max(1, ...questions.map((q) => q.page ?? 1))
}

function qDefaults(q: AskQuestion): string[] {
  // Recommended is a badge only. Preselect comes from explicit defaults, so a
  // marked option (brand card 3) is not already selected when the card opens.
  const max = q.max_selections ?? (q.options?.length ? 1 : 0)
  if (q.defaults?.length) return q.defaults.slice(0, max)
  return []
}

function initQStates(questions: AskQuestion[]): Record<string, QState> {
  const out: Record<string, QState> = {}
  for (const q of questions) {
    out[q.id] = { selected: qDefaults(q), other: '' }
  }
  return out
}

function qAnswerLabels(q: AskQuestion, selected: string[], other?: string): string {
  const options = q.options ?? []
  const labels = selected.map((id) => options.find((o) => o.id === id)?.label ?? id)
  return [...labels, other].filter(Boolean).join(t('common.listSep'))
}

function optionReasonLines(q: AskQuestion | undefined, a: AskAnswer | undefined): string[] {
  if (!q?.collect_option_reasons || !a?.option_reasons) return []
  const reasons = new Map(Object.entries(a.option_reasons))
  return (q.options ?? []).flatMap((option) => {
    const reason = reasons.get(option.id)
    if (!reason) return []
    return [t(
      a.selected.includes(option.id) ? 'chatMessage.selectedOptionReason' : 'chatMessage.unselectedOptionReason',
      option.label,
      reason,
    )]
  })
}

function askAnswerLabels(b: BotBlock): string {
  const questions = askQuestions(b)
  if (b.answers && questions.length) {
    return questions.map((q) => {
      const a = b.answers![q.id]
      if (!a) return ''
      return qAnswerLabels(q, a.selected ?? [], a.other_text)
    }).filter(Boolean).join(t('common.listSep')) || ''
  }
  const options = b.options ?? []
  const labels = (b.selected ?? []).map((id) => options.find((o) => o.id === id)?.label ?? id)
  return [...labels, b.other_text].filter(Boolean).join(t('common.listSep'))
}

function qFilled(q: AskQuestion, st: QState): boolean {
  const textOnly = !(q.options?.length) && !!q.allow_other
  if (textOnly) return st.other.trim().length > 0
  if (st.selected.length > 0) return true
  return !!(q.allow_other && st.other.trim().length > 0)
}

function toAnswers(questions: AskQuestion[], states: Record<string, QState>): AskAnswers {
  const answers: AskAnswers = {}
  for (const q of questions) {
    const st = states[q.id] ?? { selected: [], other: '' }
    const entry: AskAnswer = { selected: st.selected }
    if (q.allow_other && st.other.trim()) {
      entry.other_text = st.other.trim()
    }
    if (q.collect_option_reasons && st.reasons) {
      const reasons = Object.entries(st.reasons).map(([id, text]) => [id, text.trim()]).filter(([, text]) => text)
      if (reasons.length) entry.option_reasons = Object.fromEntries(reasons)
    }
    answers[q.id] = entry
  }
  return answers
}

/** Historical chip asks (no kind) keep the memo path. */
function AskMemo({ b }: { b: BotBlock }) {
  const labels = askAnswerLabels(b)
  return (
    <div className="ca-chat__memo">
      <span className="ca-icon">{Icons.check}</span>
      {b.prompt} → {b.status === 'answered' ? labels : b.status === 'expired' ? t('chatMessage.timedOut') : t('chatMessage.canceled')}
    </div>
  )
}

/** #766: empty selection + no other text = Skip (right user bubble with skip copy only). */
function isAskSkipped(b: BotBlock): boolean {
  const questions = askQuestions(b)
  if (b.answers) {
    return questions.every((q) => {
      const a = b.answers![q.id]
      return !a || (!(a.selected?.length) && !(a.other_text?.trim()))
    })
  }
  return !(b.selected?.length) && !(b.other_text?.trim())
}

/** #766: answered ask → right user bubble (same shell as the prompt); never the old left grey 问/答 bar. */
function QuestionAnswered({ b }: { b: BotBlock }) {
  if (b.status !== 'answered') {
    return (
      <div className="ca-chat__memo">
        <span className="ca-icon">{Icons.check}</span>
        {b.prompt} → {b.status === 'expired' ? t('chatMessage.timedOut') : t('chatMessage.canceled')}
      </div>
    )
  }
  const questions = askQuestions(b)
  const first = questions[0]
  const multipleArtboardReviews = questions.filter((q) => q.reviewed_artboards).length > 1
  const plan = multipleArtboardReviews ? null : planPromptParts(first?.prompt || b.prompt || '')
  if (plan) {
    const text = [...plan.lines, plan.question, planAnswerText(b), ...optionReasonLines(first, b.answers?.[first.id])].join('\n')
    return (
      <div className="ca-chat__user" data-testid="ask-answer-bubble" data-ask={isAskSkipped(b) ? 'skip' : 'answer'}>
        <div className="ca-chat__bubble ca-chat__bubble--ask ca-chat__bubble--plan">{text}
          <CopyButton text={text} className="ca-askcopy" testId="ask-answer-copy" icon={Icons.copy} />
        </div>
      </div>
    )
  }
  if (isAskSkipped(b)) {
    return (
      <div className="ca-chat__user" data-testid="ask-answer-bubble" data-ask="skip">
        <div className="ca-chat__bubble ca-chat__bubble--ask">{t('chatMessage.skipThisQuestion')}</div>
      </div>
    )
  }
  const lines: string[] = []
  const multi = questions.length > 1 || !!(b.answers && Object.keys(b.answers).length > 1)
  if (multi) {
    for (const q of questions) {
      const a = b.answers?.[q.id]
      const answer = a ? qAnswerLabels(q, a.selected ?? [], a.other_text) : askAnswerLabels(b)
      if (!answer) continue
      lines.push(`${t('chatMessage.qaAsk')}: ${q.prompt}`)
      lines.push(`${t('chatMessage.qaAnswer')}: ${answer}`)
      lines.push(...optionReasonLines(q, a))
    }
  } else {
    const prompt = questions[0]?.prompt || b.prompt || ''
    const answer = askAnswerLabels(b)
    lines.push(`${t('chatMessage.qaAsk')}: ${prompt}`)
    lines.push(`${t('chatMessage.qaAnswer')}: ${answer}`)
    lines.push(...optionReasonLines(first, b.answers?.[first.id]))
  }
  return (
    <div className="ca-chat__user" data-testid="ask-answer-bubble" data-ask="answer">
      <div className="ca-chat__bubble ca-chat__bubble--ask">{lines.join('\n')}</div>
    </div>
  )
}

function OptionReasonFields({ options, reasons, onChange }: {
  options: NonNullable<AskQuestion['options']>
  reasons?: Record<string, string>
  onChange: (reasons: Record<string, string>) => void
}) {
  return (
    <details className="ca-q__reasons">
      <summary>{t('chatMessage.optionReasons')}</summary>
      {options.map((option) => (
        <label key={option.id} className="ca-q__reason">
          <span>{option.label}</span>
          <textarea
            rows={2}
            maxLength={500}
            value={reasons && Object.hasOwn(reasons, option.id) ? reasons[option.id] : ''}
            onChange={(e) => onChange({ ...reasons, [option.id]: e.target.value })}
            onKeyDown={(e) => e.stopPropagation()}
          />
        </label>
      ))}
    </details>
  )
}

type ReviewCard = { chatId: string | null; askId?: string; questionId?: string }

function QuestionOptionButton({ option, letter, selected, recommended, review, inspect, onPick }: {
  option: AskOption
  letter: string
  selected: boolean
  recommended: boolean
  review?: ReviewCard
  inspect?: { onLoad: (image: ReviewedArtboardImage) => void; onOpen: (button: HTMLButtonElement) => void }
  onPick: () => void
}) {
  const { id, image_url: imageUrl, label, description } = option
  const chatId = review?.chatId
  const askId = review?.askId
  const questionId = review?.questionId
  const [previewUrl, setPreviewUrl] = useState('')
  const [loaded, setLoaded] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!chatId || !askId) return
    const controller = new AbortController()
    let objectUrl: string | undefined
    void reviewedOptionImage(chatId, askId, id, controller.signal, questionId).then((blob) => {
      if (controller.signal.aborted) return
      objectUrl = URL.createObjectURL(blob)
      setPreviewUrl(objectUrl)
    }).catch((err) => {
      if (!controller.signal.aborted) setError(errorText(err))
    })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [chatId, askId, id, questionId])

  const src = review ? previewUrl : imageUrl
  const unavailable = !!review && (!chatId || !askId || !!error)
  const choice = (
    <button
      type="button"
      className="ca-q__opt"
      data-thumb={review || imageUrl ? '' : undefined}
      data-on={selected || undefined}
      aria-pressed={inspect ? selected : undefined}
      disabled={!!review && (!loaded || unavailable)}
      onClick={onPick}
    >
      {src && !unavailable ? (
        <img
          className="ca-q__thumb"
          data-testid="ask-option-thumb"
          src={src}
          alt=""
          onLoad={review ? ({ currentTarget }) => {
            setLoaded(true)
            inspect?.onLoad({ src: currentTarget.src, width: currentTarget.naturalWidth, height: currentTarget.naturalHeight })
          } : undefined}
          onError={review ? () => setError(t('botSettings.unavailable')) : undefined}
        />
      ) : review ? <span className="ca-q__thumb" /> : null}
      <span className="ca-q__letter">{letter}</span>
      <span className="ca-q__copy">
        <span className="ca-q__text">{label}</span>
        {description ? <span className="ca-q__desc" data-testid="ask-option-desc">{description}</span> : null}
        {review && (!loaded || unavailable) && (
          <span className="ca-q__desc" role="status">
            {unavailable ? error || t('botSettings.unavailable') : t('assetPicker.loading')}
          </span>
        )}
      </span>
      {recommended && <span className="ca-q__rec">{t('chatMessage.recommended')}</span>}
    </button>
  )
  if (!inspect) return choice
  return (
    <div className="ca-q__review-option">
      {choice}
      {loaded && !unavailable && (
        <button type="button" className="ca-q__inspect" data-testid="inspect-reviewed-artboard"
          aria-label={t('chatMessage.inspectArtboard', label)} title={t('canvasMenu.viewLarger')}
          onClick={(event) => inspect.onOpen(event.currentTarget)}>
          <span className="ca-icon">{Icons.expand}</span>
        </button>
      )}
    </div>
  )
}

function QuestionBlock({ q, st, review, onChange }: {
  q: AskQuestion; st: QState; review?: ReviewCard; onChange: (next: QState) => void
}) {
  const options = q.options ?? []
  const inspectable = !!(review && q.reviewed_artboards)
  const [reviewImages, setReviewImages] = useState(() => new Map<string, ReviewedArtboardImage>())
  const [preview, setPreview] = useState<{ id: string; trigger: HTMLButtonElement }>()
  const previewOptions = options.map((option, index) => ({
    id: option.id, label: option.label, image: reviewImages.get(option.id), letter: LETTERS[index] ?? String(index + 1),
  }))
  const active = previewOptions.find((option) => option.id === preview?.id)
  const multi = (q.max_selections ?? 1) > 1
  const allowOther = !!q.allow_other
  const textOnly = !options.length && allowOther
  // #763: on choice cards the last row is the inline Other field when allow_other
  // is true. #1003: if allow_other is false, do not render that row (do not show a
  // disabled D); custom ratio or pixels go in Additional notes.
  const recommended = new Set([...(q.defaults ?? []), ...options.filter((o) => o.recommended).map((o) => o.id)])
  const otherLetter = LETTERS[options.length] ?? 'A'
  const showOtherRow = allowOther

  const toggle = (id: string) => {
    // Product lock: pick A–D keeps other text; only moves soft-select (do NOT clear other)
    if (!multi) onChange({ ...st, selected: [id] })
    else {
      const selected = st.selected.includes(id)
        ? st.selected.filter((x) => x !== id)
        : [...st.selected, id].slice(-(q.max_selections ?? 1))
      onChange({ ...st, selected })
    }
  }
  const onOther = (value: string) => {
    // Single-select: typing/filling other clears A–D soft-select; multi: other coexists
    if (!multi && value.trim()) onChange({ ...st, selected: [], other: value })
    else onChange({ ...st, other: value })
  }
  const stealOther = () => {
    // Refocus nonempty other steals soft-select back (deselects A–D); text stays
    if (!multi && st.other.trim() && st.selected.length) onChange({ ...st, selected: [] })
  }
  // Soft-select on other only when it is the active answer (single: no A–D selected; multi: when filled)
  const otherOn = !!st.other.trim() && (multi || st.selected.length === 0)

  const plan = planPromptParts(q.prompt)
  return (
    <div className="ca-q__block">
      {plan ? (
        <>
          <div className="ca-q__plans" data-testid="question-plan-body">
            {plan.lines.map((line) => <div key={line} className="ca-q__plan" data-testid="question-plan-line">{line}</div>)}
          </div>
          <div className="ca-q__prompt">{plan.question}{multi && <span className="ca-q__hint">{t('chatMessage.multipleChoice')}</span>}</div>
        </>
      ) : (
        <div className="ca-q__prompt">{q.prompt}{multi && <span className="ca-q__hint">{t('chatMessage.multipleChoice')}</span>}</div>
      )}
      <div className="ca-q__opts">
        {textOnly ? (
          <div className="ca-q__opt" data-text="" data-on={st.other.trim() ? true : undefined}>
            <span className="ca-q__letter">A</span>
            <input
              type="text"
              className="ca-q__input"
              value={st.other}
              placeholder={q.placeholder || t('chatMessage.writeYourIdea')}
              onChange={(e) => onOther(e.target.value)}
              onKeyDown={(e) => e.stopPropagation()}
            />
          </div>
        ) : (
          <>
            {options.map((o, i) => (
              <QuestionOptionButton
                key={review ? JSON.stringify([review.chatId, review.askId, o.id]) : o.id}
                option={o}
                letter={LETTERS[i] ?? String(i + 1)}
                selected={st.selected.includes(o.id)}
                recommended={recommended.has(o.id)}
                review={review}
                inspect={inspectable ? {
                  onLoad: (image) => setReviewImages((images) => new Map(images).set(o.id, image)),
                  onOpen: (trigger) => setPreview({ id: o.id, trigger }),
                } : undefined}
                onPick={() => toggle(o.id)}
              />
            ))}
            {showOtherRow && (
              <div className="ca-q__opt" data-other="" data-text="" data-on={otherOn || undefined} data-off={!allowOther || undefined}>
                <span className="ca-q__letter">{otherLetter}</span>
                <input
                  type="text"
                  className="ca-q__input"
                  value={st.other}
                  placeholder={q.placeholder || t('chatMessage.other')}
                  disabled={!allowOther}
                  onChange={(e) => onOther(e.target.value)}
                  onFocus={stealOther}
                  onKeyDown={(e) => e.stopPropagation()}
                />
              </div>
            )}
          </>
        )}
      </div>
      {q.collect_option_reasons && (
        <OptionReasonFields options={options} reasons={st.reasons} onChange={(reasons) => onChange({ ...st, reasons })} />
      )}
      {preview && active?.image && (
        <ReviewedArtboardPreview options={previewOptions} active={{ ...active, image: active.image }}
          onPreview={(id) => setPreview({ ...preview, id })}
          onClose={() => {
            setPreview(undefined)
            if (preview.trigger.isConnected) preview.trigger.focus()
          }} />
      )}
    </div>
  )
}

/** #328/#330: reference-style Question card — multi-q + in-card paging. */
function QuestionCard({ b }: { b: BotBlock }) {
  const chatId = useValue(chatIdAtom)
  const questions = askQuestions(b)
  const multipleHtmlReviews = questions.filter((q) => q.reviewed_html_slot).length > 1
  const pageCount = askPageCount(b, questions)
  const allowSkip = b.allow_skip !== false
  const [page, setPage] = useState(1)
  const [furthest, setFurthest] = useState(1)
  const [states, setStates] = useState<Record<string, QState>>(() => initQStates(questions))
  const [error, setError] = useState('')
  const bodyRef = useRef<HTMLDivElement>(null)
  const [atEnd, setAtEnd] = useState(false)
  const syncEnd = () => {
    const el = bodyRef.current
    if (!el) return
    setAtEnd(el.scrollHeight - el.clientHeight <= 2 || el.scrollTop + el.clientHeight >= el.scrollHeight - 2)
  }
  useLayoutEffect(() => { syncEnd() })
  if (b.status !== 'pending') return <QuestionAnswered b={b} />

  const onPage = questions.filter((q) => (q.page ?? 1) === page)
  const pageOk = onPage.every((q) => qFilled(q, states[q.id] ?? { selected: [], other: '' }))
  const allOk = questions.every((q) => qFilled(q, states[q.id] ?? { selected: [], other: '' }))
  const isLast = page >= pageCount
  const showPager = pageCount > 1
  // Payload-driven: every question shares one page, page_count is header chrome only (e.g. 1 of 3).
  // Real multi-page cards (distinct page values, e.g. pose-fission) keep per-page Next.
  const scrollCard = questions.length > 1 && new Set(questions.map((q) => q.page ?? 1)).size === 1
  const shown = scrollCard ? questions : onPage

  const setQ = (id: string, next: QState) => setStates((s) => ({ ...s, [id]: next }))
  const go = (n: number) => {
    const next = Math.max(1, Math.min(pageCount, n))
    setPage(next)
    setFurthest((f) => Math.max(f, next))
  }
  const resolve = (answers: AskAnswers) => {
    const qs = questions
    const flatSel = qs.length === 1 ? (answers[qs[0].id]?.selected ?? []) : []
    const flatOther = qs.length === 1 ? (answers[qs[0].id]?.other_text ?? '') : ''
    void answerAsk(b.ask_id!, flatSel, flatOther, answers).catch((e) => setError(errorText(e)))
  }
  const onSkip = () => resolve(Object.fromEntries(questions.map((q) => [q.id, { selected: [] as string[] }])))
  const onNext = () => { if (!pageOk) return; go(page + 1) }
  const onSubmit = () => { if (!allOk) return; resolve(toAnswers(questions, states)) }
  const onScrollNext = () => {
    const el = bodyRef.current
    if (!el) return
    el.scrollBy({ top: Math.max(80, el.clientHeight * 0.85), behavior: 'smooth' })
  }

  return (
    <div className="ca-q" data-scroll-card={scrollCard || undefined}>
      <div className="ca-q__head">
        <div className="ca-q__label"><span className="ca-icon">{Icons.question}</span>{t('chatMessage.question')}</div>
        {showPager && (
          <div className="ca-q__page">
            {scrollCard ? (
              <>
                <button type="button" className="ca-q__chev" disabled={true} aria-label={t('chatMessage.prevPage')}>
                  <span className="ca-icon ca-q__chev-icon ca-q__chev-icon--left">{Icons.next}</span>
                </button>
                <span>{t('chatMessage.pageOf', page, pageCount)}</span>
                <button type="button" className="ca-q__chev" disabled={true} aria-label={t('chatMessage.nextPage')}>
                  <span className="ca-icon ca-q__chev-icon">{Icons.next}</span>
                </button>
              </>
            ) : (
              <>
                <button type="button" className="ca-q__chev" disabled={page <= 1} aria-label={t('chatMessage.prevPage')} onClick={() => go(page - 1)}>
                  <span className="ca-icon ca-q__chev-icon ca-q__chev-icon--left">{Icons.next}</span>
                </button>
                <span>{t('chatMessage.pageOf', page, pageCount)}</span>
                <button type="button" className="ca-q__chev" disabled={page >= pageCount || (page >= furthest && !pageOk)} aria-label={t('chatMessage.nextPage')} onClick={() => { if (page < furthest || pageOk) go(page + 1) }}>
                  <span className="ca-icon ca-q__chev-icon">{Icons.next}</span>
                </button>
              </>
            )}
          </div>
        )}
      </div>
      <div className="ca-q__body" ref={bodyRef} onScroll={syncEnd} data-testid="question-body">
        {shown.map((q) => (
          <QuestionBlock
            key={q.reviewed_html_slot || q.reviewed_artboards ? JSON.stringify([chatId, b.ask_id, q.id]) : q.id}
            q={q}
            st={states[q.id] ?? { selected: [], other: '' }}
            review={q.reviewed_html_slot || q.reviewed_artboards
              ? { chatId, askId: b.ask_id, questionId: q.reviewed_artboards || multipleHtmlReviews ? q.id : undefined }
              : undefined}
            onChange={(next) => setQ(q.id, next)}
          />
        ))}
      </div>
      {error && <div className="ca-chat__hint">{error}</div>}
      <div className="ca-q__foot">
        {allowSkip && <button type="button" className="ca-q__skip" onClick={onSkip}>{t('chatMessage.skip')}</button>}
        {scrollCard ? (
          atEnd ? (
            <button type="button" className="ca-q__submit" disabled={!allOk} onClick={onSubmit}>{t('chatMessage.submit')} <span className="ca-q__key">↵</span></button>
          ) : (
            <button type="button" className="ca-q__submit" onClick={onScrollNext}>{t('chatMessage.next')} <span className="ca-q__key">↵</span></button>
          )
        ) : isLast ? (
          <button type="button" className="ca-q__submit" disabled={!allOk} onClick={onSubmit}>{t('chatMessage.submit')} <span className="ca-q__key">↵</span></button>
        ) : (
          <button type="button" className="ca-q__submit" disabled={!pageOk} onClick={onNext}>{t('chatMessage.next')} <span className="ca-q__key">↵</span></button>
        )}
      </div>
    </div>
  )
}

/** run_approval keeps the chip one-click Ask UI. */
function Ask({ b }: { b: BotBlock }) {
  const [picked, setPicked] = useState<string[]>([])
  const [other, setOther] = useState('')
  const [error, setError] = useState('')
  const multi = (b.max_selections ?? 1) > 1
  const options = b.options ?? []
  if (b.status !== 'pending') return <AskMemo b={b} />
  const toggle = (id: string) => setPicked(multi ? (picked.includes(id) ? picked.filter((x) => x !== id) : [...picked, id]) : [id])
  const submit = (selected: string[]) => void answerAsk(b.ask_id!, selected, other.trim()).catch((e) => setError(errorText(e)))
  return (
    <div className="ca-ask">
      <div className="ca-ask__title">{b.prompt}{multi && <span className="ca-menu__key">{t('chatMessage.multipleChoice')}</span>}</div>
      <div className="ca-panel__chips">
        {options.map((o) => (
          <button key={o.id} type="button" className="ca-panel__chip" title={o.description} data-on={picked.includes(o.id) || undefined} onClick={() => (b.kind === 'run_approval' ? submit([o.id]) : toggle(o.id))}>{o.label}</button>
        ))}
      </div>
      {b.allow_other && <input className="ca-panel__input" value={other} placeholder={t('chatMessage.orWriteYourOwn')} onChange={(e) => setOther(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />}
      {error && <div className="ca-chat__hint">{error}</div>}
      {b.kind !== 'run_approval' && (
        <div className="ca-panel__foot">
          <button type="button" className="ca-panel__primary" disabled={!picked.length && !other.trim()} onClick={() => submit(picked)}>{t('chatMessage.submit')}</button>
        </div>
      )}
    </div>
  )
}

/** #763/#769: quiet empty 输出中… / Outputting… chrome (rail row, bordered status, footer) when:
 * - a question is open, or just ended and reply text has not started yet (#763), or
 * - the turn is already done, or
 * - after an ask the reply text is present and no non-ask tool is still pending (#769 wait / completed reply).
 * Do not quiet a plain generating turn with no ask (keeps Outputting… while streaming). */
export function askQuiet(m: BotMessage) {
  let at = -1
  m.blocks.forEach((b, i) => { if (b.type === 'ask') at = i })
  if (at < 0) return m.status !== 'streaming'
  const after = m.blocks.slice(at + 1)
  const replied = after.some((b) => b.type === 'text' && (b.text ?? '').trim() !== '')
  if (!replied) return true
  if (m.status !== 'streaming') return true
  // Reply text is already on screen — stay quiet unless a real tool is still running.
  return !after.some((b) => {
    if (b.type !== 'tool_use') return false
    if (toolName(b.name) === 'ask_user') return false
    if (!b.id) return !after.some((x) => x.type === 'tool_result')
    return !m.blocks.some((x) => x.type === 'tool_result' && x.id === b.id)
  })
}

/** #763: a pending question card docks directly above the composer (not inline in the timeline). */
export function isDockedQuestion(b: BotBlock) {
  return b.type === 'ask' && b.status === 'pending' && b.kind !== 'plan_quote' && b.kind !== 'run_approval' && b.kind !== OVER_QUOTE.kind
}

export function renderAsk(b: BotBlock, key: string | number) {
  if (b.kind === 'plan_quote') return <PlanQuote key={key} b={b} />
  if (b.kind === 'run_approval') return <Ask key={key} b={b} />
  if (b.kind === OVER_QUOTE.kind) return <OverQuote key={key} b={b} />
  // New question cards (kind=question) and in-flight pending without kind use QuestionCard.
  // Historical answered chips without kind keep the memo path.
  if (b.status !== 'pending' && b.kind !== 'question') return <AskMemo key={key} b={b} />
  return <QuestionCard key={key} b={b} />
}

/** #393: over-quote confirm. A dedicated card (never QuestionCard): the same cost-confirm card as a plan quote,
 * built from the shared bot/over_quote.json schema. 确认 answers [confirm], 先到这里 / dismiss answers [decline]. */
export function OverQuote({ b }: { b: BotBlock }) {
  const [error, setError] = useState('')
  const askId = b.ask_id
  const pending = b.status === 'pending'
  const copy = OVER_QUOTE.copy[lang === 'zh' ? 'zh' : 'en']
  const credits = (b as BotBlock & { credits?: number }).credits
  const body = credits != null ? copy.body.replace('{credits}', String(credits)) : (b.prompt ?? '')
  if (pending && askId) {
    const answer = quoteAnswer(askId)
    return (
      <>
        <ChatInlineConfirm
          title={t('jobs.confirmTitle')}
          desc={body}
          okLabel={t('jobs.confirmOk')}
          cancelLabel={copy.decline}
          testId="chat-inline-overquote"
          onConfirm={async () => {
            await answer([OVER_QUOTE.confirm])
          }}
          onCancel={() => {
            void answer([OVER_QUOTE.decline]).catch((e) => setError(errorText(e)))
          }}
        />
        {error ? <div className="ca-chat__hint">{error}</div> : null}
      </>
    )
  }
  if (pending) return error ? <div className="ca-chat__hint">{error}</div> : null
  const ok = b.status === 'answered' && (b.selected ?? []).includes(OVER_QUOTE.confirm)
  return (
    <div className="ca-chat__memo" data-kind={OVER_QUOTE.kind}>
      <span className="ca-icon">{ok ? Icons.check : Icons.close}</span>
      {body} → {ok ? t('jobs.confirmOk') : b.status === 'expired' ? t('chatMessage.timedOut') : copy.decline}
    </div>
  )
}

/** #235: the plan total uses the same cost-confirm card as a single job. No second card, no new styles. */
function PlanQuote({ b }: { b: BotBlock }) {
  const [error, setError] = useState('')
  const askId = b.ask_id
  const pending = b.status === 'pending'
  if (pending && askId) {
    const answer = quoteAnswer(askId)
    return (
      <>
        <ChatInlineConfirm
          title={t('jobs.confirmTitle')}
          desc={b.prompt ?? ''}
          okLabel={t('jobs.confirmOk')}
          lines={b.lines ?? []}
          totalLabel={b.total_label}
          total={b.total}
          testId="chat-inline-planquote"
          onConfirm={async () => {
            setAgentPlanConfirmed(true)
            try {
              await answer(['start'])
            } catch (e) {
              setAgentPlanConfirmed(false)
              setError(errorText(e))
              throw e
            }
          }}
          onCancel={() => {
            setAgentPlanConfirmed(false)
            void answer(['cancel']).catch((e) => setError(errorText(e)))
          }}
        />
        {error ? <div className="ca-chat__hint">{error}</div> : null}
      </>
    )
  }
  if (pending) return error ? <div className="ca-chat__hint">{error}</div> : null
  const started = b.status === 'answered' && (b.selected ?? []).includes('start')
  return (
    <div className="ca-chat__memo">
      <span className="ca-icon">{started ? Icons.check : Icons.close}</span>
      {b.prompt} → {started ? t('jobs.confirmOk') : b.status === 'expired' ? t('chatMessage.timedOut') : t('chatMessage.canceled')}
    </div>
  )
}

function Task({ editor, b }: { editor: Editor; b: BotBlock }) {
  return (
    <div className="ca-chat__task">
      <div className="ca-chat__step">
        <span className="ca-icon">{b.detail?.tool === 'generate_image' ? Icons.genImage : Icons.genVideo}</span>
        <span>{b.label}</span>
        <span className="ca-chat__status">{b.error ? t('chatMessage.generationFailed') : b.srcs ? '' : t('chatMessage.generating')}</span>
      </div>
      {b.srcs && <div className="ca-chat__thumbs">{b.srcs.map((s) => <Thumb key={s} editor={editor} src={s} />)}</div>}
    </div>
  )
}

function Plan({ b, live }: { b: BotBlock; live: boolean }) {
  const steps: { text?: string; status?: string }[] = Array.isArray(b.input?.steps) ? b.input.steps : []
  const done = steps.filter((s) => s.status === 'done').length
  return (
    <div className="ca-plan" data-live={live || undefined}>
      <div className="ca-plan__head"><span>{t('bot.plan')}</span><span className="ca-chat__status">{done}/{steps.length}</span></div>
      {steps.map((s, i) => (
        <div key={i} className="ca-plan__step" data-status={s.status}>
          <span className="ca-plan__mark">{s.status === 'done' && Icons.check}</span>
          <span>{s.text}</span>
        </div>
      ))}
    </div>
  )
}

/** Visible sentence for a failed generate row. The plan gate and model failures both land here. */
function toolErrorLine(result?: BotBlock): string {
  return visibleToolError(result?.text)
}

type LayoutTrace = Pair & { order: number }

function completedLayoutStep(use: BotBlock, result: BotBlock | undefined, i: number, order: number): LayoutTrace | undefined {
  const name = toolName(use.name)
  if ((name !== 'add_shape' && name !== 'add_text') || result?.status !== 'success'
      || (result.name && toolName(result.name) !== name) || stepState(result) !== 'done') return
  try {
    const payload = JSON.parse(result.text ?? '') as { id?: unknown; error?: unknown } | null
    if (typeof payload?.id === 'string' && payload.id.startsWith('shape:') && !payload.error) return { use, result, i, order }
  } catch { /* Older tool replies can contain plain text. */ }
}

type ProcessStep = {
  key: string
  kind: ProcessKind
  label: string
  live: boolean
  blockIndex?: number
  /** #825: Auto routing reason on hover; manual picks leave this unset (no reason UI). */
  title?: string
  /** #421: generation (or linked wait) failed — row reads as failed, not done. */
  error?: boolean
  /** Plan-gate and model failures: the tool result sentence, not only the word Failed. */
  errorText?: string
  /** #437: the search source's real favicon, shown before the page count. */
  favicon?: string
  text?: string
  /** CSS aspect-ratio when known from tool/job; chat hero defaults via tokens otherwise. */
  aspectRatio?: string
  /** #382: memory ids for the memory_updated row. */
  memoryIds?: string[]
  /** #423: texts written this turn — shown as 「已保存 N 条」 detail under the row. */
  memoryTexts?: string[]
  layout?: LayoutTrace
}

/** #437: canonical visual order for consecutive memory rows (retrieved → updating → updated). */
const MEM_STEP_ORDER: Record<string, number> = {
  memory_retrieved: 0,
  memory_updating: 1,
  memory_updated: 2,
}
function orderMemorySteps(steps: ProcessStep[]): ProcessStep[] {
  const out: ProcessStep[] = []
  let i = 0
  while (i < steps.length) {
    if (!steps[i].kind.startsWith('memory_')) {
      out.push(steps[i++])
      continue
    }
    const run: ProcessStep[] = []
    while (i < steps.length && steps[i].kind.startsWith('memory_')) run.push(steps[i++])
    run.sort((a, b) => (MEM_STEP_ORDER[a.kind] ?? 9) - (MEM_STEP_ORDER[b.kind] ?? 9))
    out.push(...run)
  }
  return out
}

/** #326/#420: multi-step process rail (solid spine · status card outside; canvas tools stay on rail). */
function ProcessTimeline({ editor, steps: rawSteps, preview }: { editor: Editor; steps: ProcessStep[]; preview?: (index: number) => ReactNode }) {
  const steps = orderMemorySteps(rawSteps)
  const rows: { step: ProcessStep; group?: LayoutTrace[] }[] = []
  for (const step of steps) {
    const adjacent = rows.at(-1)
    const previous = adjacent?.group?.at(-1) ?? adjacent?.step.layout
    if (adjacent && previous && step.layout && step.layout.order === previous.order + 1
        && toolName(step.layout.use.name) === toolName(previous.use.name)) {
      const group = adjacent.group ??= [previous]
      group.push(step.layout)
    } else {
      rows.push({ step })
    }
  }
  const [openKey, setOpenKey] = useState<string | null>(null)
  const live = steps.find((s) => s.live)
  // #356/#358: flat grey media hero under live image/video only (sibling — not a new kind);
  // left edge = icon column (reference), not indented to label column
  const mediaHero = live && (live.kind === 'image' || live.kind === 'video') ? live : undefined
  return (
    <div className="ca-process" data-live={live ? true : undefined}>
      <div className="ca-process__steps">
        {rows.map(({ step: s, group }) => {
          const isMemory = s.kind === 'memory_updated'
          const isRefAnalysis = s.kind === 'ref_analysis'
          const memKind = s.kind === 'memory_retrieved' || s.kind === 'memory_updating' || s.kind === 'memory_updated'
          const shine = s.live && !memKind
          // #382 fix: memory row uses the same row structure as the thought row (one rowbtn, same classes)
          // #627: ref_analysis expands like thought; chevron on the label matches live CN step-rail
          const canOpen = !!group || ((s.kind === 'thought' || isRefAnalysis) && !!s.text?.trim()) || isMemory
          const open = openKey === s.key
          const row = (
            <>
              <span className={`ca-process__icon ca-process__icon--${s.kind}`} data-kind={s.kind}>
                <span className="ca-icon">{PROCESS_ICONS[s.kind]}</span>
              </span>
              {/* #413: a live thought on the rail shows its latest line inline, like the lone Thought tip */}
              {s.live && s.kind === 'thought' && !open && thoughtCollapsedTip(s.text ?? '') ? (
                <span className="ca-process__inline">
                  <span className="ca-process__label ca-process__label--active">{s.label}</span>
                  <span className="ca-chat__arg ca-process__arg" data-testid="live-thought-inline">{thoughtCollapsedTip(s.text ?? '')}</span>
                </span>
              ) : (
                (() => {
                  const labelEl = (
                    <span
                      className={shine ? 'ca-process__label ca-process__label--active' : 'ca-process__label'}
                      data-testid={(s.kind === 'image' || s.kind === 'video') ? 'auto-model-label' : undefined}
                      aria-label={s.title || undefined}
                    >
                      {s.favicon && <Favicon src={s.favicon} />}
                      <span className="ca-process__labeltext">{group ? `${s.label} ×${group.length}` : s.label}</span>
                      {group && <span className="ca-process__layout-chevron ca-icon" aria-hidden="true">{Icons.chevron}</span>}
                      {isMemory && <span className="ca-process__memchev ca-icon" data-testid="memory-updated-chev">{Icons.memoryChev}</span>}
                      {isRefAnalysis && <span className="ca-process__memchev ca-icon" data-testid="ref-analysis-chev">{Icons.memoryChev}</span>}
                    </span>
                  )
                  // #825: Auto reason via existing <Tip> only — never native title (double tips)
                  return s.title
                    ? <Tip label={s.title} wide>{labelEl}</Tip>
                    : labelEl
                })()
              )}
            </>
          )
          const onMemory = () => {
            // #436: open the same memory dialog; do not highlight the just-written entry
            openMemoryDialog()
          }
          const card = s.kind === 'search_pages' && (
            <div key={`${s.key}-card`} className="ca-process__card" data-testid="web-search-card">
              <span className="ca-process__cardtitle">{t('chatMessage.webSearchDone')}</span>
              <span className="ca-process__cardart">{Icons.searchFolder}</span>
            </div>
          )
          // #442 v6: a display:contents group so the card is a sibling of its 24px row, at the icon x
          // #423: always-visible 「已保存 N 条」 + entry list under the memory row; click still opens dialog (#436)
          const memTexts = isMemory ? (s.memoryTexts ?? []).filter(Boolean) : []
          const memDetail = memTexts.length > 0 && (
            <div className="ca-process__memdetail" data-testid="memory-saved-detail">
              <div className="ca-process__memcount">{t('chatMessage.memorySavedCount', memTexts.length)}</div>
              <ul className="ca-process__memlist">
                {memTexts.map((tx, i) => <li key={i}>{tx}</li>)}
              </ul>
            </div>
          )
          return (
            <div key={s.key} className="ca-process__group">
            <div className="ca-process__row" data-live={s.live || undefined} data-kind={s.kind} data-error={s.error || undefined} data-testid={isMemory ? 'memory-updated-row' : s.kind === 'memory_retrieved' ? 'memory-retrieved-row' : s.kind === 'memory_updating' ? 'memory-updating-row' : s.error ? 'process-row-failed' : undefined}>
              {canOpen ? (
                <button
                  type="button"
                  className={group ? 'ca-process__rowbtn ca-process__layout-toggle' : 'ca-process__rowbtn'}
                  onClick={isMemory ? onMemory : () => setOpenKey(open ? null : s.key)}
                  aria-expanded={isMemory ? undefined : open}
                  data-testid={group ? 'layout-tool-group' : isMemory ? 'memory-updated-open' : undefined}
                >
                  {row}
                </button>
              ) : row}
              {/* #442: each step group owns its rail segment (icon column centre, below its icon); none beside the model row */}
              {s.kind !== 'image' && <span className="ca-process__spine" data-testid="process-rail" aria-hidden="true" />}
            </div>
            {card}
            {memDetail}
            {group && open && (
              <div className="ca-process__detail ca-process__layout-detail" data-testid="layout-tool-group-details">
                {group.map((entry) => <Step key={entry.i} editor={editor} use={entry.use} result={entry.result} thumbs={false} />)}
              </div>
            )}
            {s.errorText ? <div className="ca-process__errtext" data-testid="process-row-error">{s.errorText}</div> : null}
            {preview && s.blockIndex !== undefined ? preview(s.blockIndex) : null}
            </div>
          )
        })}
      </div>
      {/* #356/#358: image/video live → title then hero; no bordered status between.
          #437: memory_* live is process-row only — never a ca-process__status bubble (would hijack 输出中…). */}
      {live && !mediaHero && live.kind !== 'thought' && !live.kind.startsWith('memory_') && <div className="ca-process__status">{live.label}</div>}
      {mediaHero && (
        <div
          className="ca-media-hero"
          data-kind={mediaHero.kind}
          aria-hidden="true"
          style={mediaHero.aspectRatio ? { aspectRatio: mediaHero.aspectRatio } : undefined}
        />
      )}
      {steps.map((s) => (
        openKey === s.key && s.text?.trim() ? (
          <div key={`d-${s.key}`} className="ca-process__detail">{s.text.trim()}</div>
        ) : null
      ))}
    </div>
  )
}


/** #766: collapsed Thought preview is 正文 — must not show ask_user.
 * Pick the last line that does not mention the tool (case-insensitive).
 * Expanded thinking body keeps the raw text (tool names OK there). */
export function thoughtCollapsedTip(text: string): string {
  const lines = text.trim().split('\n').map((l) => l.trim()).filter(Boolean)
  for (let i = lines.length - 1; i >= 0; i--) {
    if (!/ask_user/i.test(lines[i]!)) return lines[i]!
  }
  return ''
}

function Thought({ text, live }: { text: string; live: boolean }) {
  const [open, setOpen] = useState(false)
  const tip = thoughtCollapsedTip(text)
  return (
    <div className="ca-chat__tool ca-chat__thought" data-live={live || undefined} data-open={open || undefined}>
      <button type="button" className="ca-chat__step" onClick={() => setOpen(!open)}>
        <span className="ca-chat__thinkicon"><span className="ca-icon">{Icons.think}</span></span>
        <span className="ca-chat__thinklabel">{live ? liveThoughtLabel() : t('chatMessage.thought')}</span>
        {!open && tip ? <span className="ca-chat__arg">{tip}</span> : null}
        <span className="ca-chat__chev ca-icon">{Icons.chevron}</span>
      </button>
      {open && <div className="ca-chat__io ca-chat__thoughttext">{text.trim()}</div>}
    </div>
  )
}

type Pair = { use: BotBlock; result?: BotBlock; i: number }

function StepGroup({ editor, steps, stopped }: { editor: Editor; steps: Pair[]; stopped?: boolean }) {
  const [open, setOpen] = useState(false)
  const failed = steps.filter((s) => s.result?.status === 'error').length
  return (
    <div className="ca-chat__tool" data-open={open || undefined}>
      <button type="button" className="ca-chat__step" onClick={() => setOpen(!open)}>
        <span className="ca-icon">{failed || stopped ? Icons.close : Icons.check}</span>
        <span>{t('chatMessage.usedTools', steps.length)}</span>
        <span className="ca-chat__arg">{[...new Set(steps.map((s) => toolLabel(s.use.name)))].join(t('common.listSep'))}</span>
        <span className="ca-chat__chev ca-icon">{Icons.chevron}</span>
      </button>
      {open && <div className="ca-chat__group">{steps.map((s) => <Step key={s.i} editor={editor} use={s.use} result={s.result} thumbs={false} />)}</div>}
    </div>
  )
}


/** Image/video gen tools that mark a Done turn for #360 feedback. */
const MEDIA_DONE_TOOLS = new Set([...IMAGE_PROCESS_TOOLS, ...VIDEO_TOOLS])

function isMediaDoneMessage(m: BotMessage): boolean {
  return m.blocks.some((b) => {
    if (b.type === 'tool_use') return MEDIA_DONE_TOOLS.has(toolName(b.name))
    if (b.type === 'task') {
      const tool = String((b as any).detail?.tool ?? (b as any).tool ?? '')
      return MEDIA_DONE_TOOLS.has(tool) || tool.includes('image') || tool.includes('video') || tool.includes('animate')
    }
    return false
  })
}

type MsgFeedback = 'up' | 'down' | null

function readMsgFeedback(messageId: string): MsgFeedback {
  const v = readLocal(`comfyart.msgFeedback.${messageId}`)
  return v === 'up' || v === 'down' ? v : null
}

/** #360: quiet outline 👍/👎 under Done summary — never suggestion chips. */
function DoneFeedback({ messageId }: { messageId: string }) {
  const [value, setValue] = useState<MsgFeedback>(() => readMsgFeedback(messageId))
  const pick = (v: 'up' | 'down') => {
    const next: MsgFeedback = value === v ? null : v
    setValue(next)
    writeLocal(`comfyart.msgFeedback.${messageId}`, next ?? '')
  }
  return (
    <div className="ca-chat__feedback" data-value={value || undefined} data-testid="chat-done-feedback">
      <button
        type="button"
        className="ca-chat__fb"
        data-on={value === 'up' || undefined}
        aria-label={t('chatMessage.thumbsUp')}
        aria-pressed={value === 'up'}
        onClick={() => pick('up')}
      >
        <span className="ca-icon">{Icons.thumbsUp}</span>
      </button>
      <button
        type="button"
        className="ca-chat__fb"
        data-on={value === 'down' || undefined}
        aria-label={t('chatMessage.thumbsDown')}
        aria-pressed={value === 'down'}
        onClick={() => pick('down')}
      >
        <span className="ca-icon">{Icons.thumbsDown}</span>
      </button>
    </div>
  )
}

function retryAngleSlot(slot: AngleSlot) {
  const text = slot.kind === 'preview' ? t('bot.angleRetryPreview') : t('bot.angleRetryFinal', slot.panel || slot.id)
  void sendMessage({ text, refs: [], docs: [], kits: [] })
}

export function AssistantBlocks({ editor, m, dockAsks, suppressPlan }: { editor: Editor; m: BotMessage; dockAsks?: boolean; suppressPlan?: boolean }) {
  const results = new Map(m.blocks.filter((b) => b.type === 'tool_result' && b.id).map((b) => [b.id, b]))
  const toolIdCounts = new Map<string, number>()
  for (const block of m.blocks) {
    if (block.id && (block.type === 'tool_use' || block.type === 'tool_result')) {
      toolIdCounts.set(block.id, (toolIdCounts.get(block.id) ?? 0) + 1)
    }
  }
  const resultOf = (b: BotBlock, i: number) => (b.id ? results.get(b.id) : m.blocks[i + 1]?.type === 'tool_result' ? m.blocks[i + 1] : undefined)
  const isPlan = (b: BotBlock) => b.type === 'tool_use' && toolName(b.name) === 'update_plan'
  const plan = m.blocks.filter(isPlan).at(-1)
  const angle = [...m.blocks].reverse().find((b) => b.type === 'multi_angle_progress')
  const done = m.status !== 'streaming'
  const quiet = askQuiet(m) // #763: no 输出中… shell while a question is open / just answered or skipped
  const media = done ? chatGenerationOutputs(m.blocks.flatMap((b, index) => {
    if (b.type !== 'tool_use' || toolName(b.name) === 'wait_generation') return []
    const result = resultOf(b, index)
    const kind = processKindOf(b, { result })
    if ((kind !== 'image' && kind !== 'video') || needsInputOnly(result)) return []
    const state = stepState(result)
    return [{ index, result, canOwn: state !== 'error' && state !== 'cancelled' }]
  }), m.blocks.filter((b) => b.type === 'tool_result' && toolName(b.name) === 'wait_generation')) : undefined
  const preview = (index?: number) => {
    const srcs = media?.previews.get(index)
    return srcs?.length
      ? <div key={`results-${index ?? 'unbound'}`} className="ca-chat__thumbs ca-chat__results">{srcs.map((s) => <Thumb key={s} editor={editor} src={s} />)}</div>
      : null
  }
  const items: ReactNode[] = []
  const rails = new Map<number, ProcessStep[]>()
  let run: Pair[] = []
  let proc: ProcessStep[] = []
  const flush = (stopped = false) => {
    if (run.length > 1) items.push(<StepGroup key={`g${run[0].i}`} editor={editor} steps={run} stopped={stopped} />)
    else if (run.length) items.push(<Step key={run[0].i} editor={editor} use={run[0].use} result={run[0].result} thumbs={false} />)
    run = []
  }
  let created: CreatedSkill[] = []
  const flushProc = () => {
    if (!proc.length) return
    const onlyThought = proc.every((s) => s.kind === 'thought')
    // #325 single Thought row stays on Thought tip specs (no rail)
    if (onlyThought && proc.length === 1) {
      const s = proc[0]
      items.push(<Thought key={s.key} text={s.text ?? ''} live={!!s.live} />)
    } else {
      rails.set(items.length, proc)
      items.push(null)
    }
    // #650 follow-up: the created-skill card sits right under the rail holding 「Skill Created」
    created.forEach((c) => items.push(<SkillCreatedCard key={`sc${c.id}`} skill={c} />))
    created = []
    proc = []
  }
  // #413: an in-loop memory add shows as the 记忆已更新 › row, not as a tool row
  const memBlocks = m.blocks.filter((b) => b.type === 'memory_updated')
  const memCalls = new Set(memBlocks.flatMap((b) => [b.tool_id, ...(b.tool_ids ?? [])]).filter(Boolean))
  // #423: at most one 记忆已更新 › row per turn; older saved turns with several blocks fold into the first
  const firstMem = memBlocks[0]
  const memIdsAll = [...new Set(memBlocks.flatMap((b) => b.memory_ids ?? []))]
  // #423: texts for 「已保存 N 条」 detail (deduped, order preserved)
  const memTextsAll = [...new Set(memBlocks.flatMap((b) => b.texts ?? []).filter(Boolean))]
  // #423: memory add never shows a raw tool row, incl. a no-op identical repeat (no 记忆已更新 › row either)
  const memAddIds = new Set(m.blocks.filter((b) => b.type === 'tool_use' && toolName(b.name) === 'memory' && (b.input as { action?: string } | undefined)?.action === 'add').map((b) => b.id))
  const hideMemCall = (b: BotBlock) => (b.type === 'tool_use' || b.type === 'tool_result') && toolName(b.name) === 'memory' && !!b.id
    && (memCalls.has(b.id) || memAddIds.has(b.id))
  let planShown = false
    // #627: thinking after an image/video gen row → ref_analysis (参考素材分析结束), not a second 思考完成
  let sawMediaGen = false
  let layoutOrder = 0
  m.blocks.forEach((b, i) => {
    if (b.type !== 'tool_result') layoutOrder += 1
    // #763: ask_user never paints its own 向你提问 timeline row (the docked card is the status)
    if ((b.type === 'tool_use' || b.type === 'tool_result') && toolName(b.name) === 'ask_user') return
    // #926: a call that only asked the user for input (nothing submitted) has no 生成图像 / tool row
    if (b.type === 'tool_use' && needsInputOnly(resultOf(b, i))) return
    if (hideMemCall(b)) {
      // #437: memory write in flight → 记忆更新中 (no ›); becomes 记忆已更新 › when memory_updated lands
      if (
        !done
        && b.type === 'tool_use'
        && (b.input as { action?: string } | undefined)?.action === 'add'
        && !!b.id
        && !memCalls.has(b.id)
        && !resultOf(b, i)
      ) {
        flush()
        proc.push({
          key: `p${i}-updating`,
          kind: 'memory_updating',
          label: processLabel('memory_updating', true),
          live: true,
        })
      }
      return
    }
    // #437: a finished turn has no 等待结果 row; model-name row → result images → text
    if (done && b.type === 'tool_use' && toolName(b.name) === 'wait_generation') return
    if (b.type === 'memory_updated' && b !== firstMem) return
    if (b.type === 'multi_angle_progress') {
      if (planShown) return
      planShown = true
      flushProc()
      flush()
      items.push(<AngleProgress key={`angle${i}`} block={b} onRetry={retryAngleSlot} />)
      return
    }
    if (isPlan(b)) {
      if (angle || suppressPlan) {
        if (angle && !planShown) {
          planShown = true
          flushProc()
          flush()
          items.push(<AngleProgress key={`angle${i}`} block={angle} onRetry={retryAngleSlot} />)
        }
        return
      }
      if (planShown) return
      planShown = true
      flushProc()
      flush()
      items.push(<Plan key={`p${i}`} b={plan!} live={!done} />)
      return
    }
    // #326: process-eligible blocks join the rail (live + done); skip tool_result siblings
    // Resolve kind with result context (search_pages needs tool_result count)
    const result = b.type === 'tool_use' ? resultOf(b, i) : undefined
    const stepLiveProbe = !done && (
      i === m.blocks.length - 1
      || (b.type === 'tool_use' && !result && !m.blocks.slice(i + 1).some((x) => processKindOf(x)))
    )
    let kindResolved = processKindOf(b, { result, live: stepLiveProbe })
    // #627: post-image/video thinking paints as 参考素材分析结束 (live pin), never a visible second 思考完成
    if (kindResolved === 'thought' && b.type === 'thinking' && sawMediaGen) kindResolved = 'ref_analysis'
    if (kindResolved === 'image' || kindResolved === 'video') sawMediaGen = true
    if (kindResolved && (b.type === 'thinking' ? !!b.text?.trim() : true) && b.type !== 'tool_result') {
      // When done, process tool_use still rails (muted); do not also fold into StepGroup
      if (b.type === 'tool_use' || b.type === 'thinking' || b.type === 'memory_updated') {
        flush() // non-process tool run ends before process rail
        const stepLive = stepLiveProbe
        // Writing-code sub-steps: ensure a muted `code` header row precedes the first sub-kind
        if (CODE_SUB_KINDS.has(kindResolved) && !proc.some((s) => s.kind === 'code')) {
          proc.push({
            key: `p${i}-code`,
            kind: 'code',
            label: processLabel('code', false),
            live: false,
          })
        }
        if (kindResolved === 'skill_created') { const c = skillCreatedOf(b, result); if (c) created.push(c) }
        const pages = kindResolved === 'search_pages' ? searchResultCount(b, result) : undefined
        // #825: prefer model_choice from the tool result (table Auto + reason); fall back to input model id.
        let model: string | undefined
        let modelTitle: string | undefined
        if (kindResolved === 'image' || kindResolved === 'video') {
          // Prefer model_choice on the tool result. Live Auto (no result yet) → just "Auto".
          // Legacy done cards without model_choice / model → leave model unset (tool fallback label; never empty Auto).
          const fromResult = modelChoiceOfResult(result?.text)
          const named = processModelName(b.input)
          const input = (b.input || {}) as Record<string, unknown>
          const autoIn = inputIsAuto(input)
          const fromInput = input.model_choice && typeof input.model_choice === 'object'
            ? input.model_choice as import('../autoPill').ModelChoice
            : null
          const skill = typeof input.skill === 'string' ? input.skill : ''
          let choice = fromResult || fromInput
          if (!choice && stepLiveProbe && autoIn) choice = { auto: true as const, ...(named ? { model: named } : {}) }
          if (!choice && named) {
            // #953: a model in the tool input is not "you named this model" when Auto
            // or a skill routed it (agent-filled / skill-fixed). Only a bare non-skill
            // manual pick keeps the user-named reason.
            if (autoIn || skill) {
              choice = skill
                ? { auto: true as const, model: named, skill, category: 'skill', reason: skillPinReason(skill) }
                : { auto: true as const, model: named }
            } else {
              choice = { auto: false as const, model: named, reason: { zh: '你指定了这个模型', en: 'you named this model' } }
            }
          }
          if (choice) {
            const labelChoice = stepLiveProbe && choice.auto && !choice.model ? { auto: true as const } : choice
            // Done Auto without a concrete model id → do not paint a lone "Auto" (legacy).
            if (!(choice.auto && !choice.model && !stepLiveProbe)) {
              model = autoPillLabel(labelChoice) ?? undefined
              modelTitle = autoPillTooltip(choice, lang) ?? undefined
            }
          }
        }
        const aspectRatio = (kindResolved === 'image' || kindResolved === 'video') ? processAspectRatio(b.input) : undefined
        // #430: updating an existing entry shows 记忆已读取 (not clickable) right before 记忆已更新 ›
        if (b.type === 'memory_updated' && memBlocks.some((x) => (x.updated_ids ?? []).length > 0)) {
          proc.push({ key: `p${i}-read`, kind: 'memory_retrieved', label: processLabel('memory_retrieved', false), live: false })
        }
        // #421: a failed generate_* (or its wait_generation) must not read as the done/success row
        const ownState = result ? stepState(result) : undefined
        let waitFailed = media?.failed.has(i) ?? false
        if (!media?.knownRows.has(i) && (kindResolved === 'image' || kindResolved === 'video') && b.type === 'tool_use' && ownState !== 'cancelled' && ownState !== 'error') {
          for (let j = i + 1; j < m.blocks.length; j++) {
            const nb = m.blocks[j]
            if (nb.type !== 'tool_use') continue
            const nn = toolName(nb.name)
            if (nn === 'wait_generation') {
              const wr = resultOf(nb, j)
              waitFailed = !!(wr && stepState(wr) === 'error')
              break
            }
            if (IMAGE_PROCESS_TOOLS.has(nn) || VIDEO_TOOLS.has(nn) || GEN_TOOLS.has(nn)) break
          }
        }
        const genFailed = ownState === 'error' || waitFailed
        const genCancelled = ownState === 'cancelled'
        const errorText = genFailed ? toolErrorLine(result) : ''
        proc.push({
          key: `p${i}`,
          blockIndex: (kindResolved === 'image' || kindResolved === 'video') ? i : undefined,
          kind: kindResolved,
          // #393 nit: a declined / refused paid step never reads as done
          // #421: failed generation reads as failed, not the success/model-name row
          // #420/#421: failed/cancelled tool_use on the rail reads 「工具名 · 失败/Failed」 (incl. canvas tools)
          // #825: failed/cancelled image|video keep the Auto · model label when we have one;
          // only fall back to 「工具名 · 失败」 when there is no model label (legacy / plain tools).
          label: (b.type === 'tool_use' && (genCancelled || genFailed)
            && (kindResolved === 'image' || kindResolved === 'video' || kindResolved === 'tool')
            && !model)
            ? `${toolLabel(b.name)} · ${t(genCancelled ? 'chatMessage.cancelled' : 'chatMessage.failed')}`
            : processLabel(kindResolved, stepLive, {
              fallback: b.type === 'tool_use' && (genCancelled || genFailed)
                ? `${toolLabel(b.name)} · ${t(genCancelled ? 'chatMessage.cancelled' : 'chatMessage.failed')}`
                : (b.type === 'tool_use' ? toolLabel(b.name) : b.label),
              model,
              pages,
            }),
          live: stepLive,
          layout: b.type === 'tool_use' && b.id && !stepLive && toolIdCounts.get(b.id) === 2
            ? completedLayoutStep(b, result, i, layoutOrder)
            : undefined,
          error: genFailed || undefined,
          errorText: errorText || undefined,
          text: b.type === 'thinking' ? b.text : undefined,
          title: modelTitle,
          aspectRatio,
          memoryIds: b.type === 'memory_updated' ? memIdsAll : undefined,
          memoryTexts: b.type === 'memory_updated' ? memTextsAll : undefined,
          favicon: kindResolved === 'search_pages' ? searchFavicon(result) : undefined,
        })
        return
      }
    }
    if (b.type === 'tool_use' && done) {
      flushProc()
      run.push({ use: b, result: resultOf(b, i), i })
      return
    }
    if (b.type !== 'tool_result') {
      // #348: streaming wait / emitting reply → Outputting… on the rail (Brain)
      if (!done && !quiet && proc.length && !proc.some((s) => s.live) && (b.type === 'text' || b.type === 'notice' || b.type === 'task')) {
        proc.push({
          key: `out${i}`,
          kind: 'outputting',
          label: processLabel('outputting', true),
          live: true,
        })
      }
      flushProc()
      flush(b.type === 'notice' && b.level === 'error') // turn ended in error / loop-guard stop: reuse the failed icon
      // #361: content refusal alternatives = plain Markdown <ul> in this text path —
      // NEVER suggestion chips / pill buttons / red toast as the primary refuse UI.
      if (b.type === 'text') items.push(<Markdown key={i} text={b.text ?? ''} />)
      if (b.type === 'tool_use') items.push(<Step key={i} editor={editor} use={b} result={resultOf(b, i)} />)
      if (b.type === 'retry') items.push(<Retry key={i} b={b} live={!done && !m.blocks.slice(i + 1).some((x) => x.type === 'retry')} />)
      if (b.type === 'ask' && !(dockAsks && isDockedQuestion(b))) items.push(renderAsk(b, b.ask_id ?? i))
      if (b.type === 'task') items.push(<Task key={i} editor={editor} b={b} />)
      if (b.type === 'run_stop') {
        // #492: skip reason=done in AssistantBlocks render (reloaded old chats included). latest-card scan unchanged.
        if ((b.stop?.reason ?? '') !== 'done') {
          items.push(<RunStop key={i} b={b} latest={!m.blocks.slice(i + 1).some((x) => x.type === 'run_stop')} />)
        }
      }
      if (b.type === 'notice') items.push(b.action === 'use_official_llm'
        ? <CustomLlmFailNotice key={i} text={b.text} action={b.action} />
        : <div key={i} className="ca-chat__notice" data-level={b.level}>{b.text}</div>)
    }
  })
  // Streaming with process rail but no live row yet → Outputting… wait state
  if (!done && !quiet && proc.length && !proc.some((s) => s.live)) {
    proc.push({
      key: 'out-end',
      kind: 'outputting',
      label: processLabel('outputting', true),
      live: true,
    })
  }
  flushProc()
  flush()
  items.push(preview())
  // #360: under Done summary — thumbs only; NEVER a suggestion chip/pill row on media Done
  if (m.status === 'done' && isMediaDoneMessage(m)) {
    items.push(<DoneFeedback key="feedback" messageId={m.id} />)
  }
  return <>{items.flatMap((item, i) => {
    const steps = rails.get(i)
    if (!steps) return [item]
    const mediaRows = steps.filter((s) => s.blockIndex !== undefined)
    const inline = mediaRows.length > 1
    return [
      <ProcessTimeline key={`pt${steps[0].key}`} editor={editor} steps={steps} preview={inline ? preview : undefined} />,
      // A saved rail with one model keeps the previews at its old position.
      !inline && mediaRows.length ? preview(mediaRows[0].blockIndex) : null,
    ]
  })}</>
}

/** #940: filename already on the block, else the view-URL filename, else image-N. */
function refChipLabel(b: BotBlock, index: number): string {
  const named = (b.name ?? '').trim()
  if (named) return named
  const src = b.url ?? ''
  if (src) {
    const fromView = refFromUrl(src).filename.trim()
    if (fromView) return fromView
    if (!src.startsWith('blob:') && !src.startsWith('data:')) {
      try {
        const last = (src.split('?')[0].split('/').filter(Boolean).pop() ?? '').trim()
        if (last) return decodeURIComponent(last)
      } catch { /* fall through */ }
    }
  }
  return `image-${index + 1}`
}

/** #940: 16×16 thumb from the existing ref URL; on load error show only the filename, no empty box. */
function UserRefChip({ block, index }: { block: BotBlock; index: number }) {
  const [failed, setFailed] = useState(false)
  const label = refChipLabel(block, index)
  const src = (block.url ?? '').trim()
  const showThumb = !!src && !failed
  return (
    <span className="ca-chip ca-chip--ref" data-testid="user-ref-chip" title={label}>
      {showThumb && <img className="ca-chip__thumb" src={src} alt="" width={16} height={16} onError={() => setFailed(true)} />}
      <span className="ca-chip__name">{label}</span>
    </span>
  )
}

export function UserMessage({ editor, m, onBranch }: { editor: Editor; m: BotMessage; onBranch?: () => void }) {
  const text = textOf(m)
  const media = m.blocks.filter((b) => b.type === 'image' || b.type === 'video' || b.type === 'audio')
  const images = media.filter((b) => b.type === 'image')
  const restMedia = media.filter((b) => b.type !== 'image')
  const skills = m.blocks.filter((b) => b.type === 'skill')
  const bubble = skills.length > 0 || images.length > 0
  return (
    <div className="ca-chat__user" data-queued={m.status === 'queued' || undefined}>
      <div className="ca-chat__acts">
        <button type="button" className="ca-history__del" title={t('chatMessage.editAgain')} onClick={() => draftAtom.set(text)}>{Icons.textTool}</button>
        <CopyButton text={text} />
        <button type="button" className="ca-history__del" title={t('chatMessage.setAsScheduledTask')} onClick={() => schedulesOpenAtom.set({ prompt: text })}>{Icons.bell}</button>
        {onBranch && <button type="button" className="ca-history__del" title={t('chatMessage.forkNewChatFromHere')} onClick={onBranch}>{Icons.merge}</button>}
      </div>
      {restMedia.length > 0 && <div className="ca-chat__thumbs">{restMedia.map((b) => <Thumb key={b.url} editor={editor} src={b.url!} />)}</div>}
      {m.blocks.filter((b) => b.type === 'kit').map((b) => <span key={b.name} className="ca-chip"><span className="ca-icon">{Icons.assets}</span>{b.name}</span>)}
      {m.blocks.filter((b) => b.type === 'file').map((b) => <a key={b.url} className="ca-chip" href={b.url} target="_blank" rel="noreferrer"><span className="ca-icon">{Icons.page}</span>{b.name}</a>)}
      {/* #462 skill chip stays; #940 reference chips show a 16px thumb + filename (image-N if unnamed) */}
      {(text || bubble) && (
        <div className={bubble ? `ca-chat__bubble ca-chat__bubble--skill${images.length > 0 ? ' ca-chat__bubble--refs' : ''}` : 'ca-chat__bubble'} data-testid="user-bubble">
          {skills.map((b) => <SkillChip key={b.name} name={b.name ?? ""} testId="user-skill-chip" />)}
          {images.map((b, i) => <UserRefChip key={b.url ?? i} block={b} index={i} />)}
          {bubble ? <span className="ca-chat__text" data-testid="user-bubble-text">{text}</span> : text}
        </div>
      )}
      {m.status === 'queued' && <span className="ca-chat__hint">{t('chatMessage.queuedSendsAfterTheCurrent')}</span>}
    </div>
  )
}
