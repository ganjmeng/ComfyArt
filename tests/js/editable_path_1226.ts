import assert from 'node:assert/strict'

import { segmentsToPath } from '../../src/vectorPath'

const line = [{ op: 'M', coords: [10, 20] }, { op: 'L', coords: [30, 20] }]
assert.deepEqual(segmentsToPath(line), { x: 10, y: 20, w: 20, h: 1, d: 'M 0 0 L 1 0' })

const curves = [
  { op: 'M', coords: [10, 20] },
  { op: 'C', coords: [20, 40, 30, 40, 40, 20] },
  { op: 'M', coords: [50, 20] },
  { op: 'Q', coords: [55, 35, 60, 20] },
]
assert.deepEqual(segmentsToPath(curves), {
  x: 10, y: 20, w: 50, h: 20, d: 'M 0 0 C 0.2 1 0.4 1 0.6 0 M 0.8 0 Q 0.9 0.75 1 0',
})

assert.throws(() => segmentsToPath([line[1], line[0]]), /beginning with M/)
assert.throws(() => segmentsToPath([line[0], { op: 'Z', coords: [] }]), /line or curve/)
assert.throws(() => segmentsToPath([line[0], { op: 'L', coords: Array(2) }]), /finite coordinates/)
assert.throws(() => segmentsToPath([line[0], { op: 'L', coords: [50, Infinity] }]), /finite coordinates/)
