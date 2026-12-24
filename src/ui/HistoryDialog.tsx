import { useEffect, useRef, useState } from 'react'
import { atom, useValue, type Editor } from 'tldraw'

import { listVersions, restoreVersion, type Version } from '../history'
import { errorText } from '../jobs'
import { confirmAtom } from './Confirm'
import { Modal } from './Modal'
import { t, timeAgo } from '../i18n'

export const historyAtom = atom('canvas history', false)

export function HistoryDialog({ editor, projectId, onError }: { editor: Editor; projectId: string; onError: (msg: string) => void }) {
  const open = useValue(historyAtom)
  const [versions, setVersions] = useState<Version[] | null>(null)

  const session = useRef(0)
  useEffect(() => {
    if (!open) return
    const token = ++session.current
    setVersions(null)
    void listVersions(projectId).then(
      rows => { if (session.current === token) setVersions(rows) },
      e => { if (session.current === token) onError(errorText(e)) },
    )
    return () => { session.current++ }
  }, [open, projectId, editor, onError])

  if (!open) return null
  const close = () => historyAtom.set(false)
  const restore = (v: Version) => {
    const token = session.current
    const epoch = historyAtom.lastChangedEpoch
    const active = () => session.current === token && historyAtom.get() &&
      historyAtom.lastChangedEpoch === epoch && !editor.isDisposed
    confirmAtom.set({
      title: t('historyDialog.restoreThisVersion'),
      desc: t('historyDialog.theCurrentCanvasWillBe'),
      ok: t('historyDialog.restore'),
      run: async () => {
        try {
          if (await restoreVersion(editor, projectId, v.time, active) && active()) close()
        } catch (e) {
          if (active()) onError(errorText(e))
        }
      },
    })
  }

  return (
    <Modal title={t('historyDialog.canvasHistory')} onClose={close}>
      <div className="ca-history__list">
        {versions?.length === 0 && <div className="ca-side__empty">{t('historyDialog.noCanvasHistoryYet')}</div>}
        {versions?.map((v) => (
          <div key={v.time} className="ca-history__row">
            <span className="ca-menu__grow">{timeAgo(v.time)}</span>
            <span className="ca-menu__key">{t('historyDialog.elements', v.count)}</span>
            <button type="button" className="ca-panel__secondary" onClick={() => restore(v)}>{t('historyDialog.restore')}</button>
          </div>
        ))}
      </div>
    </Modal>
  )
}
