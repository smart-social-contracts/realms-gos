import { describe, expect, it } from 'vitest';
import { resolveExtensionMountMode } from './extension-runtime-mode';
import type { ExtensionManifestInfo } from './extension-manifest';

const sandboxedManifest: ExtensionManifestInfo = {
	name: 'member_dashboard',
	runtime: 'sandboxed',
};

const inProcessManifest: ExtensionManifestInfo = {
	name: 'admin_dashboard',
};

describe('resolveExtensionMountMode', () => {
	it('returns not_installed when version is missing', () => {
		expect(resolveExtensionMountMode(null, sandboxedManifest, 'vouched')).toEqual({
			kind: 'not_installed',
		});
	});

	it('returns manifest_unavailable when version exists but manifest is null', () => {
		expect(resolveExtensionMountMode('1.1.2', null, 'vouched')).toEqual({
			kind: 'manifest_unavailable',
		});
	});

	it('never selects in_process when manifest is unavailable', () => {
		const mode = resolveExtensionMountMode('1.1.2', null, 'vouched');
		expect(mode.kind).not.toBe('in_process');
	});

	it('selects sandboxed when manifest declares sandboxed runtime', () => {
		expect(resolveExtensionMountMode('1.1.2', sandboxedManifest, 'not_in_release')).toEqual({
			kind: 'sandboxed',
		});
	});

	it('loads no version other than the one it judged, and asks again', () => {
		const judged: ExtensionManifestInfo = { name: 'voting', version: '1.14.2', digest: 'sha256:a' };
		expect(resolveExtensionMountMode('1.14.3', judged, 'vouched')).toEqual({ kind: 'manifest_unavailable' });
		expect(resolveExtensionMountMode('1.14.3', { ...judged, runtime: 'sandboxed' }, 'vouched')).toEqual({
			kind: 'manifest_unavailable',
		});
		expect(resolveExtensionMountMode('1.14.2', judged, 'vouched')).toEqual({ kind: 'in_process' });
	});

	it('selects in_process for an extension the release vouches for', () => {
		expect(resolveExtensionMountMode('1.0.0', inProcessManifest, 'vouched')).toEqual({
			kind: 'in_process',
		});
	});

	it('opens no other extension inside the page, and says why', () => {
		expect(resolveExtensionMountMode('1.0.0', inProcessManifest, 'not_in_release')).toEqual({
			kind: 'not_in_release',
		});
		expect(resolveExtensionMountMode('1.0.0', inProcessManifest, 'no_checksum')).toEqual({
			kind: 'no_checksum',
		});
	});
});
