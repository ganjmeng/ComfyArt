// In-memory user files: every write and upload is recorded so tests can prove an import wrote nothing.
export const files: Record<string, string> = {}
export const writes: string[] = []
type WriteHook = (path: string) => void | Promise<void>
let beforeWrite: WriteHook | undefined
let afterWrite: WriteHook | undefined
export function interceptWrites(before?: WriteHook, after?: WriteHook) {
  beforeWrite = before
  afterWrite = after
}
export const listUserFiles = async (dir: string, _deep?: boolean) => Object.keys(files).filter((p) => p.startsWith(dir + '/')).map((p) => p.slice(dir.length + 1))
export const readUserText = async (p: string) => (p in files ? files[p] : null)
export const writeUserText = async (p: string, s: string) => {
  writes.push(p)
  await beforeWrite?.(p)
  files[p] = s
  await afterWrite?.(p)
}
export const deleteUserFile = async (p: string) => { writes.push(`rm:${p}`); delete files[p] }
export const uploadImage = async (_b: unknown, name: string) => { writes.push(`upload:${name}`); return { filename: name, subfolder: '', type: 'input' } }
export const viewUrl = (r: { filename: string }) => `/view?filename=${r.filename}`
export const mediaMeta = async (): Promise<never> => { throw new Error('Unexpected media lookup during import checks') }
