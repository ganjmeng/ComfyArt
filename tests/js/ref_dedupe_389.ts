// #389 behavior harness: pure dedupe helpers (no editor, no network).
import { mergeRefIds, referenceSourceKey, removeRefId } from '../../src/refDedupe'
const r: Record<string, unknown> = {}
r.ac1 = mergeRefIds(['A'], [], ['A'])
r.ac2 = mergeRefIds(['A'], [], ['A'])
r.ac2b = mergeRefIds([], [], ['A', 'A'])
r.ac3 = mergeRefIds(['A', 'B'], [], ['A'])
const rm = removeRefId('A', ['A'], [], ['A'])
r.ac4 = mergeRefIds(['A'], rm.hidden, rm.extra)
r.ac5 = mergeRefIds([], [], ['shape:1', 'shape:2'])

const origin = 'https://studio.example'
const key = (src: string) => referenceSourceKey(src, origin)
const original = '/api/view?filename=portrait+%E5%B1%B1.png&subfolder=&type=input'
const aliases = [
  '/api/view?type=input&filename=portrait%20山.png',
  '/view?type=input&filename=portrait%20%e5%b1%b1.png',
  `${origin}/api/view?subfolder=&type=input&filename=portrait%20山.png`,
]
const separate = [
  original.replace('subfolder=', 'subfolder=other'),
  original.replace('%E5%B1%B1.png', '%E5%B1%B1.jpg'),
  original.replace('type=input', 'type=output'),
  original.replace('&type=input', ''),
  `https://another.example${original}`,
  `//studio.example${original}`,
  `/elsewhere${original}`,
  `${original}#crop`,
  `${original}&preview=webp`,
  `${original}&channel=a`,
  `${original}&type=input`,
  `${original}&extra=value`,
]
const literal = [
  '/api/view?filename=blake3%3A123&type=input',
  '/api/view?filename=portrait.png%20%5Binput%5D&type=output',
  '/api/view?filename=portrait%FF.png&type=input',
  '/api/view?filename=archive%2Fportrait.png&type=input',
  '/api/view?filename=portrait%xx.png&type=input',
]
r.aliases = aliases.map((src) => key(src) === key(original))
r.separate = separate.map((src) => key(src) !== key(original))
r.literal = literal.map((src) => key(src) === src)
console.log(JSON.stringify(r))
