import { copyImage } from '../../src/clipboard'

const png = new Blob([Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jTocAAAAASUVORK5CYII=', 'base64')],
  { type: 'image/png' })
const otherImage = new Blob(['fixture image', ' browser decoder stub'], { type: 'image/webp' })
let body = png
let status = 200
let decodes = 0
let writes = 0
let revoked = 0
let decodeFails = false
let encodeFails = false
let denied = false
let copied: Blob | null = null

class ClipboardEntry {
  png: Blob
  constructor(contents: Record<string, Blob>) {
    this.png = contents['image/png']
    if (!(this.png instanceof Blob)) throw new Error('Not a PNG blob')
  }
}

Object.assign(globalThis, {
  fetch: async () => new Response(body, { status }),
  ClipboardItem: ClipboardEntry,
  Image: class {
    naturalWidth = 32
    naturalHeight = 24
    onload?: () => void
    onerror?: () => void
    set src(_url: string) {
      decodes++
      queueMicrotask(() => decodeFails ? this.onerror?.() : this.onload?.())
    }
  },
  document: {
    createElement: () => ({
      getContext: () => ({ drawImage: () => undefined }),
      toBlob: (next: (image: Blob | null) => void) => next(encodeFails ? null : png),
    }),
  },
})
Object.defineProperty(navigator, 'clipboard', { configurable: true, value: {
  write: async ([entry]: ClipboardEntry[]) => {
    if (denied) throw new Error('clipboard denied')
    copied = entry.png
    writes++
  },
} })
const revoke = URL.revokeObjectURL
URL.revokeObjectURL = (url) => { revoked++; revoke(url) }

async function attempt() {
  decodes = writes = revoked = 0
  copied = null
  const timer = Promise.withResolvers<string>()
  const timeout = setTimeout(() => timer.resolve('timeout'), 100)
  const outcome = await Promise.race([
    copyImage('/api/view?filename=fixture').then(() => 'copied', () => 'error'),
    timer.promise,
  ])
  clearTimeout(timeout)
  const output = copied as Blob | null
  const exactPng = output !== null && Buffer.from(await output.arrayBuffer()).equals(Buffer.from(await png.arrayBuffer()))
  return { outcome, decodes, writes, revoked, exactPng }
}

const direct = await attempt()
status = 404
const missing = await attempt()
status = 200
body = otherImage
const converted = await attempt()
decodeFails = true
const unreadable = await attempt()
decodeFails = false
encodeFails = true
const badEncoding = await attempt()
encodeFails = false
denied = true
const deniedClipboard = await attempt()
console.log(JSON.stringify({ direct, missing, converted, unreadable, badEncoding, deniedClipboard }))
