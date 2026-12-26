import { createHash } from 'node:crypto';
import { mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { inPageExtensions } from '../../scripts/in-page-extensions';

const digest = (c: string) => `sha256:${c.repeat(64)}`;

function lock(gosVersion: string, packages: object[]) {
	return JSON.stringify({ format: 'realms-gos/packages-lock 1', gos_version: gosVersion, packages });
}

/** A folder of lists: upgrade-from.json naming `earlier` (with the sha256 given, or the right one), and the files. */
function listsDir(earlier: { file: string; gos_version: string; text: string; sha256?: string }[], leftOut: object[] = []) {
	const dir = mkdtempSync(join(tmpdir(), 'in-page-'));
	for (const list of earlier) writeFileSync(join(dir, list.file), list.text);
	const lists = earlier.map((l) => ({
		file: l.file,
		gos_version: l.gos_version,
		sha256: l.sha256 ?? createHash('sha256').update(l.text).digest('hex')
	}));
	writeFileSync(join(dir, 'upgrade-from.json'), JSON.stringify({ lists, left_out: leftOut }));
	return dir;
}

const PREVIOUS = lock('0.8.3', [
	{ id: 'voting', kind: 'extension', version: '1.0.0', digest: digest('a') },
	{ id: 'vault', kind: 'extension', version: '1.0.0', digest: digest('b') },
	{ id: 'agora', kind: 'codex', version: '1.0.0', digest: digest('c') }
]);
const THIS_RELEASE = lock('0.8.4', [
	{ id: 'voting', kind: 'extension', version: '1.1.0', digest: digest('d') },
	{ id: 'vault', kind: 'extension', version: '1.1.0', digest: digest('e') }
]);

describe('the extensions a build lets run inside the realm page', () => {
	it('are this release’s and those of the releases it can be upgraded from, less those left out', () => {
		const dir = listsDir(
			[{ file: 'packages-0.8.3.lock.json', gos_version: '0.8.3', text: PREVIOUS }],
			[{ id: 'vault', version: '1.0.0', digest: digest('b'), why: 'its upload page wrote anywhere' }]
		);
		writeFileSync(join(dir, 'this.lock.json'), THIS_RELEASE);
		expect(inPageExtensions(join(dir, 'this.lock.json'), dir)).toEqual([
			{ id: 'voting', version: '1.1.0', digest: digest('d') },
			{ id: 'vault', version: '1.1.0', digest: digest('e') },
			{ id: 'voting', version: '1.0.0', digest: digest('a') }
		]);
	});

	it('are none without any list: the build fails closed', () => {
		expect(inPageExtensions('', listsDir([]))).toEqual([]);
	});

	it('stop the build when an earlier list is not the one its sha256 names', () => {
		const dir = listsDir([
			{ file: 'packages-0.8.3.lock.json', gos_version: '0.8.3', text: PREVIOUS, sha256: '0'.repeat(64) }
		]);
		expect(() => inPageExtensions('', dir)).toThrow(/packages-0\.8\.3\.lock\.json is sha256 [0-9a-f]{64}, not/);
	});

	it('stop the build on a list that cannot be read', () => {
		const dir = listsDir([]);
		writeFileSync(join(dir, 'this.lock.json'), lock('0.8.4', [{ id: 'x', kind: 'extension', version: '1', digest: 'md5:1' }]));
		expect(() => inPageExtensions(join(dir, 'this.lock.json'), dir)).toThrow(/digest/);
	});

	it('come from the committed lists, which match their sha256', () => {
		expect(() => inPageExtensions('', 'release-lists')).not.toThrow();
	});
});
