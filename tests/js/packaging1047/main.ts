/** #1047 plaza default path harness: real src/skills.ts after applyRaw748. No network, $0. */
import {
  BUILTIN_SKILLS, PACKAGING_DEFAULT_INPUTS, SKILL_OUTPUT,
  hasSkillDialog, missingInputs, skillDefaults, skillRunParams, withTemplateInputs,
} from '../../../src/skills'

const skill = BUILTIN_SKILLS.find((s) => s.id === 'packaging-design-director')!
const def = { ...skill, inputs: skill.defaultInputs }
const eco = skill.presets?.find((p) => p.id === 'eco')
const templated = withTemplateInputs(skill, 'eco')

console.log(JSON.stringify({
  id: skill.id,
  name: skill.name,
  description: skill.description,
  hasDialog: hasSkillDialog(skill),
  defaultInputKeys: (skill.defaultInputs ?? []).map((f) => ({
    key: f.key, type: f.type, required: !!f.required,
    maxLength: f.maxLength ?? null, maxCount: f.maxCount ?? null,
    zh: f.label.zh, en: f.label.en ?? null,
  })),
  defaultMissingEmpty: missingInputs(def, skillDefaults(def)),
  defaultMissingBriefOnly: missingInputs(def, { ...skillDefaults(def), user_requirement: 'QIMU brief' }),
  defaultRun: skillRunParams(def, { user_requirement: 'QIMU COFFEE 250g stand-up pouch' }, null),
  defaultRunWithImage: skillRunParams(def, {
    user_requirement: 'QIMU COFFEE 250g stand-up pouch',
    user_image: '/view?f=ref.png',
  }, null),
  presetIds: (skill.presets ?? []).map((p) => p.id),
  ecoInputs: (eco?.inputs ?? templated.inputs ?? []).map((f) => ({
    key: f.key, type: f.type, required: !!f.required,
    maxLength: f.maxLength ?? null, maxCount: f.maxCount ?? null,
  })),
  output: SKILL_OUTPUT['packaging-design-director'],
  instructions: skill.instructions,
}))
