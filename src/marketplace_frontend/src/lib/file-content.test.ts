import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { fileContent, packageDigest } from './package-digest.ts';

const encode = (s: string) => new TextEncoder().encode(s);

describe('what the review panel shows of a file', () => {
	it('is the text of the very bytes the digest is computed from', async () => {
		const hooks = encode('def on_join(ctx):\n    return "ok"\n');
		const files = new Map([['manifest.json', encode('{"kind": "codex"}')], ['backend/hooks.py', hooks]]);
		const { files: hashed } = await packageDigest(files);
		const shown = hashed.map((f) => ({ path: f.path, content: fileContent(files.get(f.path)!) }));
		assert.deepEqual(shown.find((f) => f.path === 'backend/hooks.py')?.content, { text: 'def on_join(ctx):\n    return "ok"\n' });
	});

	it('says a file that is not UTF-8 is binary, with its first bytes', () => {
		assert.deepEqual(fileContent(new Uint8Array([0xff, 0x00, 0x41])), { binary: true, head: 'ff 00 41' });
	});
});
