import path from 'node:path'
import { fileURLToPath } from 'node:url'

const here = path.dirname(fileURLToPath(import.meta.url))
export default {
  input: path.join(here, 'reference_clipboard_1196.ts'),
  platform: 'node',
  output: { format: 'esm', file: process.env.OUT },
  plugins: [{ name: 'reference-clipboard-i18n-fixture', resolveId(id, importer) {
    return id === './i18n' && importer?.endsWith('/clipboard.ts') ? '\0clipboard-i18n' : null
  }, load(id) {
    return id === '\0clipboard-i18n' ? 'export const t = (key) => key' : null
  } }],
}
