import { g } from './comfy_stub'
import { layout, sample, type Edit, type Transition } from '../../src/videoEdit'
import { timelineGraph } from '../../src/videoRender'

g.location = { origin: 'http://127.0.0.1:8188' }

const clips: Edit['clips'] = [
  { src: '/view?filename=a.mp4&type=input', start: 0, end: 2, speed: 1, volume: 1 },
  { src: '/view?filename=b.mp4&type=input', start: 1, end: 2, speed: 2, volume: 1 },
  { src: '/view?filename=c.mp4&type=input', start: 0, end: 2, speed: 1, volume: 1 },
]
const fade: Transition = { type: 'fade', duration: 0.5 }
const dip: Transition = { type: 'white', duration: 0.4 }
const cut: Transition = { type: 'none', duration: 0.5 }

async function observe(transitions: Transition[]) {
  const edit: Edit = { clips, transitions, subtitles: [], music: null }
  const original = JSON.stringify(edit)
  const position = layout(edit)
  const { graph, result } = await timelineGraph(edit, 640, 360)
  const timeline = JSON.parse(String(graph[result].inputs.timeline))
  const frames = Array.from({ length: Math.ceil(position.total * timeline.fps) }, (_, i) => sample(edit, i / timeline.fps))
  return { position, timeline, frames, unchanged: JSON.stringify(edit) === original }
}

console.log(JSON.stringify({
  twoFades: await observe([fade, fade]),
  dipAndFade: await observe([dip, fade]),
  oneFade: await observe([cut, { type: 'fade', duration: 0.25 }]),
}))
