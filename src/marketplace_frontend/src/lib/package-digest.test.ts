import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';
import { byUtf8, packageDigest, packageNamespace, pathProblem, sha256Hex, taken, visiblePath } from './package-digest.ts';

const VECTORS = new URL('../../../../tests/fixtures/package-digest-vectors.json', import.meta.url);
const { packages } = JSON.parse(readFileSync(VECTORS, 'utf8'));
// The vectors file as the realm, the CLI and the file registry read it: unchanged by this module's own checks
const VECTORS_SHA256 = 'aca76b5cff7be50c5b744c23c8db4c5617e9a181601e4dd88fd630e0ecdc2b23';

function body(spec: { text?: string; pattern?: string; length?: number }): Uint8Array {
  if (spec.text !== undefined) return new TextEncoder().encode(spec.text);
  const pattern = new TextEncoder().encode(spec.pattern!);
  const out = new Uint8Array(spec.length!);
  for (let i = 0; i < out.length; i++) out[i] = pattern[i % pattern.length];
  return out;
}

describe('packageDigest, on the shared vectors', () => {
  for (const pkg of packages) {
    it(`computes the digest a realm computes: ${pkg.name}`, async () => {
      const files = new Map<string, Uint8Array>(Object.entries(pkg.files).map(([p, s]) => [p, body(s as never)]));
      const { digest, files: listed } = await packageDigest(files);
      assert.deepEqual(listed.map((f) => f.path), pkg.taken);
      assert.deepEqual(Object.fromEntries(listed.map((f) => [f.path, f.sha256])), pkg.sha256);
      assert.equal(digest, pkg.digest);
    });
  }
});

describe('the rules the digest follows', () => {
  it('orders paths by their UTF-8 bytes, not by UTF-16 code units', () => {
    const paths = ['frontend/\uff5e.js', 'frontend/\u{1f600}.js', 'frontend/Z.js', 'frontend/a.js'];
    assert.deepEqual([...paths].sort(byUtf8), ['frontend/Z.js', 'frontend/a.js', 'frontend/\uff5e.js', 'frontend/\u{1f600}.js']);
    assert.notDeepEqual([...paths].sort(), [...paths].sort(byUtf8));
  });

  it('takes a codex manifest and hooks, and an extension manifest, entry when it has a backend, and frontend', () => {
    assert.equal(taken('backend/hooks.py', { kind: 'codex' }), true);
    assert.equal(taken('frontend/a.js', { kind: 'codex' }), false);
    assert.equal(taken('backend/entry.py', {}), false);
    assert.equal(taken('backend/entry.py', { backend: true }), true);
    assert.equal(taken('screenshots/a.png', {}), false);
  });

  it('reviews extensions and codices where a realm installs them from', () => {
    assert.equal(packageNamespace('ext', 'voting', '1.0.0'), 'ext/voting/1.0.0');
    assert.equal(packageNamespace('codex', 'syntropia/membership', '1.0.0'), 'ext/syntropia/membership/1.0.0');
    assert.equal(packageNamespace('assistant', 'acme/helper', '0.1.0'), 'assistant/acme/helper/0.1.0');
  });
});

describe('file paths a realm does not take', () => {
  const manifest = new TextEncoder().encode('{"name": "x", "version": "1.0.0"}');
  const one = new TextEncoder().encode('one();');
  const two = new TextEncoder().encode('two();');

  it('gives each package one digest of its own: a path with a tab or a line break has none', async () => {
    // A has frontend/x and frontend/y; B has one file, at a path that holds A's two digest lines joined.
    const a = new Map([['manifest.json', manifest], ['frontend/x', one], ['frontend/y', two]]);
    const joined = `frontend/x\t${await sha256Hex(one)}\nfrontend/y`;
    const b = new Map([['manifest.json', manifest], [joined, two]]);
    assert.match((await packageDigest(a)).digest, /^sha256:[0-9a-f]{64}$/);
    await assert.rejects(packageDigest(b), (e: Error) => {
      assert.match(e.message, /has a control character in its path, which a realm does not take/);
      assert.ok(e.message.includes('frontend/x\\u{0009}') && e.message.includes('\\u{000A}frontend/y'), e.message);
      assert.match(e.message, /this version cannot be approved/);
      return true;
    });
  });

  it('refuses what the realm refuses, and takes the rest', () => {
    for (const path of ['', 'frontend/a\tb', 'frontend/a\nb', 'frontend/\u007f', 'frontend/\u0085', 'frontend/\ud800',
                        '/frontend/a.js', 'frontend/a.js/', 'frontend//a.js', 'frontend/./a.js', 'frontend/../a.js']) {
      assert.ok(pathProblem(path), JSON.stringify(path));
    }
    for (const path of ['manifest.json', 'frontend/dist/index.js', 'frontend/assets/logo.v2.svg', 'frontend/😀.png',
                        'frontend/\u202ejs.exe']) {
      assert.equal(pathProblem(path), null, JSON.stringify(path));
    }
  });

  it('shows a path with the characters that hide or turn text written out', () => {
    assert.equal(visiblePath('frontend/\u202egpj.exe'), 'frontend/\\u{202E}gpj.exe');
    assert.equal(visiblePath('frontend/a\u200bb.js'), 'frontend/a\\u{200B}b.js');
    assert.equal(visiblePath('frontend/a\tb'), 'frontend/a\\u{0009}b');
    assert.equal(visiblePath('frontend/😀.png'), 'frontend/😀.png');
    assert.equal(visiblePath('frontend/index.js'), 'frontend/index.js');
  });

  it('leaves the shared vectors as they are', async () => {
    const bytes = readFileSync(VECTORS);
    assert.equal(await sha256Hex(new Uint8Array(bytes)), VECTORS_SHA256);
    for (const pkg of packages) for (const path of Object.keys(pkg.files)) assert.equal(pathProblem(path), null, path);
  });
});
