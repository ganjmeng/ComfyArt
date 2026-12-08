(boardId) => {
  const editor = window.__caEditor
  const board = editor.getShape(boardId)
  if (!board) return null
  const children = editor.getSortedChildIdsForParent(boardId).map((id) => editor.getShape(id))
  const getAsset = (id) => {
    const asset = editor.getAsset(id)
    return {
      id: asset.id, src: asset.props.src, name: asset.props.name,
      w: asset.props.w, h: asset.props.h, mimeType: asset.props.mimeType,
    }
  }
  return {
    board: {id: board.id, w: board.props.w, h: board.props.h, name: board.props.name},
    sources: editor.getCurrentPageShapes().filter((shape) => shape.type === 'image' && shape.parentId !== boardId)
      .map((shape) => ({id: shape.id, x: shape.x, y:shape.y, crop: shape.props.crop, ...{asset:getAsset(shape.props.assetId)}})),
    images: children.filter((shape) => shape.type === 'image').map((shape) => ({
      id: shape.id, parent: shape.parentId, x: shape.x, y: shape.y, w: shape.props.w, h: shape.props.h,
      crop: shape.props.crop, asset: getAsset(shape.props.assetId),
    })),
    text: children.filter((shape) => shape.type === 'ca-text')
      .map((shape) => ({id: shape.id, parent:shape.parentId, text:shape.props.text, size:shape.props.size})),
    vector_ids: children.filter((shape) => shape.type === 'ca-shape').map((shape) => shape.id),
  }
}
