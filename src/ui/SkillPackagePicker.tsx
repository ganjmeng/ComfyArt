import { t } from '../i18n'
import type { SkillImportChoice } from '../skills'
import { Icons } from './icons'

export function SkillPackagePicker({ choice, onSelect, onBack }: {
  choice: SkillImportChoice
  onSelect: (root: string) => void
  onBack: () => void
}) {
  return (
    <div className="ca-rename__body">
      <div className="ca-skimport__options">
        {choice.roots.map((root, index) => (
          <button key={root} autoFocus={index === 0} type="button" data-testid="skill-package-option" onClick={() => onSelect(root)}>
            <span className="ca-icon">{Icons.skill}</span>
            <span className="ca-skimport__path">
              <bdi>{root.split('/').at(-2) || 'SKILL.md'}</bdi>
              <bdi>{root || './'}</bdi>
            </span>
            <span>{t('memoryDialog.import')}</span>
          </button>
        ))}
      </div>
      <div className="ca-panel__foot"><button type="button" className="ca-panel__secondary" onClick={onBack}>{t('skillsDialog.back')}</button></div>
    </div>
  )
}
