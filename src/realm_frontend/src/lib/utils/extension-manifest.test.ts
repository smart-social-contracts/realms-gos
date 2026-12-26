import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import {
	parseExtensionIdFromPath,
	resolveExtensionRepoUrl,
	type ExtensionManifestInfo,
} from './extension-manifest';

const { realmRead, publishedManifest } = vi.hoisted(() => ({
	realmRead: vi.fn(),
	publishedManifest: vi.fn(),
}));

vi.mock('$lib/realm', () => ({
	read: realmRead,
	must: async (reply: Promise<Record<string, unknown>>) => {
		const out = await reply;
		if (!out.ok) throw new Error(String(out.error));
		return out;
	},
}));

vi.mock('$lib/file-registry-client', () => ({
	getExtensionManifest: publishedManifest,
	getFileRegistryCanisterIds: () => ['registry'],
}));

const DASHBOARD_PAGE = {
	ok: true,
	extensions: [
		{
			id: 'member_dashboard',
			version: '1.0.0',
			sidebar: {},
			access: { profiles: ['member'] },
			manifest: { runtime: 'sandboxed' },
		},
	],
	next: null,
};

describe('fetchInstalledExtensions', () => {
	beforeEach(async () => {
		vi.useFakeTimers();
		const { clearExtensionManifestCache } = await import('./extension-manifest');
		clearExtensionManifestCache();
		realmRead.mockReset();
		publishedManifest.mockReset();
		publishedManifest.mockResolvedValue({ name: 'Member dashboard' });
	});

	afterEach(async () => {
		const { clearExtensionManifestCache } = await import('./extension-manifest');
		clearExtensionManifestCache();
		vi.useRealTimers();
	});

	it('retries after a transient failure instead of caching an empty result forever', async () => {
		realmRead
			.mockRejectedValueOnce(new Error('backend unavailable'))
			.mockResolvedValueOnce(DASHBOARD_PAGE);

		const {
			fetchInstalledExtensions,
			getExtensionManifest,
			clearExtensionManifestCache,
		} = await import('./extension-manifest');

		const first = fetchInstalledExtensions();
		await vi.advanceTimersByTimeAsync(1000);
		await expect(first).resolves.toMatchObject({
			member_dashboard: { version: '1.0.0' },
		});
		expect(realmRead).toHaveBeenCalledTimes(2);

		const manifest = await getExtensionManifest('member_dashboard');
		expect(manifest).toMatchObject({
			name: 'Member dashboard',
			runtime: 'sandboxed',
			version: '1.0.0',
			profiles: ['member'],
		});
		expect(publishedManifest).toHaveBeenCalledWith('registry', 'member_dashboard', '1.0.0');

		clearExtensionManifestCache();
		realmRead
			.mockRejectedValueOnce(new Error('fail 1'))
			.mockRejectedValueOnce(new Error('fail 2'))
			.mockRejectedValueOnce(new Error('fail 3'));

		const exhausted = fetchInstalledExtensions();
		await vi.advanceTimersByTimeAsync(4000);
		await expect(exhausted).resolves.toEqual({});
		expect(realmRead).toHaveBeenCalledTimes(5);

		realmRead.mockResolvedValueOnce(DASHBOARD_PAGE);
		const recovered = fetchInstalledExtensions();
		await expect(recovered).resolves.toMatchObject({
			member_dashboard: { version: '1.0.0' },
		});
		expect(realmRead).toHaveBeenCalledTimes(6);
	});
});

describe('getExtensionManifest', () => {
	it('fetches the published manifest of the extension asked for, once, and of no other', async () => {
		const { clearExtensionManifestCache, getExtensionManifest, getInstalledExtensionVersion } = await import(
			'./extension-manifest'
		);
		clearExtensionManifestCache();
		realmRead.mockReset();
		publishedManifest.mockReset();
		publishedManifest.mockImplementation(async (_registry: string, id: string) => ({ name: id, author: 'Realms' }));
		realmRead.mockResolvedValue({
			ok: true,
			extensions: ['voting', 'vault', 'journal'].map((id) => ({
				id,
				version: '1.0.0',
				sidebar: {},
				access: {},
				manifest: { runtime: 'sandboxed' },
			})),
			next: null,
		});
		await getInstalledExtensionVersion('vault');
		expect(publishedManifest).not.toHaveBeenCalled();
		const [first, second] = await Promise.all([getExtensionManifest('vault'), getExtensionManifest('vault')]);
		expect(first).toMatchObject({ id: 'vault', runtime: 'sandboxed', author: 'Realms', version: '1.0.0' });
		expect(second).toEqual(first);
		expect(publishedManifest.mock.calls.map((call) => call[1])).toEqual(['vault']);
		await expect(getExtensionManifest('missing')).resolves.toBeNull();
		clearExtensionManifestCache();
	});
});

describe('installedManifest', () => {
	const row = (manifest: Record<string, unknown>) => ({
		id: 'vault',
		version: '1.0.0',
		sidebar: {},
		access: { profiles: ['member'] },
		manifest,
	});
	// What a publisher could upload again for the same version, after the realm installed it.
	const republished = {
		name: 'vault',
		author: 'Realms',
		runtime: 'sandboxed',
		capabilities: ['navigate', 'modal', 'notify'],
		entry_access: { functions: { pay: 'public' } },
	};

	it('takes how the extension opens, what it may ask and who calls it from the realm\'s row only', async () => {
		const { installedManifest } = await import('./extension-manifest');
		const out = installedManifest(row({ runtime: 'in_process' }), republished);
		expect(out.runtime).toBe('in_process');
		expect(out.capabilities).toBeUndefined();
		expect(out.entry_access).toBeUndefined();
		expect(out.author).toBe('Realms');
	});

	it('keeps what the realm installed', async () => {
		const { installedManifest } = await import('./extension-manifest');
		const installed = { runtime: 'sandboxed', capabilities: ['notify'], entry_access: { functions: { get: 'member' } } };
		expect(installedManifest(row(installed), republished)).toMatchObject({
			...installed,
			id: 'vault',
			version: '1.0.0',
			profiles: ['member'],
		});
		expect(installedManifest(row({}), null)).toMatchObject({ id: 'vault', name: 'vault', operations: [] });
	});
});

describe('getInstalledExtensionVersion', () => {
	const extensionPage = (version: string, extra: Record<string, unknown>[] = []) => ({
		ok: true,
		extensions: [{ id: 'voting', version, sidebar: {}, access: {} }, ...extra],
		next: null,
	});

	beforeEach(async () => {
		const { clearExtensionManifestCache } = await import('./extension-manifest');
		clearExtensionManifestCache();
		realmRead.mockReset();
		publishedManifest.mockReset();
		publishedManifest.mockResolvedValue(null);
	});

	it('reuses the cached manifests instead of querying per navigation', async () => {
		realmRead.mockResolvedValue(extensionPage('1.4.2'));
		const { getInstalledExtensionVersion, getExtensionManifest } = await import(
			'./extension-manifest'
		);
		await getExtensionManifest('voting');
		await expect(getInstalledExtensionVersion('voting')).resolves.toBe('1.4.2');
		await expect(getInstalledExtensionVersion('voting')).resolves.toBe('1.4.2');
		expect(realmRead).toHaveBeenCalledTimes(1);
	});

	it('refetches once when the extension is missing from the cache', async () => {
		realmRead
			.mockResolvedValueOnce(extensionPage('1.4.2'))
			.mockResolvedValueOnce(
				extensionPage('1.4.2', [{ id: 'vault', version: '0.3.0', sidebar: {}, access: {} }]),
			);
		const { getInstalledExtensionVersion } = await import('./extension-manifest');
		await getInstalledExtensionVersion('voting');
		await expect(getInstalledExtensionVersion('vault')).resolves.toBe('0.3.0');
		expect(realmRead).toHaveBeenCalledTimes(2);
	});

	it('fresh bypasses the cache (upgrade during the session)', async () => {
		realmRead
			.mockResolvedValueOnce(extensionPage('1.4.2'))
			.mockResolvedValueOnce(extensionPage('1.5.0'));
		const { getInstalledExtensionVersion } = await import('./extension-manifest');
		await expect(getInstalledExtensionVersion('voting')).resolves.toBe('1.4.2');
		await expect(getInstalledExtensionVersion('voting', { fresh: true })).resolves.toBe('1.5.0');
		await expect(getInstalledExtensionVersion('voting')).resolves.toBe('1.5.0');
		expect(realmRead).toHaveBeenCalledTimes(2);
	});
});

describe('parseExtensionIdFromPath', () => {
	it('extracts extension id from extension routes', () => {
		expect(parseExtensionIdFromPath('/extensions/voting')).toBe('voting');
		expect(parseExtensionIdFromPath('/extensions/voting/settings')).toBe('voting');
		expect(parseExtensionIdFromPath('/r/agorastaging/extensions/justice_litigation')).toBe(
			'justice_litigation',
		);
	});

	it('returns null for non-extension routes', () => {
		expect(parseExtensionIdFromPath('/settings')).toBeNull();
		expect(parseExtensionIdFromPath('/')).toBeNull();
	});
});

describe('resolveExtensionRepoUrl', () => {
	it('prefers doc_url over repository', () => {
		const manifest: ExtensionManifestInfo = {
			name: 'voting',
			doc_url: 'https://github.com/example/doc',
			repository: 'https://github.com/example/repo',
		};
		expect(resolveExtensionRepoUrl(manifest, 'voting')).toBe('https://github.com/example/doc');
	});

	it('rewrites legacy realms repo paths to realms-extensions', () => {
		const manifest: ExtensionManifestInfo = {
			name: 'voting',
			doc_url: 'https://github.com/smart-social-contracts/realms-gos/tree/main/extensions/voting',
		};
		expect(resolveExtensionRepoUrl(manifest, 'voting')).toBe(
			'https://github.com/smart-social-contracts/realms-extensions/tree/main/extensions/voting',
		);
	});

	it('rewrites legacy bare extensions repo paths', () => {
		const manifest: ExtensionManifestInfo = {
			name: 'market_place',
			doc_url: 'https://github.com/smart-social-contracts/extensions/market_place',
		};
		expect(resolveExtensionRepoUrl(manifest, 'market_place')).toBe(
			'https://github.com/smart-social-contracts/realms-extensions/tree/main/extensions/market_place',
		);
	});

	it('falls back to repository when doc_url is missing', () => {
		const manifest: ExtensionManifestInfo = {
			name: 'vault',
			repository: 'https://github.com/example/vault',
		};
		expect(resolveExtensionRepoUrl(manifest, 'vault')).toBe('https://github.com/example/vault');
	});

	it('links only to an https address, whatever the manifest names', () => {
		for (const doc_url of ['javascript:alert(1)', 'data:text/html,<b>x</b>', 'http://example.org/doc', '//evil.example']) {
			expect(resolveExtensionRepoUrl({ name: 'evil', doc_url }, 'evil'), doc_url).toBeNull();
		}
		expect(resolveExtensionRepoUrl({ name: 'evil', repository: 'vbscript:msgbox(1)' }, 'evil')).toBeNull();
	});

	it('falls back to realms-extensions when no link is in manifest', () => {
		expect(resolveExtensionRepoUrl({ name: 'metrics', doc_url: null }, 'metrics')).toBe(
			'https://github.com/smart-social-contracts/realms-extensions/tree/main/extensions/metrics',
		);
		expect(resolveExtensionRepoUrl(null, 'voting')).toBe(
			'https://github.com/smart-social-contracts/realms-extensions/tree/main/extensions/voting',
		);
	});
});
