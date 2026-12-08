const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { createRequire, stripTypeScriptTypes } = require('node:module');
const { resolve } = require('node:path');

const component = resolve(process.argv[2], 'src/ui/HtmlEmbedFrame.tsx');
const source = readFileSync(component, 'utf8');
const renderSource = source.slice(source.indexOf('function embeddedHtml'), source.indexOf('export function'));
const { html, parse } = createRequire(component)('parse5');
const project = new Function('html', 'parse', `${stripTypeScriptTypes(renderSource)}\nreturn embeddedHtml;`)(html, parse);

const links = `<a href="#goal">Default</a>
<a href="#goal" target="_self">Same context</a>
<a target="_SeLf" href="#goal">Mixed case</a>
<a href="#goal" target="_blank">New context</a>
<a href="#goal" target="deliverable">Named context</a>
<a href="#goal" target="_self" download>Download</a>
<a href="#goal" target="_self" onclick="return false">Authored handler</a>`;
const expected = links
  .replace('href="#goal">Default', 'href="about:srcdoc#goal">Default')
  .replace('href="#goal" target="_self">Same context', 'href="about:srcdoc#goal" target="_self">Same context')
  .replace('target="_SeLf" href="#goal"', 'target="_SeLf" href="about:srcdoc#goal"');

assert.equal(project(`<head><base href="/authored/"></head><body>${links}</body>`),
  `<head><base href="/authored/"></head><body>${links}</body>`);
assert.equal(project(links), expected);
console.log('Passed fragment projection controls for default, _self, mixed case, other targets, base, download and authored handler.');
