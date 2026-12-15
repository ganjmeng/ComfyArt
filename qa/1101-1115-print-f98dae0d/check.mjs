/*
#1101 / #1115 | Same garment, distinct briefs. Baseline e6c5c8e3cfbcdf9f40d4684ee9d7789c928a0c24.
The two Lovart question cards, submitted state and result screenshot in
911/lovart-ai/studio-model/qa/ were read separately from the ComfyArt cards
and live/evidence.json. Visible submitted text matches across both products.
ComfyArt used scripted planning plus a real provider edit. No proof of
identical internal prompts, autonomous questioning, or new draft quality.

Print-only visual audit. Two independent gpt-6.3-astra readers first saw the
960x970 upload, then the four original PNGs without titles, in reverse orders.
No thumbnail votes. Byte lengths set the order. This is not an overall ranking.
Reader 1: swapRef / swapA / studioRef / studioA; closest D, then B (visible).
Reader 2: studioA / studioRef / swapA / swapRef; closest A, then C (visible).
Both: studioA preserved the thin walking silhouettes, oval and small light mark.
Foreshortening reduced readability. studioRef had heavier figures and altered
rightmost outlines. Both swaps had necklace occlusion. swapA retained the oval
but lost eye contrast. swapRef had a sharper eye, tapering oval and more
figure-like end mark. No clear added pseudo-text. Fine source detail uncertain.

Manual inspection is not encoded as pixel assertions. Keep the existing
Lovart overall aesthetic votes and the side-pose and arm/waist holds.
*/
// review-assets archive regression. Run with node check.mjs. No network or models.
// Only tests recorded evidence. The historical failed terminal is intentional.
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'

const paths = {
  "garment": "911/lovart-ai/studio-model/input/garment-input.png",
  "studioRef": "911/lovart-ai/studio-model/result-original.png",
  "studioA": "qa/1107-studio-default-real-dac5b42e/live/supplier-original.png",
  "swapRef": "911/lovart-ai/clothing-swap/result-original.png",
  "swapA": "qa/1119-clothing-real-ordered-d3400216/supplier-original.png"
}
const read = path => readFileSync(new URL('../../'+path, import.meta.url))
const json = path => JSON.parse(read(path).toString('utf8'))
const hashes = Object.fromEntries(Object.entries(paths).map(([name,path]) =>
  [name, createHash('sha256').update(read(path)).digest('hex')]))

// A/A/A then A is the submitted answer history in #1101, not a default.
// The labels below were transcribed independently from the Lovart result page.
const submitted = [['女模特','皇家蓝高饱和纯色','亚洲人'],['暖米色色纸背景 + 侧身站姿（推荐）']]
function verify({brief, live, swap, message, hashes}) {
  const check = (ok, reason) => { if (!ok) throw Error(reason) }
  check(message.trim() === live.brief && live.brief === brief.brief, 'brief')
  check(hashes.garment === brief.input.sha256 && hashes.garment === live.reference_sha256 &&
    swap.references[1].role === 'garment' && swap.references[1].sha256 === hashes.garment, 'garment')
  check(hashes.studioRef === brief.result.sha256 && hashes.studioRef === live.left_original_sha256 &&
    hashes.studioA === live.raw.sha256 && hashes.swapRef === swap.left.original_sha256 &&
    hashes.swapA === swap.right.sha256, 'result lineage')
  check(live.cards.length === submitted.length, 'turns')
  for (const [t, expected] of submitted.entries()) {
    const card = live.cards[t]
    check(card.status === 202 && card.visible.block_count === expected.length, 'card')
    for (const [q, label] of expected.entries()) {
      const {id, prompt} = brief.questions[t][q]
      check(card.visible.prompts[q] === prompt && card.visible.selected[q] === 0, 'question')
      const choice = card.answer.answers[id].selected
      check(choice.length === 1 && choice[0] === brief.confirmed_options[t][q] &&
        live.model_answer_receipts[t][id].selected.join() === choice[0], 'answer')
      const index = choice[0].charCodeAt(0) - 65
      check(card.visible.labels[q][index] === label && card.selected_labels[q] === label, 'label')
    }
  }
  const quote = live.script.find(s => s.tool === 'quote_plan').arguments.steps[0].arguments
  const edit = live.script.find(s => s.tool === 'generate_image').arguments
  for (const request of [quote, edit]) {
    check(request.refs.length === 1 && request.refs[0] === live.uploaded_garment.id &&
      request.ref_modes[0] === 'content', 'reference')
    check(request.prompt === brief.replay_prompt && request.ratio === '3:4' && request.count === 1, 'prompt')
  }
  const [terminal] = live.terminal
  check(terminal.self_check.placed === 1 && terminal.self_check.self_check === 'pass' &&
    terminal.status === 'error' && terminal.run.status === 'lease_lost', 'archived terminal')
}

function regression(data) {
  verify(data)
  const negatives = [
    ['answer', d => { d.live.cards[1].answer.answers.studio_direction.selected = ['C'] }],
    ['garment', d => { d.swap.references.reverse() }],
    ['prompt', d => { d.live.script.find(x => x.tool === 'generate_image').arguments.prompt += ' extra' }],
    ['archived terminal', d => { d.live.terminal[0].status = 'done' }]
  ]
  for (const [reason, mutate] of negatives) {
    const copy = JSON.parse(JSON.stringify(data))
    mutate(copy)
    try { verify(copy) }
    catch (e) { if (e.message === reason) continue; throw e }
    throw Error('Missed ' + reason)
  }
  return 'Archive OK, 4 mutations rejected. Historical delivery status: lease_lost.'
}

console.log(regression({
  brief: json('qa/1107-studio-default-real-dac5b42e/fixture/frozen-brief.json'),
  live: json('qa/1107-studio-default-real-dac5b42e/live/evidence.json'),
  swap: json('qa/1119-clothing-real-ordered-d3400216/receipt.json'),
  message: read('911/lovart-ai/studio-model/input/msg.txt').toString('utf8'),
  hashes
}))
