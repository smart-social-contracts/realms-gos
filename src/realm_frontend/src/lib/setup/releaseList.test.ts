import { describe, expect, it } from 'vitest';
import { LOCK_MAX, bareVersion, listedForInstall, readLock } from './releaseList';

const D = 'sha256:' + 'ab'.repeat(32);
const ENTRY = { id: 'voting', kind: 'extension', version: '2.1.0', digest: D };
const lock = (packages: unknown[], top: Record<string, unknown> = {}) =>
	JSON.stringify({ format: 'realms-gos/packages-lock 1', gos_version: '0.8.4', packages, ...top });

describe('the list of a release, read as the installer reads it', () => {
	it('gives each package its kind, version and digest, and ignores unknown keys', () => {
		const list = readLock(lock([{ ...ENTRY, size: 5 }], { note: 'x' }), '0.8.4');
		expect(list.packages.get('voting')).toEqual({ kind: 'extension', version: '2.1.0', digest: D });
	});

	it.each([
		[lock([ENTRY, ENTRY]), 'names voting twice'],
		[lock([{ ...ENTRY, kind: 'theme' }]), 'not codex or extension'],
		[lock([{ ...ENTRY, version: '' }]), 'the version is empty'],
		[lock([{ ...ENTRY, digest: 'sha256:' + 'AB'.repeat(32) }]), '64 lowercase hex digits'],
		[lock([{ ...ENTRY, id: '' }]), 'has no id'],
		[lock([{ ...ENTRY, id: 'a/b' }]), "holds a '/'"],
		[lock([{ ...ENTRY, version: '1/0' }]), "holds a '/'"],
		[lock([ENTRY], { format: 'realms-gos/packages-lock 2' }), 'format'],
		[lock([ENTRY], { gos_version: '0.8.5' }), 'not 0.8.4'],
		[lock([ENTRY], { pad: 'x'.repeat(LOCK_MAX) }), 'larger than'],
		['[]', 'format'],
		['nope', 'not JSON']
	])('refuses %#', (text, refused) => {
		expect(() => readLock(text, '0.8.4')).toThrow(refused);
	});

	it('is found under the version without its v', () => {
		expect(bareVersion('v0.8.3-rc7')).toBe('0.8.3-rc7');
		expect(bareVersion('main')).toBe('main');
	});

	it('installs a listed package only where the realm pins its digest', () => {
		const list = readLock(lock([ENTRY]), '0.8.4');
		expect(listedForInstall(list, 'voting', [D])).toEqual({ kind: 'extension', version: '2.1.0', digest: D });
		expect(() => listedForInstall(list, 'voting', [])).toThrow('which this realm does not pin');
		expect(() => listedForInstall(list, 'vault', [D])).toThrow('is not in the list of release 0.8.4');
	});
});
