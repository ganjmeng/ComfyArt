import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'

const repo = process.argv[2]
const dir = new URL('.', import.meta.url).pathname
const harness = join(repo, 'tests/js/import463')
const existing = (await import(pathToFileURL(join(harness, 'rolldown.config.mjs')))).default
const { rolldown } = await import(pathToFileURL(join(repo, 'node_modules/rolldown/dist/index.mjs')))
const entry = join(dir, 'import-entry.mjs')
writeFileSync(entry, `
import { readFileSync } from 'node:fs'
import { importSkillFile, skillTool } from ${JSON.stringify(join(repo, 'src/skills.ts'))}
const file = new File([readFileSync(process.argv[2])], 'external.zip', {type: 'application/zip'})
const {skill} = await importSkillFile(file)
const read = []
let offset
do {
  const page = await skillTool({action:'read', id:skill.id, offset})
  read.push(page.instructions ?? page.content)
  offset = page.has_more ? page.next_offset : undefined
} while (offset !== undefined)
if (skill.id !== 'external') throw Error(skill.id)
process.stdout.write(read.join(''))
`)
const { output, ...config } = existing
const storage = join(dir, 'storage.mjs')
writeFileSync(storage, `export * from ${JSON.stringify(join(harness, 'comfy_stub.ts'))}; export const mediaMeta = async () => { throw Error('unexpected media lookup') };`)
const bundle = await rolldown({...config, input: entry, plugins: [{name: 'storage', resolveId(id) { if (id === './comfy') return storage }}, ...config.plugins]})
await bundle.write({...output, file: join(dir, 'import-bundle.mjs')})
