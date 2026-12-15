/*
#1102 / #1390. Run node measure.mjs in a review-assets checkout with the
three original PNGs and archived receipts. No model calls or image writes.
Order: Lovart, first ComfyArt, revised ComfyArt, proposed integer window.
The last window is only a pixel analysis, not the historical 7373b916
resampled derivative and not an export. White-space proxies measure neither
identity nor aesthetic quality. Do not use this case as a runtime preset.
*/
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'
import {inflateSync} from 'node:zlib'

const pins = [
  {
    "path": "911/lovart-ai/ai-model/result-original.png",
    "bytes": 3220156,
    "dim": [
      1536,
      2048
    ],
    "sha256": "6b44aa215eb37f3bb6639f6ba2657723f74e278f73e707c69b370fab1c033836"
  },
  {
    "path": "qa/1104-ai-model-live-b1b0037/live/supplier-original.png",
    "bytes": 3707333,
    "dim": [
      1664,
      2224
    ],
    "sha256": "5ae43a7fb98a556c58f16fe2fa420f5cb30146888ab9d3c1fa4932a49e2bdce4"
  },
  {
    "path": "qa/1104-ai-model-copy-space-4f0f78d2/live/supplier-original.png",
    "bytes": 2345342,
    "dim": [
      1664,
      2224
    ],
    "sha256": "d44523ce1b30f37d8d524dd8e4fb5cc4125ded79b67e65a2aa4c5e75f6c5dc77"
  }
]
const read = path => readFileSync(new URL('../../'+path, import.meta.url))
const json = path => JSON.parse(read(path).toString('utf8'))

function decode(file, inflate) {
  const view = new DataView(file.buffer, file.byteOffset, file.length)
  const width = view.getUint32(16), height = view.getUint32(20)
  if (view.getUint32(0) !== 0x89504e47 || file[24] !== 8 || file[25] !== 2 || file[28])
    throw Error('Expected non-interlaced 8-bit RGB PNG')
  let n = 0
  const packed = new Uint8Array(file.length)
  for (let i = 8; i < file.length;) {
    const length = view.getUint32(i)
    if (view.getUint32(i + 4) === 0x49444154) {
      packed.set(file.subarray(i + 8, i + 8 + length), n)
      n += length
    }
    i += length + 12
  }
  const stride = width * 3
  const size = (stride + 1) * height
  const scan = inflate(packed.subarray(0, n), size)
  if (scan.length !== size) throw Error('Invalid scan length')
  const rgb = new Uint8Array(stride * height)
  let src = 0, dst = 0
  for (let y = 0; y < height; y++) {
    const filter = scan[src++]
    if (filter > 4) throw Error('Invalid PNG filter')
    for (let x = 0; x < stride; x++) {
      const a = x >= 3 ? rgb[dst - 3] : 0
      const b = y ? rgb[dst - stride] : 0
      const c = y && x >= 3 ? rgb[dst - stride - 3] : 0
      const pa = Math.abs(b - c), pb = Math.abs(a - c), pc = Math.abs(a + b - 2*c)
      const paeth = pa <= pb && pa <= pc ? a : pb <= pc ? b : c
      rgb[dst++] = scan[src++] + [0, a, b, (a + b) >> 1, paeth][filter]
    }
  }
  return {width, height, rgb}
}

// Coordinates are in original pixels, with the right and bottom edges excluded.
// These cutoffs describe this white-background case only, not a delivery gate.
function measure({width, height, rgb}, box = [0,0,width,height]) {
  const [x0,y0,w,h] = box
  if (x0 < 0 || y0 < 0 || w <= 0 || h <= 0 || x0+w > width || y0+h > height)
    throw Error('Invalid crop')
  const out = {}
  for (const level of [235,245,250]) {
    let top = h, right = w, upperRight = w, count = 0, first = h
    for (let y = 0; y < h; y++) {
      let hits = 0
      for (let x = 0; x < w; x++) {
        const i = ((y+y0)*width + x+x0)*3
        if (Math.min(rgb[i], rgb[i+1], rgb[i+2]) >= level) continue
        hits++
        first = Math.min(first, y)
        right = Math.min(right, w-1-x)
        if (y < h*0.75) upperRight = Math.min(upperRight, w-1-x)
      }
      if (hits > w*0.01 && top === h) top = y
      count += hits
    }
    const pct = value => +(value*100).toFixed(2)
    out[level] = {hitPixels:count, firstPx:first, topPx:top, rightPx:right, upperRightPx:upperRight,
      topPct:pct(top/h), rightPct:pct(right/w), upperRightPct:pct(upperRight/w),
      nonWhitePct:pct(count/(w*h)), topAt320:Math.round(top*320/w),
      upperRightAt320:Math.floor(upperRight*320/w)}
  }
  return {box, out}
}

function checkReceipt(brief, live, pins) {
  if (brief.brief !== live.brief || live.source_ref_count !== 0 ||
      live.supplier_original.sha256 !== pins[2].sha256 || brief.lovart.result.sha256 !== pins[0].sha256)
    throw Error('Different case or output')
  for (const [i, question] of brief.questions.entries()) {
    const selected = live.answer.answers[question.id].selected
    if (selected.length !== 1 || question.options[selected[0].charCodeAt(0)-65] !== brief.lovart.chosen[i])
      throw Error('Different selected direction')
  }
  const [finish] = live.terminal
  if (finish.status !== 'done' || finish.self_check.placed !== 1 || live.supplier_submits !== 1)
    throw Error('Incomplete delivery')
  if (live.output_pixel_match !== false || live.downloaded_pixels.join() !== pins[2].dim.join())
    throw Error('Check physical dimensions separately from ratio')
}

function checkGeometry(report) {
  const [reference, first, revised, crop] = report
  for (const t of [235,245,250]) {
    const [r,a,b,c] = report.map(x => x.out[t])
    if (b.hitPixels !== c.hitPixels || c.firstPx < 1 || c.rightPx < 1)
      throw Error('Crop intersects non-white content')
    if (!(a.upperRightPct < r.upperRightPct && b.upperRightPct > r.upperRightPct &&
          c.upperRightPct >= r.upperRightPct && c.topPct < b.topPct))
      throw Error('Unexpected clear-space ordering')
  }
  if (reference.out[245].topPct !== 26.76 || revised.out[245].topPct !== 48.97)
    throw Error('Historical measurement mismatch')
  if (crop.box[2]*4 !== crop.box[3]*3 || crop.box[0] !== 0 ||
      crop.box[1]+crop.box[3] !== revised.box[3]) throw Error('Crop geometry')
  return report
}

function controls(brief, live, pins, report) {
  checkReceipt(brief, live, pins)
  checkGeometry(report)
  const reject = (test, expected) => {
    try { test() }
    catch (e) { if (e.message === expected) return; throw e }
    throw Error('Missed negative control: ' + expected)
  }
  const altered = JSON.parse(JSON.stringify(live))
  altered.answer.answers.background.selected = ['B']
  reject(() => checkReceipt(brief, altered, pins), 'Different selected direction')
  reject(() => checkReceipt(brief, {...live, output_pixel_match:true}, pins),
    'Check physical dimensions separately from ratio')
  const clipped = JSON.parse(JSON.stringify(report))
  clipped[3].out[245].hitPixels--
  reject(() => checkGeometry(clipped), 'Crop intersects non-white content')
}

const report = []
for (const pin of pins) {
  const bytes = read(pin.path)
  if (bytes.length !== pin.bytes || createHash('sha256').update(bytes).digest('hex') !== pin.sha256)
    throw Error('Original mismatch: '+pin.path)
  const pic = decode(bytes, data => inflateSync(data))
  if (pic.width !== pin.dim[0] || pic.height !== pin.dim[1]) throw Error('Unexpected dimensions')
  report.push(measure(pic))
  if (pin === pins[2]) report.push(measure(pic, [0,784,1080,1440]))
}
controls(json('qa/1104-ai-model-copy-space-4f0f78d2/fixture/frozen-brief.json'),
  json('qa/1104-ai-model-copy-space-4f0f78d2/live/evidence.json'), pins, report)
console.log(JSON.stringify(report,null,2))
