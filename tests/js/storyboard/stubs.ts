// Browser-only pieces stubbed for the #168 storyboard flow (no DOM, no websocket, no network beyond the test server).
export function atom<T>(_n: string, v: T) { let x = v; return { get: () => x, set: (n: T) => { x = n } } }
export const useValue = (a: { get: () => unknown }) => a.get()
let n = 0
export const createShapeId = () => `shape:sb${++n}`
export const isShapeId = (s: string) => s.startsWith('shape:')
export const AssetRecordType = { createId: () => `asset:sb${++n}` }
// ui/Confirm: the cost dialog. Records what the user is asked, then presses OK.
export const asked: { desc: string; title: string }[] = []
export const confirmAtom = {
  get: () => null,
  // #850 (aadbfda2): Confirm OK awaits submit() (the confirmed POST) when present, then run().
  set: (c: { desc: string; title: string; run: () => void; submit?: () => Promise<void>; submissionFailed?: (e: unknown) => void } | null) => {
    if (!c) return
    asked.push({ desc: c.desc, title: c.title })
    void (async () => {
      try {
        if (c.submit) await c.submit()
        c.run()
      } catch (err) {
        c.submissionFailed?.(err)
      }
    })()
  },
}
export const readLocal = () => null
export const onComfyEvent = () => () => {}
export const keySettingsOpenAtom = atom('k', false)
export const keyStatusAtom = atom<{ configured: boolean } | null>('s', null)
// #305 (PR #308): comfy.ts gates submit on keyMissing(status); same logic as src/wavespeedKey.ts (null = unknown, not missing).
export const keyMissing = (s: { configured?: boolean } | null) => !!s && !s.configured
export const outOfCredit = () => false
export const refreshKeyStatus = async () => {}
export const GENERATOR = 'generator'
export const takePendingModel = () => null
export const withModel = () => {}
export const CLIENT_ID = 'timeline-test-client'
