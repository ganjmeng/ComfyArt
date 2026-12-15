import { useState } from 'react'
import { createPortal } from 'react-dom'
import { useEditor } from 'tldraw'

import { refFromUrl } from '../comfy'
import { HtmlPackageError, htmlPackage, packageZip } from '../htmlPackage'
import { t } from '../i18n'
import { errorText } from '../jobs'
import { download } from '../psd'
import type { HtmlShape } from '../shapes/EmbedShapes'
import { ConfirmActions } from './ConfirmActions'
import { Icons } from './icons'
import { Modal } from './Modal'

export function HtmlPackageButton({ shape, onError }: { shape: HtmlShape; onError: (message: string) => void }) {
  const editor = useEditor()
  const [plan, setPlan] = useState<ReturnType<typeof htmlPackage>>()
  const [busy, setBusy] = useState(false)
  const { html, name } = shape.props
  if (!html.includes('/api/view?')) return null
  const fail = (e: unknown) => onError(e instanceof HtmlPackageError ? e.message : errorText(e))
  const open = () => {
    try { setPlan(htmlPackage(editor, html)) } catch (e) { fail(e) }
  }
  const close = () => { if (!busy) setPlan(undefined) }
  const save = async () => {
    if (!plan || plan.source !== html || busy) return
    setBusy(true)
    try {
      const blob = await packageZip(editor, plan)
      download(blob, name.replace(/\.html?$/i, '') + '.zip')
    } catch (e) { fail(e) } finally {
      setBusy(false)
      setPlan(undefined)
    }
  }
  return <>
    <button type="button" className="ca-bar__btn ca-bar__btn--icon" aria-label={t('embedToolbar.package')} title={t('embedToolbar.package')} onClick={open}>
      <span className="ca-icon">{Icons.files}</span>
    </button>
    {plan && plan.source === html && createPortal(
      <Modal dialog title={t('embedToolbar.packageTitle')} className="ca-rename ca-confirm" onClose={close} closable={!busy}>
        <div className="ca-rename__body">
          <p className="ca-confirm__desc">{t('embedToolbar.packageNote', plan.files.size)}</p>
          <div className="ca-html-files">
            {[...plan.files.keys()].map(src => <div key={src}>
              <img src={src} alt="" />
              <bdi>{refFromUrl(src).filename}</bdi>
            </div>)}
          </div>
          <p className="ca-confirm__note">{t('embedToolbar.packageTrust')}</p>
          <ConfirmActions cancelLabel={t('common.cancel')} okLabel={t('embedToolbar.packageSave')}
            loading={busy} cancelDisabled={busy} onCancel={close} onOk={() => void save()} />
        </div>
      </Modal>, document.body,
    )}
  </>
}
