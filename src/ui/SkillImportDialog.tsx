/** Import a Skill folder, ZIP, or standalone SKILL.md. */
import { useState, useRef, type DragEvent } from 'react'

import { t } from '../i18n'
import { importEntries, importSkillFile, SkillImportChoice, SkillImportError, type ImportProgress, type Skill, type SkillEntry } from '../skills'
import { Icons } from './icons'
import { SkillPackagePicker } from './SkillPackagePicker'
import { Modal } from './Modal'

type Entry = { isFile: boolean; isDirectory: boolean; name: string; fullPath: string }
type FileEntry = Entry & { file: (ok: (f: File) => void, err: (e: unknown) => void) => void }
type DirEntry = Entry & { createReader: () => { readEntries: (ok: (list: Entry[]) => void, err: (e: unknown) => void) => void } }

/** Walks a dropped directory (webkitGetAsEntry) into path + file pairs. */
async function walk(entry: Entry, out: SkillEntry[]): Promise<void> {
  if (entry.isFile) {
    const file = await new Promise<File>((ok, err) => (entry as FileEntry).file(ok, err))
    out.push({ path: entry.fullPath.replace(/^\//, ''), file })
    return
  }
  if (!entry.isDirectory) return
  const reader = (entry as DirEntry).createReader()
  for (;;) {
    const batch = await new Promise<Entry[]>((ok, err) => reader.readEntries(ok, err))
    if (!batch.length) break
    for (const child of batch) await walk(child, out)
  }
}

export function SkillImportDialog({ onClose, onImported }: { onClose: () => void; onImported: (skill: Skill, skipped: string[]) => void }) {
  const fileInput = useRef<HTMLInputElement>(null)
  const [choice, setChoice] = useState<SkillImportChoice | null>(null)
  const [over, setOver] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [progress, setProgress] = useState<ImportProgress>({ phase: 'upload', pct: 0 })

  const run = (fn: () => Promise<{ skill: Skill; skipped: string[] }>) => {
    setChoice(null)
    setBusy(true)
    setError('')
    setProgress({ phase: 'upload', pct: 0 })
    void fn()
      .then(({ skill, skipped }) => onImported(skill, skipped))
      .catch((e) => {
        if (e instanceof SkillImportChoice) return setChoice(e)
        setError((e instanceof SkillImportError ? e : new SkillImportError('unreadable')).message)
      })
      .finally(() => setBusy(false))
  }
  const takeFile = (file: File | undefined) => {
    if (!file) return
    run(() => importSkillFile(file, setProgress))
  }
  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    setOver(false)
    if (busy) return
    const entry = Array.from(e.dataTransfer.items ?? []).map((i) => (i as DataTransferItem & { webkitGetAsEntry?: () => Entry | null }).webkitGetAsEntry?.()).find(Boolean)
    if (entry?.isDirectory) {
      run(async () => { setProgress({ phase: 'extract' }); const out: SkillEntry[] = []; await walk(entry, out); return importEntries(out, entry.name, { strict: true }) })
      return
    }
    takeFile(e.dataTransfer.files[0])
  }

  if (choice) return (
    <Modal title={t('skillsImport.choose')} className="ca-rename ca-skimport" onClose={onClose} dialog>
      <SkillPackagePicker choice={choice} onSelect={root => run(() => {
        setProgress({ phase: 'extract' })
        return choice.select(root)
      })} onBack={() => setChoice(null)} />
    </Modal>
  )

  return (
    <Modal title={t('skillsImport.title')} className="ca-rename ca-skimport" onClose={onClose}>
      <div className="ca-rename__body" data-testid="skill-import-dialog">
        <button
          type="button"
          className="ca-skimport__drop"
          data-over={over || undefined}
          data-busy={busy || undefined}
          data-error={error ? true : undefined}
          data-testid="skill-import-drop"
          disabled={busy}
          onClick={() => fileInput.current?.click()}
          onDragEnter={(e) => { e.preventDefault(); setOver(true) }}
          onDragOver={(e) => { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; setOver(true) }}
          onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false) }}
          onDrop={onDrop}
        >
          <span className="ca-skimport__icon ca-icon">{Icons.uploadArrow}</span>
          <span className="ca-skimport__title">{busy ? (progress.phase === 'upload' ? t('skillsImport.uploading', progress.pct) : t('skillsImport.extracting')) : over ? t('skillsImport.release') : t('skillsImport.drop')}</span>
          {error && !over && <span className="ca-skimport__error" role="alert" data-testid="skill-import-error">{error}</span>}
        </button>
        <ul className="ca-skimport__notes" data-testid="skill-import-notes">
          <li>{t('skillsImport.note.formats')}</li>
          <li>{t('skillsImport.note.skillMd')}</li>
        </ul>
        <input ref={fileInput} type="file" accept=".zip,application/zip,.md,text/markdown" hidden data-testid="skill-import-zip-input" onChange={(e) => { takeFile(e.target.files?.[0]); e.target.value = '' }} />
      </div>
    </Modal>
  )
}
