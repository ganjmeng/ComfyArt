export function atom<T>(_n: string, v: T) { let x = v; return { get: () => x, set: (n: T) => { x = n } } }
export const useValue = (a: { get: () => unknown }) => a.get()
export const getColorValue = () => '#FFFFFF'
export const renderPlaintextFromRichText = () => ''
// The fixture uses plain records. The exporter also checks each revision at download.
export function react(_name: string, run: () => void) { run(); return () => {} }
