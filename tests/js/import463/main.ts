// #463: real importZip / importEntries against an in-memory store. Prints one JSON report.
import { createHash } from 'node:crypto'
import { zipSync, strToU8 } from 'fflate'
import { files, interceptWrites, writes } from './comfy_stub'
import { setLang } from '../i18n_stub'
import * as S from '../../../src/skills'

const sha = (prefix: string) => Object.fromEntries(Object.entries(files).filter(([k]) => k.startsWith(prefix)).map(([k, v]) => [k, createHash('sha256').update(v).digest('hex')]))
const reset = () => { for (const k of Object.keys(files)) delete files[k]; writes.length = 0 }
const zipFile = (entries: Record<string, string>, name = 'poster.zip') => new File([zipSync(Object.fromEntries(Object.entries(entries).map(([k, v]) => [k, strToU8(v)])))], name, { type: 'application/zip' })
const GOOD = { 'poster/SKILL.md': '---\nname: Poster\n---\nDo posters', 'poster/files/ref.md': 'hi', 'poster/a.png': 'png' }

async function attempt(fn: () => Promise<unknown>) {
  reset()
  try { await fn(); return { ok: true, writes: writes.length } } catch (e) { return { ok: false, message: (e as Error).message, writes: writes.length } }
}

// Per-case guard: an exception in one case (e.g. under a mutation) becomes { error } in that case's JSON field,
// so the pytest side fails on a specific assertion instead of the whole harness crashing.
async function safe<T>(fn: () => Promise<T> | T): Promise<T | { error: string }> {
  try { return await fn() } catch (e) { return { error: String((e as Error)?.message ?? e) } }
}

async function main() {
  const out: Record<string, unknown> = {}
  for (const lang of ['zh', 'en'] as const) {
    setLang(lang)
    const r: Record<string, unknown> = {}
    r.noSkillMd = await attempt(() => S.importZip(zipFile({ 'poster/readme.md': 'x', 'poster/a.png': 'p' })))
    r.corrupt = await attempt(() => S.importZip(new File([strToU8('PK\x03\x04 broken zip bytes')], 'bad.zip', { type: 'application/zip' })))
    r.notes = await attempt(() => S.importSkillFile(new File(['Just notes'], 'notes.md')))
    r.notZip = await attempt(() => S.importZip(new File(['hello'], 'notes.txt', { type: 'text/plain' })))
    r.slipDots = await attempt(() => S.importZip(zipFile({ ...GOOD, '../evil.md': 'x' })))
    r.slipAbs = await attempt(() => S.importZip(zipFile({ ...GOOD, '/etc/evil.md': 'x' })))
    const big = new File([new Uint8Array(20 * 1024 * 1024 + 1)], 'big.zip', { type: 'application/zip' })
    r.tooLarge = await attempt(() => S.importZip(big))
    r.tooLargeUnzipped = await attempt(() => S.importEntries([{ path: 'p/SKILL.md', file: new Blob(['x']) }, { path: 'p/big.md', file: new Blob([new Uint8Array(20 * 1024 * 1024)]) }], '', { strict: true }))
    r.ok = await attempt(() => S.importZip(zipFile(GOOD)))
    r.okFiles = Object.keys(files).sort()
    const oversizedMarkdown = new File([new Uint8Array(S.SKILL_IMPORT_MAX_BYTES + 1)], 'SKILL.md')
    r.oversizeMarkdown = await attempt(() => S.importSkillFile(oversizedMarkdown))
    r.standalone = await safe(async () => {
      reset()
      const id = 'banner-design-director'
      const definition = (instructions: string) => '---\nname: Banner Design Director\n---\n' + instructions
      const phases: string[] = []
      const first = await S.importSkillFile(new File([definition('Plan one premium hero.')], 'SKILL.md'),
        (progress) => phases.push(progress.phase))
      const before = sha('comfyart/skills/' + first.skill.id + '/')
      const second = await S.importSkillFile(new File([definition('Plan the mobile hero.')], 'skill.md'))
      const zipped = await S.importSkillFile(zipFile({
        [id + '/SKILL.md']: definition('Plan a responsive hero.'),
        [id + '/layout.txt']: 'responsive',
      }))
      const read = async (skillId: string) =>
        (await S.skillTool({ action: 'read', id: skillId }) as { instructions: string }).instructions.trim()
      const manifest = await S.skillTool({ action: 'read', id: zipped.skill.id, path: 'layout.txt' }) as { content: string }
      const unnamed = await S.importSkillFile(new File(['Use any valid aspect ratio.'], 'SKILL.md'))
      return {
        unnamed: { id: unnamed.skill.id, name: unnamed.skill.name },
        ids: [first.skill.id, second.skill.id, zipped.skill.id],
        names: [first.skill.name, second.skill.name, zipped.skill.name],
        instructions: [await read(first.skill.id), await read(second.skill.id)],
        zipManifest: manifest.content,
        originalUnchanged: JSON.stringify(before) === JSON.stringify(sha('comfyart/skills/' + first.skill.id + '/')),
        builtinFileExists: !!files['comfyart/skills/' + id + '/SKILL.md'],
        phases,
      }
    })
    // duplicate name: 2nd import -> poster-2, 3rd -> poster-3; same display name; original bytes untouched; no prompt, no error.
    r.dup = await safe(async () => {
      reset(); await S.importZip(zipFile(GOOD))
      const orig = Object.fromEntries(Object.entries(files).filter(([k]) => k.startsWith('comfyart/skills/poster/')))
      const NEW = { ...GOOD, 'poster/SKILL.md': '---\nname: Poster\n---\nNEW' }
      const second = await S.importZip(zipFile(NEW))
      const third = await S.importEntries(Object.entries(NEW).map(([path, v]) => ({ path, file: new Blob([v]) })), 'poster', { strict: true })
      const now = Object.fromEntries(Object.entries(files).filter(([k]) => k.startsWith('comfyart/skills/poster/')))
      return { ids: [second.skill.id, third.skill.id], names: [second.skill.name, third.skill.name], origSame: JSON.stringify(orig) === JSON.stringify(now),
        skillMds: Object.keys(files).filter((k) => k.endsWith('/SKILL.md')).sort(), secondMd: files['comfyart/skills/poster-2/SKILL.md'] ?? null }
    })
    // QA: the same ZIP three times -> poster, poster-2, poster-3, same display name; old files keep their sha256.
    r.same3 = await safe(async () => {
      reset()
      const first = await S.importZip(zipFile(GOOD))
      const before = sha('comfyart/skills/poster/')
      const rest = [await S.importZip(zipFile(GOOD)), await S.importZip(zipFile(GOOD))]
      const ids = [first, ...rest].map((x) => x.skill.id)
      const names = [first, ...rest].map((x) => x.skill.name)
      return { ids, names, shaBefore: before, shaAfter: sha('comfyart/skills/poster/'), dirs: [...new Set(Object.keys(files).map((k) => k.split('/')[2]))].sort() }
    })
    // Agent skill tool: two skills share a name; edit by id touches only that one; ambiguous save by name creates a new one.
    r.tool = await safe(async () => {
      reset()
      await S.importZip(zipFile(GOOD)); await S.importZip(zipFile(GOOD))
      const list = await S.skillTool({ action: 'list' }) as { skills: { id: string; name: string }[] }
      const other = sha('comfyart/skills/poster/')
      const byId = await S.skillTool({ action: 'save', id: 'poster-2', name: 'Poster', instructions: 'EDITED' })
      const otherAfterEdit = sha('comfyart/skills/poster/')
      const edited = await S.skillTool({ action: 'read', id: 'poster-2' }) as { instructions: string }
      const both = { ...sha('comfyart/skills/poster/'), ...sha('comfyart/skills/poster-2/') }
      const byName = await S.skillTool({ action: 'save', name: 'Poster', instructions: 'BY NAME' })
      const bothAfter = { ...sha('comfyart/skills/poster/'), ...sha('comfyart/skills/poster-2/') }
      return { list: list.skills.filter((x) => x.name === 'Poster').map((x) => x.id).sort(), byId, otherSame: JSON.stringify(other) === JSON.stringify(otherAfterEdit), editedInstr: edited.instructions,
        byName, bothSame: JSON.stringify(both) === JSON.stringify(bothAfter) }
    })
    // #463 ruling: after import, land on the NEW skill's detail; duplicates land on -2/-3.
    r.landing = await safe(async () => {
      reset()
      const runs = [await S.importZip(zipFile(GOOD)), await S.importZip(zipFile(GOOD)), await S.importZip(zipFile(GOOD))]
      const before = sha('comfyart/skills/poster/')
      const lands = runs.map((x) => S.importLanding(x.skill, x.skipped))
      const withSkip = await S.importZip(zipFile({ ...GOOD, 'poster/tool.exe': 'bin' }))
      const skipLand = S.importLanding(withSkip.skill, withSkip.skipped)
      return { ids: lands.map((l) => l.id), origSame: JSON.stringify(before) === JSON.stringify(sha('comfyart/skills/poster/')),
        skipId: skipLand.id, skipToast: skipLand.skipped, noSkipToasts: lands.map((l) => l.skipped), skipped: withSkip.skipped }
    })
    // "Import folder" in My Skills keeps main's direct overwrite.
    r.folder = await safe(async () => {
      reset(); await S.importZip(zipFile(GOOD))
      const { skill } = await S.importFolder(Object.entries({ ...GOOD, 'poster/SKILL.md': '---\nname: Poster\n---\nNEW' }).map(([path, v]) => Object.assign(new File([v], path.split('/').pop()!), { webkitRelativePath: path }) as File))
      return { id: skill.id, skillMds: Object.keys(files).filter((k) => k.endsWith('/SKILL.md')).sort() }
    })
    out[lang] = r
  }
  // #463 progress: a large ZIP read in chunks reports 上传中...N% with N non-decreasing to 100, then 解析中...
  out.progress = await safe(async () => {
    reset()
    const pad = new Uint8Array(6 * 1024 * 1024); for (let i = 0; i < pad.length; i++) pad[i] = (i * 2654435761) >>> 24
    const z = zipSync({ 'poster/SKILL.md': strToU8('---\nname: Poster\n---\nDo posters'), 'poster/files/big.bin': [pad, { level: 0 }] })
    const seen: S.ImportProgress[] = []
    const parts: Uint8Array[] = []; for (let o = 0; o < z.length; o += 256 * 1024) parts.push(z.subarray(o, o + 256 * 1024))  // multi-part blob -> streamed in chunks
    await S.importZip(new File(parts, 'big.zip', { type: 'application/zip' }), (p) => seen.push(p))
    const pcts = seen.filter((p) => p.phase === 'upload').map((p) => (p as { pct: number }).pct)
    return { pcts, phases: seen.map((p) => p.phase), size: z.length }
  })
  // #463 (1) Edit in chat by id. The entry text is skillEditToolHint(); PR #484's skillEditTurn must embed it
  // (depends on #484's src/skillEdit.ts). Here the "agent" follows the hint: it pulls the id out of it and saves.
  out.editChat = await safe(async () => {
    reset()
    await S.importZip(zipFile(GOOD)); const dup = await S.importZip(zipFile(GOOD))
    const hint = S.skillEditToolHint(dup.skill)
    const ids = [...hint.matchAll(/id="([^"]+)"/g)].map((m) => m[1])
    const before = sha('comfyart/skills/poster/')
    const read = await S.skillTool({ action: 'read', id: ids[0] }) as { id: string }
    const saved = await S.skillTool({ action: 'save', id: ids[1], name: dup.skill.name, instructions: 'EDITED IN CHAT' })
    const after = sha('comfyart/skills/poster/')
    return { ids, hintHasName: hint.includes('name="'), readId: read.id, saved, xSame: JSON.stringify(before) === JSON.stringify(after) && Object.keys(before).length > 0,
      x2: files['comfyart/skills/poster-2/SKILL.md'], dirs: [...new Set(Object.keys(files).map((k) => k.split('/')[2]))].sort() }
  })
  // #463 (2) description: set, list, change alone, round trip through SKILL.md with colons / quotes / newlines.
  out.desc = await safe(async () => {
    reset()
    const tricky = 'Posters: "bold" titles\nsecond line: \'x\''
    const created = await S.skillTool({ action: 'save', name: 'Desc', instructions: 'Body', description: tricky })
    const md1 = files['comfyart/skills/desc/SKILL.md']
    const list1 = (await S.skillTool({ action: 'list' }) as { skills: { id: string; description: string }[] }).skills.find((x) => x.id === 'desc')
    const changed = await S.skillTool({ action: 'save', id: 'desc', description: 'New: "two"' })
    const read2 = await S.skillTool({ action: 'read', id: 'desc' }) as { description: string; instructions: string }
    const parsed = S.parseMarkdown(files['comfyart/skills/desc/SKILL.md'])
    const kept = await S.skillTool({ action: 'save', id: 'desc', instructions: 'Body 2' })
    const read3 = await S.skillTool({ action: 'read', id: 'desc' }) as { description: string; instructions: string }
    return { created, md1, list1: list1?.description, changed, read2, parsed, kept, read3 }
  })
  // m2 target: two custom skills share a name; save by id (with that shared name) must update exactly that id.
  out.saveByIdShared = await safe(async () => {
    reset()
    await S.importZip(zipFile(GOOD)); await S.importZip(zipFile(GOOD))
    const before = sha('comfyart/skills/poster/')
    const saved = await S.skillTool({ action: 'save', id: 'poster-2', name: 'Poster', instructions: 'BY ID' }) as { id: string }
    return { savedId: saved.id, x2: files['comfyart/skills/poster-2/SKILL.md'] ?? null, x1Same: JSON.stringify(before) === JSON.stringify(sha('comfyart/skills/poster/')),
      dirs: [...new Set(Object.keys(files).map((k) => k.split('/')[2]))].sort() }
  })
  // m7 target: the pure hint text, no store involved.
  out.hint = await safe(() => S.skillEditToolHint({ id: 'poster-2', name: 'Poster' }))
  const builtinId = 'banner-design-director'
  const external = { [`${builtinId}/SKILL.md`]: '---\nname: Portable Typography\n---\nExternal workflow',
    [`${builtinId}/references/type.md`]: 'Keep one type family.' }
  const asFolder = (entries: Record<string, string>) => Object.entries(entries).map(([path, text]) =>
    Object.assign(new File([text], path.split('/').pop()!), { webkitRelativePath: path }) as File)
  out.builtinImports = await safe(async () => {
    reset()
    const original = await S.skillTool({ action: 'read', id: builtinId })
    const first = await S.importZip(zipFile(external))
    const second = await S.importZip(zipFile(external))
    const folder = await S.importFolder(asFolder(external))
    const ids = [first, second, folder].map(({ skill }) => skill.id)
    const builtIn = await S.skillTool({ action: 'read', id: builtinId })
    const imported = await S.skillTool({ action: 'read', id: ids[0] }) as { instructions: string; output?: unknown }
    const guide = await S.skillTool({ action: 'read', id: ids[0], path: 'references/type.md' }) as { content: string }
    return { ids, builtinUnchanged: JSON.stringify(original) === JSON.stringify(builtIn),
      builtInEntries: (await S.loadSkills()).filter((s) => s.id === builtinId).map((s) => !s.custom),
      importedInstructions: imported.instructions, externalHasOutputLock: !!imported.output,
      guide: guide.content, files: Object.keys(files) }
  })
  out.builtinLegacyFolder = await safe(async () => {
    reset()
    const legacyPath = `comfyart/skills/${builtinId}/SKILL.md`
    files[legacyPath] = '---\nname: Legacy Personal Workflow\n---\nOriginal saved content'
    const before = sha(`comfyart/skills/${builtinId}/`)
    const { skill } = await S.importFolder(asFolder(external))
    return { id: skill.id, legacyUnchanged: JSON.stringify(before) === JSON.stringify(sha(`comfyart/skills/${builtinId}/`)) }
  })
  out.builtinAgentCreation = await safe(async () => {
    reset()
    const agent = await S.skillTool({ action: 'save', name: builtinId, instructions: 'Agent created' }) as { id: string }
    return { id: agent.id, builtinFileExists: `comfyart/skills/${builtinId}/SKILL.md` in files }
  })
  out.builtinFormCreation = await safe(async () => {
    reset()
    const draft = { id: builtinId, name: 'Manual form', instructions: 'Created manually', custom: true }
    const form = typeof S.createSkill === 'function' ? await S.createSkill(draft) : (await S.saveSkill(draft), draft)
    const read = await S.skillTool({ action: 'read', id: form.id }) as { instructions: string }
    return { id: form.id, instructions: read.instructions,
      builtinFileExists: `comfyart/skills/${builtinId}/SKILL.md` in files }
  })
  out.publication = await safe(async () => {
    reset()
    const pending = Promise.withResolvers<void>()
    const resume = Promise.withResolvers<void>()
    interceptWrites(async (path) => {
      if (!path.endsWith('/files/files/ref.md')) return
      pending.resolve()
      await resume.promise
    })
    const importing = S.importZip(zipFile(GOOD))
    try {
      await Promise.race([pending.promise, importing])
      const shownWhilePending = (await S.loadSkills()).some((skill) => skill.id === 'poster')
      resume.resolve()
      await importing
      const saved = (await S.loadSkills()).find((skill) => skill.id === 'poster')
      return { shownWhilePending, attachment: saved?.files?.['files/ref.md'], imageCount: Object.keys(saved?.images ?? {}).length }
    } finally {
      resume.resolve()
      interceptWrites()
    }
  })
  out.failedWrite = await safe(async () => {
    reset()
    interceptWrites((path) => {
      if (path.endsWith('/files/files/ref.md')) throw new Error('attachment save failed')
    })
    let rejected = false
    try { await S.importZip(zipFile(GOOD)) } catch { rejected = true } finally { interceptWrites() }
    const visibleAfterFailure = (await S.loadSkills()).some((skill) => skill.id === 'poster')
    const remainingAfterFailure = Object.keys(files)
    const { skill } = await S.importZip(zipFile(GOOD))
    return { rejected, visibleAfterFailure, remainingAfterFailure, retryId: skill.id }
  })
  out.lostAcknowledgment = await safe(async () => {
    reset()
    interceptWrites(undefined, (path) => {
      if (path.endsWith('/SKILL.md')) throw new Error('response lost after publication')
    })
    try {
      const { skill } = await S.importZip(zipFile(GOOD))
      const saved = (await S.loadSkills()).find((row) => row.id === skill.id)
      return { id: skill.id, attachment: saved?.files?.['files/ref.md'] }
    } finally {
      interceptWrites()
    }
  })
  out.concurrentImports = await safe(async () => {
    reset()
    const [first, second] = await Promise.all([
      S.importZip(zipFile(GOOD)),
      S.importZip(zipFile({ ...GOOD, 'poster/files/ref.md': 'Different bytes' })),
    ])
    const reopened = await S.loadSkills()
    return {
      ids: [first.skill.id, second.skill.id],
      contents: [first, second].map(({ skill }) => reopened.find((item) => item.id === skill.id)?.files?.['files/ref.md']),
    }
  })
  out.concurrentMarkdownAndZip = await safe(async () => {
    reset()
    await S.importZip(zipFile(GOOD))
    const original = sha('comfyart/skills/poster/')
    const begun = Promise.withResolvers<void>()
    const publish = Promise.withResolvers<void>()
    let held = false
    interceptWrites(async (path) => {
      if (held || !path.startsWith('comfyart/skills/poster-2/')) return
      held = true
      begun.resolve()
      await publish.promise
    })
    const markdown = S.importSkillFile(new File(['---\nname: Poster\n---\nUse the mobile crop.'], 'SKILL.md'))
    try {
      await Promise.race([begun.promise, markdown])
      const zip = S.importSkillFile(zipFile({
        ...GOOD,
        'poster/SKILL.md': '---\nname: Poster\n---\nUse the editorial crop.',
        'poster/files/ref.md': 'Editorial attachment',
      }))
      await new Promise<void>((resolve) => setImmediate(resolve))
      const visibleWhilePending = (await S.loadSkills()).filter((skill) => skill.custom).map((skill) => skill.id)
      publish.resolve()
      const [plain, bundle] = await Promise.all([markdown, zip])
      const plainRead = await S.skillTool({ action: 'read', id: plain.skill.id }) as { instructions: string; files: string[] }
      const bundleRead = await S.skillTool({ action: 'read', id: bundle.skill.id }) as { instructions: string }
      const attachment = await S.skillTool({
        action: 'read', id: bundle.skill.id, path: 'files/ref.md',
      }) as { content: string }
      return {
        visibleWhilePending,
        ids: [plain.skill.id, bundle.skill.id],
        instructions: [plainRead.instructions.trim(), bundleRead.instructions.trim()],
        plainFiles: plainRead.files,
        zipAttachment: attachment.content,
        originalUnchanged: JSON.stringify(original) === JSON.stringify(sha('comfyart/skills/poster/')),
      }
    } finally {
      publish.resolve()
      interceptWrites()
    }
  })


  const sizeArchive = (expandedBytes: number) => {
    const markdown = strToU8(GOOD['poster/SKILL.md'])
    const first = new Uint8Array(12 * 1024 * 1024)
    const second = new Uint8Array(expandedBytes - first.length - markdown.length)
    const bytes = zipSync({
      'poster/': new Uint8Array(),
      'poster/SKILL.md': markdown,
      'poster/first.bin': first,
      'poster/second.bin': second,
    })
    return new File([bytes], 'poster.zip', { type: 'application/zip' })
  }
  out.zipPreflight = await safe(async () => {
    const zip = sizeArchive(S.SKILL_IMPORT_MAX_BYTES + 1)
    const NativeBlob = globalThis.Blob
    let extractedEntries = 0
    globalThis.Blob = class extends NativeBlob {
      constructor(parts?: BlobPart[], options?: BlobPropertyBag) {
        super(parts, options)
        extractedEntries++
      }
    }
    try {
      const rejected = await attempt(() => S.importZip(zip))
      return { rejected, extractedEntries, compressedBelowCap: zip.size < S.SKILL_IMPORT_MAX_BYTES }
    } finally {
      globalThis.Blob = NativeBlob
    }
  })
  out.zipAtLimit = await safe(async () => {
    reset()
    const { skill, skipped } = await S.importZip(sizeArchive(S.SKILL_IMPORT_MAX_BYTES))
    return { id: skill.id, skipped }
  })
  out.listedResource = await safe(async () => {
    reset()
    const { skill } = await S.importZip(zipFile(GOOD))
    const path = 'files/ref.md'
    const key = `comfyart/skills/${skill.id}/files/${path}`
    const original = files[key]
    const read = () => S.skillTool({ action: 'read', id: skill.id, path })
    writes.length = 0
    // Simulate a 204 after listing. The file is back before the form is submitted.
    Object.defineProperty(files, key, { configurable: true, enumerable: true, get: () => null })
    const blocked = async (fn: () => Promise<unknown>) => fn().then(() => false, () => true)
    const readBlocked = await blocked(read)
    const stale = (await S.loadSkills()).find(item => item.id === skill.id)!
    const snapshotBlocked = await blocked(() => S.saveSkill(skill))
    Object.defineProperty(files, key, { configurable: true, enumerable: true, writable: true, value: original })
    const staleBlocked = await blocked(() => S.saveSkill({ ...stale, name: 'Updated' }))
    const intact = original === 'hi' && files[key] === original
    files[key] = ''
    return { readBlocked, snapshotBlocked, staleBlocked, intact, writes: writes.length,
      empty: (await read() as { content: string }).content }
  })
  out.concurrent = await safe(async () => {
    reset()
    const { skill } = await S.importZip(zipFile(GOOD))
    const read = async () => (await S.loadSkills()).find(s => s.id === skill.id)!
    const base = await read()
    const path = 'files/ref.md'
    await S.skillTool({ action: 'save', id: skill.id, instructions: 'New guide' })
    await Promise.all([
      S.saveSkill({ ...base, name: 'Cover', images: {} }, base),
      S.saveSkill({ ...base, files: { [path]: '', 'more.md': 'extra' } }, base),
    ])
    const merged = await read()
    const history = await S.listVersions(skill.id)
    const rejected = (fn: Promise<unknown>) => fn.then(() => false, () => true)
    writes.length = 0
    const conflict = await rejected(S.saveSkill({ ...base, files: {} }, base))
    const overlap = await rejected(S.saveSkill({ ...base, instructions: 'Third' }, base))
    const noWrites = !writes.length
    await S.deleteSkill(skill.id)
    writes.length = 0
    const deleted = await rejected(S.saveSkill({ ...merged, name: 'New' }, merged))
    return { name: merged.name, instructions: merged.instructions, files: merged.files, images: merged.images,
      versions: history.length, conflict, overlap, noWrites, deleted, resurrected: !!writes.length }
  })
  out.skillSource = await safe(async () => {
    reset()
    const id = 'learned-sheet'
    const current = async () => (await S.loadSkills()).find(s => s.id === id)!
    const restore = async (name: string) => {
      const version = (await S.listVersions(id)).find(v => v.skill.name === name)!
      await S.saveSkill(version.skill)
      return (await current()).learned ?? null
    }
    await S.saveSkill({ id, name: 'A', instructions: 'Old', learned: ['Sample'], custom: true })
    await S.skillTool({ action: 'save', id, instructions: 'Edited' })
    const edited = (await current()).learned
    const folder = [new File(['---\nname: B\n---\nNew'], 'SKILL.md'), new File(['Guide'], 'DESIGN.md')]
    for (const file of folder) Object.defineProperty(file, 'webkitRelativePath', { value: id + '/' + file.name })
    await S.importFolder(folder)
    const imported = await current()
    return { edited, imported: imported.learned ?? null, guide: imported.files?.['DESIGN.md'],
      back: await restore('A'), forward: await restore('B') }
  })
  out.failedUpdate = await safe(async () => {
    reset()
    const { skill } = await S.importZip(zipFile(GOOD))
    const current = async () => (await S.loadSkills()).find(s => s.id === skill.id)!
    const next = { ...skill, instructions: 'New brief', files: { 'DESIGN.md': 'White', 'files/ref.md': 'Changed' } }
    const before = await current()
    let failed = false
    interceptWrites(undefined, path => {
      if (path.endsWith('/files/ref.md') && !failed) {
        failed = true
        throw new Error('Interrupted write')
      }
    })
    try { await S.saveSkill(next) } catch (e) {
      if ((e as Error).message !== 'Interrupted write') throw e
    } finally { interceptWrites() }
    return { failed, unchanged: JSON.stringify(await current()) === JSON.stringify(before) }
  })
  out.collection = await safe(async () => {
    reset()
    const pack = zipFile({
      'kit/SKILL.md': 'Root direction',
      'kit/references/SKILL.md': 'Example document',
      'kit/references/guide.md': 'Root guide',
      'kit/design-templates/print/SKILL.md': 'Print direction',
      'kit/design-templates/print/references/guide.md': 'Print guide',
      'kit/design-templates/print/a/proof.png': 'A',
      'kit/design-templates/print/b/proof.png': 'B',
    })
    try { await S.importSkillFile(pack) } catch (e) {
      if (!(e instanceof S.SkillImportChoice)) throw e
      const pending = writes.length
      const root = await e.select('kit/')
      const isolated = !writes.some(p => p.startsWith('upload:'))
      const { skill } = await e.select('kit/design-templates/print/')
      const guide = await S.skillTool({ action: 'read', id: skill.id, path: 'references/guide.md' }) as { content: string }
      return { pending, roots: e.roots, isolated, files: root.skill.files, guide: guide.content,
        uploads: writes.filter(p => p.startsWith('upload:')) }
    }
    throw new Error('Collection imported silently')
  })
  const member = (id: string, tokens = 'tokens.css') => {
    const path = 'design-systems/' + id + '/'
    return {
      [path + 'manifest.json']: JSON.stringify({
        schemaVersion: 'od-design-system-project/v1', id, files: { design: 'DESIGN.md', tokens }, usage: 'USAGE.md',
      }),
      [path + 'DESIGN.md']: 'Spacing: ' + id,
      [path + 'tokens.css']: ':root { --gap: 9px; }',
      [path + 'USAGE.md']: 'Leave room for the title',
      [path + 'extra.png']: 'ignored',
    }
  }
  out.wrappedDesign = await safe(async () => {
    const wrap = (id: string, folder = 'kit') => Object.fromEntries(
      Object.entries(member(id)).map(([key, value]) => [folder + '/' + key, value]))
    reset()
    const sameName = await S.importZip(zipFile(member('design-systems')))
    const paper = wrap('paper')
    const mixed = await attempt(() => S.importZip(zipFile({ ...paper, ...wrap('ink', 'other') })))
    const nested = await attempt(() => S.importZip(zipFile(wrap('ink', 'kit/deeper'))))
    const invalid = await attempt(() => S.importZip(zipFile({
      ...paper, 'kit/design-systems/paper/manifest.json': member('ink')['design-systems/ink/manifest.json'],
    })))
    reset()
    const native = await S.importZip(zipFile({ ...paper, 'kit/skill.md': GOOD['poster/SKILL.md'] }))
    reset()
    const single = await S.importZip(zipFile(paper))
    reset()
    try { await S.importZip(zipFile({ ...paper, ...wrap('ink') })) } catch (e) {
      if (!(e instanceof S.SkillImportChoice)) throw e
      const pending = writes.length
      let rejected = false
      try { await e.select('kit/design-systems/ink/../paper/') } catch { rejected = true }
      const before = writes.length
      const { skill } = await e.select('kit/design-systems/ink/')
      return { blocked: [mixed, nested, invalid].every(r => !r.ok && !r.writes), native: native.skill.id,
        sameName: sameName.skill.id, single: single.skill.id, roots: e.roots, pending, rejected, before, chosen: skill.id,
        files: Object.keys(skill.files ?? {}).sort(), text: skill.files?.['DESIGN.md'] }
    }
    throw new Error('Wrapped catalog imported silently')
  })
  out.openDesign = await safe(async () => {
    reset()
    const standalone = await S.importSkillFile(new File(['Reference only'], 'DESIGN.md'))
    const bad = await attempt(() => S.importZip(zipFile(member('bad', '../tokens.css'))))
    reset()
    try { await S.importZip(zipFile({ ...member('chalk'), ...member('indigo') })) } catch (e) {
      if (!(e instanceof S.SkillImportChoice)) throw e
      const pending = writes.length
      const { skill } = await e.select('design-systems/indigo/')
      const read = (path?: string) => S.skillTool({ action: 'read', id: skill.id, path }) as Promise<{
        content: string; text_revision: string; design_review: { path: string; tokens: string; usage: string }
      }>
      const { design_review: review } = await read()
      const design = await read(review.path)
      return { standalone: standalone.skill.files, bad: [bad.ok, bad.writes], pending, roots: e.roots, id: skill.id,
        isolated: writes.every(p => p.startsWith('comfyart/skills/' + skill.id + '/')),
        files: Object.keys(skill.files ?? {}).sort(), design: design.content, revision: !!design.text_revision,
        tokens: (await read(review.tokens)).content, usage: (await read(review.usage)).content }
    }
    throw new Error('Catalog imported silently')
  })
  out.maxBytes = S.SKILL_IMPORT_MAX_BYTES
  console.log(JSON.stringify(out))
}
main().catch((e) => { console.log(JSON.stringify({ fatal: String(e) })) })
