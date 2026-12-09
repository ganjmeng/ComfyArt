import assert from 'node:assert/strict'
import { renderToStaticMarkup } from 'react-dom/server'
import type { Editor } from 'tldraw'

import { VECTOR, VectorShapeUtil, type VectorShape } from '../../src/shapes/VectorShape'

const util = new VectorShapeUtil({} as Editor)

function render(id: VectorShape['id'], fill: string, props: Partial<VectorShape['props']> = {}) {
  const shape = {
    id,
    type: VECTOR,
    props: {
      ...util.getDefaultProps(),
      w: 636,
      h: 78,
      fillType: 'radial',
      strokeAlign: 'inside',
      stops: [{ offset: 1, color: '#00000000' }, { offset: 0, color: fill }],
      ...props,
    },
  } as VectorShape
  return renderToStaticMarkup(util.component(shape))
}

const first = render('shape:a-b', '#001A4050')
const second = render('shape:ab', '#AF8C7730')
const third = render('shape:a_2d_b', '#0A0A0820')

const definitionIds = (html: string) => [...html.matchAll(/<(?:radialGradient|clipPath) id="([^"]+)"/g)].map((match) => match[1])
const allIds = [first, second, third].flatMap(definitionIds)
assert.equal(allIds.length, 6)
assert.equal(new Set(allIds).size, allIds.length, 'distinct canvas shape IDs must keep distinct SVG definitions')
for (const html of [first, second, third]) {
  for (const id of definitionIds(html)) assert.ok(html.includes(`url(#${id})`))
  assert.match(html, /<radialGradient[^>]*cx="0.5" cy="0.5" r="0.5" gradientUnits="objectBoundingBox"/)
}
assert.ok(first.indexOf('stop-color="#001A4050"') < first.indexOf('stop-color="#00000000"'))
process.stdout.write('Unique gradient and clip-path definitions with reordered stops\n', () => process.exit(0))
