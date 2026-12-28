const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync, existsSync } = require('node:fs');
const { resolve } = require('node:path');

const root = resolve(__dirname, '..');
const pages = [
  'index.html', 'features.html', 'showcase.html', 'roadmap.html', 'early-access.html',
  'downloads.html', 'account.html', 'guide.html', 'privacy.html', 'terms.html',
];
const read = (name) => readFileSync(resolve(root, name), 'utf8');

test('primary and resource links point to published candidate paths', () => {
  for (const page of pages) {
    const html = read(page);
    assert.match(html, /aria-label="Primary navigation"/, page);
    assert.match(html, /name="description"/, page);
    assert.match(html, /property="og:image"/, page);
    for (const target of html.matchAll(/href="((?:[a-z-]+\/)?[a-z-]+\.html)(?:#[^"]*)?"/g)) {
      assert.ok(existsSync(resolve(root, target[1])), `${page}: ${target[1]}`);
    }
  }
});

test('the existing early access fallback and disabled account preview are present', () => {
  const html = read('early-access.html');
  assert.match(html, /mailto:support@octascene\.com\?subject=OctaScene%20Early%20Access/);
  assert.match(html, /<form id="email" hidden>/);
  assert.match(html, /<form id="code" hidden>/);
  assert.match(read('privacy.html'), /name="robots" content="noindex"/);
  assert.match(read('terms.html'), /name="robots" content="noindex"/);
});
