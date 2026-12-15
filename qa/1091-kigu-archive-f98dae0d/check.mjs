// #1091 / #1393 — run with Node from a review-assets checkout.
// Baseline 31bbc2bb. No provider, browser, private project, or npm packages.
// Historical inputs only. This does not exercise the new skill or score image quality.
// Manual transcription of both referenceFinal and native: 木语工坊 KIGU,
// 翻新前, 翻新后, 效果示意 · 非实拍. The rejected supplier JPEG differs.
import { readFileSync } from 'node:fs'
import { createHash } from 'node:crypto'

const files = {
  "referenceAfter": {
    "path": "911/before-after/lovart/originals/turn2-01-after-state.png",
    "bytes": 4945219,
    "dim": [
      2048,
      2048
    ],
    "sha256": "8fbf521622f6e3fb8aca6bfaf406e5db555d99a87ae2c7583457cfa62a7319b1"
  },
  "referenceBefore": {
    "path": "911/before-after/lovart/originals/turn2-02-before-state.png",
    "bytes": 4482894,
    "dim": [
      2048,
      2048
    ],
    "sha256": "f8041c356a485af578f1a253e2f810fe600e70afb52d6f399c22f91182202dd6"
  },
  "referenceFinal": {
    "path": "911/before-after/lovart/originals/turn2-03-final-16x9.png",
    "bytes": 3765723,
    "dim": [
      2048,
      1152
    ],
    "sha256": "ec670ed6dc482f72858428739212bb28b3d076e129811074ef81d53cb959d796"
  },
  "after": {
    "path": "qa/1092-kigu-after-clean-scene-649c5773/live/supplier-original.jpg",
    "bytes": 747245,
    "dim": [
      2048,
      2048
    ],
    "sha256": "b112ca2bd5587056cf6d1a1552e58f5fee4c3078c2f97a862f3f46ac7b1e9782"
  },
  "before": {
    "path": "qa/1092-kigu-before-mild-wear-7e20216f/live/supplier-original.jpg",
    "bytes": 805221,
    "dim": [
      2048,
      2048
    ],
    "sha256": "d6d95d2f667c8e273212aeb65dbe2cc69a3c7934685a07171d84715b72bf059b"
  },
  "rejected": {
    "path": "qa/1092-kigu-final-live-4fce9242/supplier-original.jpg",
    "bytes": 677485,
    "dim": [
      2560,
      1440
    ],
    "sha256": "574ad2dd2065efb016a79103dfa92109b4fb5e970b3bb2ec06a5d32e48ac238b"
  },
  "native": {
    "path": "qa/1092-kigu-native-final-75f7993d/green/agent-final.png",
    "bytes": 3722406,
    "dim": [
      2048,
      1152
    ],
    "sha256": "81f89df1dd96f2d9ede554974869acef9cf33fee1de122e5c99ba09e9e21df53"
  }
}
const read = path => readFileSync(new URL('../../' + path, import.meta.url))
const json = path => JSON.parse(read(path).toString('utf8'))

for (const {path, bytes, sha256} of Object.values(files)) {
  const data = read(path)
  if (data.length !== bytes || createHash('sha256').update(data).digest('hex') !== sha256)
    throw new Error('Archive mismatch: ' + path)
}

function verify(snapshot, receipt, paid, files) {
  const require = (ok, reason) => { if (!ok) throw new Error(reason) }
  const rows = Object.values(snapshot.document.store)
  const frame = rows.find(s => s.id === receipt.delivery.id)
  require(frame?.type === 'frame' && frame.props.w === 2048 && frame.props.h === 1152, 'frame')
  require(receipt.reopened_png_matches_delivery === true &&
    receipt.delivery.sha256 === files.native.sha256, 'native export')
  require(paid.output_sha256 === files.rejected.sha256 &&
    paid.output_sha256 !== files.native.sha256, 'rejected export')
  require(paid.disclosure_requested === '效果示意 · 非实拍' &&
    paid.disclosure_delivered === '效果示示 · 非实拍', 'supplier typo')
  const layers = rows.filter(s => s.parentId === frame.id)
  const panels = layers.filter(s => s.type === 'image').sort((a,b) => a.x - b.x)
  const texts = layers.filter(s => s.type === 'ca-text')
  require(panels.length === 2 && texts.length === 4, 'layers')
  const sides = ['before','after']
  const labels = ['翻新前','翻新后']
  for (const [i, side] of sides.entries()) {
    require(paid.references.some(ref => ref.role.toLowerCase() === side &&
      ref.sha256 === files[side].sha256), 'paid reference')
    const image = panels[i]
    const source = receipt.sources.find(s => s.sha256 === files[side].sha256)
    require(source && source.asset === image.props.assetId, 'source order')
    require(image.x === 1024*i && image.y === 0 && image.props.w === 1024 &&
      image.props.h === 1152 && image.rotation === 0, 'panel geometry')
    const crop = image.props.crop
    require(crop && ['topLeft','bottomRight'].every(k =>
      ['x','y'].every(axis => crop[k][axis] === panels[0].props.crop[k][axis])) &&
      Math.abs((crop.bottomRight.x - crop.topLeft.x) * 1152 -
        (crop.bottomRight.y - crop.topLeft.y) * 1024) < 1e-6, 'matched crop')
    require(texts.some(s => s.props.text === labels[i] && s.x >= i*1024 &&
      s.x + s.props.w <= (i+1)*1024), 'side labels')
  }
  for (const text of ['木语工坊 KIGU','效果示意 · 非实拍']) {
    require(texts.some(s => s.props.text === text), 'copy')
  }
  return {panels,texts}
}

function regression(snapshot, receipt, paid, files) {
  verify(snapshot, receipt, paid, files)
  const counterexamples = [
    ['source order', ({panels:[a,b]}) => {
      [a.props.assetId,b.props.assetId] = [b.props.assetId,a.props.assetId]
    }],
    ['matched crop', ({panels}) => {
      const crop = panels[1].props.crop
      crop.topLeft.x += .01
      crop.bottomRight.x += .01
    }],
    ['copy', ({texts}) => {
      texts.find(s => s.props.text === '效果示意 · 非实拍').props.text = paid.disclosure_delivered
    }]
  ]
  for (const [reason, change] of counterexamples) {
    const copy = JSON.parse(JSON.stringify(snapshot))
    change(verify(copy, receipt, paid, files))
    try { verify(copy, receipt, paid, files) }
    catch (err) { if (err.message === reason) continue; throw err }
    throw new Error('Accepted counterexample: ' + reason)
  }
  return 'PASS: archived board and three negative controls'
}

console.log(regression(
  json('qa/1092-kigu-native-final-75f7993d/green/project-snapshot.json'),
  json('qa/1092-kigu-native-final-75f7993d/green/evidence.json'),
  json('qa/1092-kigu-final-live-4fce9242/checked-live-receipt.json'),
  files
))
