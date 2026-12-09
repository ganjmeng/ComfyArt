import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
const stub = path.join(here, 'skill_media_1266_store.ts')

export default {
  input: path.join(here, 'skill_media_1266.ts'),
  platform: 'node',
  output: { format: 'esm', file: process.env.OUT, codeSplitting: false },
  onLog(level, log, handler) {
    if (log.code !== 'MODULE_LEVEL_DIRECTIVE') handler(level, log)
  },
  plugins: [{
    name: 'skill-media-test-store',
    resolveId(id, importer) {
      if (importer !== stub && id === './comfy') return stub
      return null
    },
  }],
}
