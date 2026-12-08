({ sourceIds, crop, copy }) => {
  const editor = window.__caEditor
  const sources = sourceIds.map((id) => editor.getShape(id))
  if (sources.some((shape) => shape?.type !== 'image' || !shape.props.assetId)) {
    throw new Error('Both existing image shapes must retain an asset')
  }
  const page = editor.getCurrentPageId()
  const bounds = sources.map((shape) => editor.getShapePageBounds(shape.id))
  const num = { w: 2048, h: 1152 }
  const half = num.w / 2
  const board = {
    id: 'shape:proof-comparison-board', type: 'frame', parentId: page,
    x: Math.ceil(Math.max(...bounds.map((box) => box.maxX))) + 120,
    y: Math.floor(Math.min(...bounds.map((box) => box.minY))),
    props: { ...num, name: '木语工坊 KIGU · 静态对照' },
  }
  const rect = (key, x, y, w, h, fill, radius = 0, opacity = 1) => ({
    id: 'shape:proof-' + key, type: 'ca-shape', parentId: board.id, x, y, opacity,
    props: { kind: 'rect', w, h, fill, radius, stroke: '' },
  })
  const text = (key, value, x, y, w, size, color, align = 'left') => ({
    id: 'shape:proof-' + key, type: 'ca-text', parentId: board.id, x, y,
    props: {
      text: value, w, h: Math.ceil(size * 1.24), size, color, align, line: 1.24,
      font: 'Noto Sans CJK SC', autoSize: false,
    },
  })

  const [before, after] = sources
  const panels = [before, after].map((source, index) => ({
    id: 'shape:proof-panel-' + index, type: 'image', parentId: board.id, x: half * index, y: 0,
    props: { assetId: source.props.assetId, crop, w: half, h: num.h },
  }))

  editor.markHistoryStoppingPoint('proof')
  editor.run(() => {
    editor.createShape(board)
    editor.createShapes([
      ...panels,
      rect('divider', half - 1, 0, 2, num.h, '#f6eede', 0, 0.65),
      rect('before-chip', 433, 1020, 158, 60, '#f5e8ce', 12, 0.90),
      rect('after-chip', 1457, 1020, 158, 60, '#f5e8ce', 12, 0.90),
      rect('disclosure-chip', 1787, 1096, 237, 34, '#1f1915', 6, 0.67),
      text('before-label', copy.before, 434, 1028, 156, 36, '#342820', 'center'),
      text('after-label', copy.after, 1458, 1028, 156, 36, '#342820', 'center'),
      text('brand', copy.brand, 178, 48, 340, 35, '#fff6e1'),
      text('disclosure', copy.disclosure, 1796, 1099, 214, 23, '#fff6e1', 'right'),
    ])
  })
  editor.select(board.id)
  editor.zoomToSelection({animation: {duration: 0}})
  return board.id
}
