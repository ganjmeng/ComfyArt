/** #1047 plaza default path harness: real src/skills.ts after applyRaw748. No network, $0. */
import {
  BUILTIN_SKILLS, SKILL_OUTPUT, agentVisibleSkillOutput,
  hasSkillDialog, skillRunParams, withTemplateInputs,
} from '../../../src/skills'

const skill = BUILTIN_SKILLS.find((s) => s.id === 'packaging-design-director')!
const brand = BUILTIN_SKILLS.find((s) => s.id === 'brand-identity-director')!
const eco = skill.presets?.find((p) => p.id === 'eco')
const templated = withTemplateInputs(skill, 'eco')

console.log(JSON.stringify({
  id: skill.id,
  name: skill.name,
  description: skill.description,
  plazaComposerDefault: skill.plazaComposerDefault === true,
  hasDialogNoPreset: hasSkillDialog(skill),
  hasDialogNull: hasSkillDialog(skill, null),
  hasDialogEmpty: hasSkillDialog(skill, ''),
  hasDialogEco: hasSkillDialog(skill, 'eco'),
  brandHasDialogNoPreset: hasSkillDialog(brand),
  brandHasDialogGeometric: hasSkillDialog(brand, 'geometric'),
  defaultInputs: skill.defaultInputs ?? null,
  presetIds: (skill.presets ?? []).map((p) => p.id),
  ecoInputs: (eco?.inputs ?? templated.inputs ?? []).map((f) => ({
    key: f.key, type: f.type, required: !!f.required,
    maxLength: f.maxLength ?? null, maxCount: f.maxCount ?? null,
  })),
  ecoRun: skillRunParams(templated, { product_info: 'QIMU 250g pouch' }, 'eco'),
  output: SKILL_OUTPUT['packaging-design-director'],
  readNoPreset: agentVisibleSkillOutput(SKILL_OUTPUT['packaging-design-director'], ''),
  readNullPreset: agentVisibleSkillOutput(SKILL_OUTPUT['packaging-design-director'], null),
  readEco: agentVisibleSkillOutput(SKILL_OUTPUT['packaging-design-director'], 'eco'),
  readBrandNoPreset: agentVisibleSkillOutput(SKILL_OUTPUT['brand-identity-director'], ''),
  instructions: skill.instructions,
}))
