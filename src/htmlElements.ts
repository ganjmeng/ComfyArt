import { html, parse, type DefaultTreeAdapterTypes } from 'parse5'

// Inspect markup without loading resources or running scripts. A template's
// children live in a separate fragment until the page instantiates them.
export function* htmlElements(source: string) {
  const pending: DefaultTreeAdapterTypes.Node[] = [parse(source, { sourceCodeLocationInfo: true })]
  while (pending.length) {
    const node = pending.pop()!
    if ('childNodes' in node) {
      for (let i = node.childNodes.length - 1; i >= 0; i--) pending.push(node.childNodes[i])
    }
    if (!('tagName' in node) || node.namespaceURI !== html.NS.HTML) continue
    if ('content' in node) pending.push(node.content)
    yield node
  }
}
