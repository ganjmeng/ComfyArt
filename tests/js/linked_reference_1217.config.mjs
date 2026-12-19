import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const unused = (names) => names.map((name) => `export const ${name} = () => undefined`).join('\n')
const stubs = {
  actions: unused(['commentTarget']),
  bot: `
    export const sendMessage = async (input) => globalThis.collectLinkedReferenceSend(input)
    export const settingsAtom = { get: () => ({ 'memory-enabled': false }) }
    export const botEnabledAtom = { get: () => true }
    export const chatIdAtom = { get: () => null }
    export const logDirect = () => undefined
  `,
  generate: unused(['capRefs', 'createGenerator', 'generate', 'genInfoOf', 'nearestRatio']),
  genOptions: 'export const DURATIONS = [], VIDEO_RATIOS = []',
  comfy: unused(['isViewUrl', 'uploadImage', 'viewUrl']),
  notices: unused(['currentProject']),
  jobs: `
    export const mediaAsset = () => null
    export const fileSrc = (editor, shape) => editor.getAsset(shape.props.assetId)?.props.src ?? null
    export const placeMedia = () => undefined
    export const toMedia = () => undefined
  `,
  library: unused(['describeItem', 'itemImages', 'linkedKit']),
  llm: unused(['ask', 'ocrLines', 'parseJson', 'transcribeFile']),
  EmbedShapes: "export const AUDIO = 'audio', AUDIO_SIZE = [0, 0]",
  chatFrame: `
    export const refFrameContents = (editor) => ({ media: editor.linkedReferenceMedia, notes: editor.linkedReferenceNotes })
    export const refFrameOf = (editor) => editor.linkedReferenceFrame
    export const refLinkedOf = () => true
  `,
  memory: unused(['memoryPrompt']),
  memoryStore: `
    export const OWNER_DEFAULT = 'test-owner', WORKSPACE_DEFAULT = 'test-workspace'
    export const MEMORY_POLICY = { image_tokens: 768, input_budget_percent: 70, fallback_context_window: 16384 }
  `,
  models: unused(['directSettings', 'modelOf']),
  CommentShape: "export const COMMENT = 'comment'",
  GeneratorShape: "export const GENERATOR = 'generator'",
  skills: unused(['blockHiddenSkill', 'selectedPresetPrompt']),
  i18n: 'export const t = (key) => key',
}

export default {
  input: path.join(here, 'linked_reference_1217.ts'),
  platform: 'node',
  output: { format: 'esm', dir: process.env.OUT, entryFileNames: 'test.mjs' },
  plugins: [{ name: 'in-memory-reference-transport', resolveId(id, importer) {
    if (!importer || !/(?:agent|layerReference|projectReferences|canvasSnapshot|memoryBudget)\.ts$/.test(importer) ||
        !id.startsWith('.')) return null
    const name = path.basename(id)
    return Object.hasOwn(stubs, name) ? `\0ref1217:${name}` : null
  }, load(id) {
    return id.startsWith('\0ref1217:') ? stubs[id.slice(9)] : null
  } }],
}
