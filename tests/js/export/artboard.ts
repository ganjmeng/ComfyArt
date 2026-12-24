export const artboardStyle = (s: { meta: { style?: { fill: string } } }) => s.meta.style ?? {}
// The non-PPTX tests only export plain frames.
export const exportImage = (editor: { toImage: (ids: unknown, o: unknown) => unknown }, ids: unknown, opts: unknown) => editor.toImage(ids, opts)
