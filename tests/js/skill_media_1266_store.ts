import { resolveObjectURL } from 'node:buffer'

globalThis.fetch = async (input, options) => {
  const src = String(input)
  if (!src.startsWith('/api/view?') || options?.cache !== 'no-store' || options.redirect !== 'error') {
    throw new Error('unexpected image request')
  }
  requests.push(src)
  const image = storedImages.get(new URLSearchParams(src.split('?')[1]).get('filename') ?? '')
  return image ? new Response(image) : new Response(null, { status: 404 })
}

export * from '../../src/comfy'

export const skillFiles = new Map<string, string>()
export const storedImages = new Map<string, Blob>()
export const requests: string[] = []
export const textReads: string[] = []
export let onReadImage = () => {}
export const observeRead = (handler: () => void) => { onReadImage = handler }

export const listUserFiles = async (dir: string) => [...skillFiles.keys()]
  .filter((path) => path.startsWith(`${dir}/`)).map((path) => path.slice(dir.length + 1))
export const readUserText = async (path: string) => {
  textReads.push(path)
  return skillFiles.get(path) ?? null
}
export const writeUserText = async (path: string, content: string) => { skillFiles.set(path, content) }
export const deleteUserFile = async (path: string) => { skillFiles.delete(path) }
export const uploadImage = async (blob: Blob, filename: string) => {
  storedImages.set(filename, blob)
  return { filename, type: 'input', subfolder: 'comfyart' }
}
export const mediaMeta = async (src: string) => {
  if (!src.startsWith('blob:')) requests.push(src)
  const filename = new URLSearchParams(src.split('?')[1]).get('filename') ?? ''
  const blob = src.startsWith('blob:') ? resolveObjectURL(src) : storedImages.get(filename)
  if (!blob) throw new Error('missing test image')
  const bytes = new DataView(await blob.arrayBuffer())
  onReadImage()
  return { seconds: 0, w: bytes.getUint32(16), h: bytes.getUint32(20) }
}
