import { t } from './i18n'

export async function copyText(text: string): Promise<void> {
  if (navigator.clipboard) return navigator.clipboard.writeText(text)
  const area = document.createElement('textarea')
  area.value = text
  area.style.position = 'fixed'
  area.style.opacity = '0'
  document.body.appendChild(area)
  area.select()
  document.execCommand('copy')
  area.remove()
}

const imageCopyFailed = () => new Error(t('referencePanel.copyImageFailed'))

async function imageAsPng(blob: Blob): Promise<Blob> {
  const source = URL.createObjectURL(blob)
  try {
    const image = await new Promise<HTMLImageElement>((resolve, reject) => {
      const img = new Image()
      img.onload = () => resolve(img)
      img.onerror = () => reject(imageCopyFailed())
      img.src = source
    })
    const canvas = document.createElement('canvas')
    canvas.width = image.naturalWidth
    canvas.height = image.naturalHeight
    const context = canvas.getContext('2d')
    if (!context) throw imageCopyFailed()
    context.drawImage(image, 0, 0)
    const png = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
    if (!png) throw imageCopyFailed()
    return png
  } finally {
    URL.revokeObjectURL(source)
  }
}

export async function copyImage(src: string): Promise<void> {
  if (!navigator.clipboard?.write || typeof ClipboardItem === 'undefined') {
    throw new Error(t('referencePanel.copyNeedsSecureContext'))
  }
  const response = await fetch(src)
  if (!response.ok) throw imageCopyFailed()
  const blob = await response.blob()
  const png = blob.type === 'image/png' ? blob : await imageAsPng(blob)
  await navigator.clipboard.write([new ClipboardItem({ 'image/png': png })])
}
