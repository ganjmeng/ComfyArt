// #155: WaveSpeed error kinds -> readable zh/en messages (never the raw WaveSpeed text).
// #721: non-WaveSpeed / unknown raw → wsErr.generic; allowlist passes through.
import { setLang } from './i18n_stub'
import { agentError, agentErrorText, fmtUsd, mapUnknownError, OWN_ERROR_ALLOWLIST, wsBodyError, wsErrorText } from '../../src/wsErrors'
import { t } from './i18n_stub'

const kinds = ['insufficientCredit', 'moderation', 'rateLimit', 'invalidKey', 'network', 'failed', 'localDeliveryUnavailable']
const raw = { error: { message: 'WaveSpeed request failed (500) Internal Error xyz', kind: 'failed' } }
const RAW_MULTILINE = 'KSampler #3: Exception — see console at https://wavespeed.ai/dashboard/history\n  at run (backend.py:12)\nInternal Error xyz'
const ownValidation = [...OWN_ERROR_ALLOWLIST].sort()
const out: Record<string, unknown> = {}
for (const lang of ['zh', 'en'] as const) {
  setLang(lang)
  out[lang] = {
    kinds: Object.fromEntries(kinds.map((k) => [k, wsErrorText(k)])),
    raw: wsBodyError(raw, 'x'),
    untagged: wsBodyError({ error: { message: 'mask file not found' } }, 'x'),
    plain: wsBodyError({ error: 'src must be a /api/view URL' }, 'x'),
    rawString: wsBodyError({ error: RAW_MULTILINE }, 'x'),
    rawMessage: wsBodyError({ error: { message: RAW_MULTILINE } }, 'x'),
    ownValidationString: ownValidation.map((message) => wsBodyError({ error: message }, 'x')),
    ownValidationMessage: ownValidation.map((message) => wsBodyError({ error: { message } }, 'x')),
    ownValidationWithRawSuffix: ownValidation.map((message) => wsBodyError({ error: { message: `${message}\n${RAW_MULTILINE}` } }, 'x')),
    generic: t('wsErr.generic'),
    failed: t('wsErr.failed'),
    unknown: wsErrorText('nope'),
    mapUnknown: mapUnknownError(RAW_MULTILINE),
    mapAllow: mapUnknownError('mask file not found'),
    agent: agentError(wsErrorText('insufficientCredit')!),
    agentThrown: agentErrorText(wsErrorText('insufficientCredit')!),
    timeout: wsErrorText('timeout', 0.32),
    timeoutNoAmount: wsErrorText('timeout'),
    unregisteredModel: wsErrorText('unregisteredModel'),
    ratioRefusal: wsBodyError({error:{kind:'userRatioUnsupported',message:RAW_MULTILINE}}, 'x'),
    ratioCommandRoundTrip: mapUnknownError(agentErrorText(wsErrorText('userRatioUnsupported')!)),
    ratioNotBlanketAllow: mapUnknownError(wsErrorText('userRatioUnsupported')! + RAW_MULTILINE),
    noTaskId: wsErrorText('noTaskId', 0.1),
    tiny: wsErrorText('noOutput', 0.004),
    zero: wsErrorText('timeout', 0),
    zeroNoTaskId: wsErrorText('noTaskId', 0),
    cent: wsErrorText('timeout', 0.01),
    timeoutId: wsErrorText('timeout', 0.32, 'ws-abc123'),
    noOutputId: wsErrorText('noOutput', undefined, 'ws-abc123'),
    noTaskIdWithId: wsErrorText('noTaskId', 0.32, 'ws-abc123'),
    bodyId: wsBodyError({ error: { message: 'x', kind: 'timeout', charged_usd: 0.32, task_id: 'ws-abc123' } }, 'x'),
    timeoutBody: wsBodyError({ error: { message: 'WaveSpeed task timed out, may have been charged about (quoted price) $1.5', kind: 'timeout', charged_usd: 1.5 } }, 'x'),
  }
}
out.fmtUsd = [0.1, 0.14, 1.5, 0.32, 0.004, 0.009, 0, 0.01, 2.005, 12].map(fmtUsd)
out.allowlist = ownValidation
console.log(JSON.stringify(out))
