import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chatGenerationOutputs } from '../src/chatGenerationOutputs.ts'

const src = (name) => `/api/view?filename=${name}.png&type=output`
const generation = (index, ids, canOwn = true) => ({
  index, canOwn, result: { text: JSON.stringify(ids ? { ids } : { prompt_id: 'legacy' }) },
})
const wait = (...results) => ({ text: JSON.stringify({ status: 'done', results }) })
const done = (id, ...urls) => ({ id, status: 'done', urls })

test('failed primary has no preview, successful fallback owns its placed output once', () => {
  const output = src('paste')
  const outcomes = chatGenerationOutputs([
    generation(2, ['shape:primary']), generation(9, ['shape:fallback']),
  ], [
    wait({ id: 'shape:primary', status: 'error' }),
    wait(done('shape:fallback', output)),
    wait({ job_id: 'shape:fallback', status: 'done', urls: [output] }),
  ])
  assert.deepEqual([...outcomes.failed], [2])
  assert.deepEqual([...outcomes.previews], [[9, [output]]])
})

test('several placed items stay with their own jobs, including a partial failure and reverse wait order', () => {
  const first = src('first')
  const second = src('second')
  const third = src('third')
  const outcomes = chatGenerationOutputs([
    generation(2, ['shape:one', 'shape:two']), generation(3, ['shape:three']),
  ], [
    wait(done('shape:three', third), { id: 'shape:two', status: 'error' }, done('shape:one', first, second)),
  ])
  assert.deepEqual([...outcomes.failed], [])
  assert.deepEqual([...outcomes.previews], [[3, [third]], [2, [first, second]]])
})

test('older text stays in extraction order beneath a viable row, independently of unrecognized jobs', () => {
  const first = src('first')
  const second = src('second')
  const unknown = src('unknown')
  const { previews } = chatGenerationOutputs([
    generation(1, undefined, false), generation(4, undefined), generation(5, ['shape:current']),
  ], [
    wait(done('shape:old-turn', unknown)),
    { text: `Output: ${first} ${second} ${first}` },
  ])
  assert.deepEqual([...previews], [[undefined, [unknown]], [4, [first, second]]])
})

test('missing or ambiguous holder does not inherit the label of a different generation', () => {
  const output = src('ambiguous')
  const { previews } = chatGenerationOutputs([
    generation(1, ['shape:duplicate']), generation(2, ['shape:duplicate']),
  ], [wait(done('shape:duplicate', output))])
  assert.deepEqual([...previews], [[undefined, [output]]])
  assert.deepEqual([...chatGenerationOutputs([], [{ text: output }]).previews], [[undefined, [output]]])
})
