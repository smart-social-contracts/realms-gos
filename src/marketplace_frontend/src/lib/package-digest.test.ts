import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';
import { byUtf8, packageDigest, packageNamespace, taken } from './package-digest.ts';

const VECTORS = new URL('../../../../tests/fixtures/package-digest-vectors.json', import.meta.url);
const { packages } = JSON.parse(readFileSync(VECTORS, 'utf8'));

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
