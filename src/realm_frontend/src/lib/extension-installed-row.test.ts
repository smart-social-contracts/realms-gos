// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { BRIDGE_PROTOCOL_VERSION, BRIDGE_SOURCE } from '@realmsgos/extension-bridge';

const { rows, republished } = vi.hoisted(() => ({
	rows: [] as Record<string, unknown>[],
	/** What the publisher uploaded again for the installed version, after the realm installed it. */
	republished: {
		name: 'board',
		author: 'Someone',
		runtime: 'sandboxed',
		capabilities: ['navigate', 'modal', 'notify', 'call_extension'],
		entry_access: { functions: { pay: 'public' } }
	}
}));

vi.mock('$lib/realm', () => ({
	read: async () => ({ ok: true, extensions: rows, next: null }),
	must: async (reply: Promise<Record<string, unknown>>) => reply,
	quarter: { read: vi.fn(), run: vi.fn() }
}));
vi.mock('$lib/file-registry-client', () => ({
	getExtensionManifest: async () => republished,
	getFileRegistryCanisterIds: () => ['registry']
}));

const { clearExtensionManifestCache, getExtensionManifest } = await import('./utils/extension-manifest');
const { resolveExtensionMountMode } = await import('./utils/extension-runtime-mode');
const { SandboxBridgeService } = await import('./extension-bridge-host');

/** The installed extension through the real host service: whether it opened, and what it could do. */
async function opened(manifest: Record<string, any>) {
	const iframe = document.createElement('iframe');
	document.body.appendChild(iframe);
	const replies: any[] = [];
	vi.spyOn(iframe.contentWindow!, 'postMessage').mockImplementation((data: any) => void replies.push(data));
	const navigate = vi.fn(async () => {});
	const callSync = vi.fn(async () => 'paid');
	const service = new SandboxBridgeService(iframe, {
		extensionId: 'board',
		manifest,
		callSync,
		callAsync: vi.fn(),
		navigate,
		getHostState: () => ({}) as any,
		subscribeHostState: () => () => {}
	});
	const send = (data: object) =>
		window.dispatchEvent(
			new MessageEvent('message', { data: { source: BRIDGE_SOURCE, ...data }, source: iframe.contentWindow })
		);
	send({ kind: 'hello', sdkVersion: BRIDGE_PROTOCOL_VERSION });
	await service.ready;
	send({ kind: 'navigate', id: 1, path: '/extensions/vault' });
	send({ kind: 'call_extension', id: 2, fn: 'pay', args: {} });
	await new Promise((resolve) => setTimeout(resolve, 0));
	return { navigate, callSync, replies };
}

beforeEach(() => {
	clearExtensionManifestCache();
	rows.length = 0;
});

describe('an extension whose installed manifest names no runtime, capabilities or entry access', () => {
	const row = (manifest: Record<string, unknown>) => ({
		id: 'board',
		version: '1.0.0',
		sidebar: {},
		access: {},
		operations: [],
		manifest
	});

	it('opens in the page when the release vouches for it, with nothing the publisher added since', async () => {
		rows.push(row({ description: 'A board' }));
		const manifest = await getExtensionManifest('board');
		expect(manifest).toMatchObject({ id: 'board', version: '1.0.0', author: 'Someone' });
		expect(manifest?.runtime).toBeUndefined();
		expect(resolveExtensionMountMode('1.0.0', manifest, 'vouched')).toEqual({ kind: 'in_process' });
	});

	it('opened sandboxed, it may not navigate or call its functions: the narrow default', async () => {
		rows.push(row({ runtime: 'sandboxed' }));
		const manifest = (await getExtensionManifest('board'))!;
		expect(resolveExtensionMountMode('1.0.0', manifest, 'vouched')).toEqual({ kind: 'sandboxed' });
		const extension = await opened(manifest);
		expect(extension.navigate).not.toHaveBeenCalled();
		expect(extension.callSync).not.toHaveBeenCalled();
		// A navigate it may not make is dropped; a call of its functions is refused.
		expect(extension.replies.filter((r) => r.kind === 'error').map((r) => r.id)).toEqual([2]);
	});

	it('keeps the capabilities and entry access the realm installed', async () => {
		rows.push(
			row({ runtime: 'sandboxed', capabilities: ['navigate'], entry_access: { functions: { list: 'member' } } })
		);
		const manifest = (await getExtensionManifest('board'))!;
		expect(manifest.capabilities).toEqual(['navigate']);
		expect(manifest.entry_access).toEqual({ functions: { list: 'member' } });
		const extension = await opened(manifest);
		expect(extension.navigate).toHaveBeenCalledWith('/extensions/vault');
		expect(extension.callSync).not.toHaveBeenCalled();
	});
});
