// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest';
import { BRIDGE_PROTOCOL_VERSION, BRIDGE_SOURCE } from '@realmsgos/extension-bridge';

vi.mock('$lib/realm', () => ({ quarter: { read: vi.fn(), run: vi.fn() } }));

const { SandboxBridgeService } = await import('./extension-bridge-host');

/** A sandboxed extension with the navigate capability, through the real host service; returns what it navigated to. */
async function sandboxedExtension() {
	const iframe = document.createElement('iframe');
	document.body.appendChild(iframe);
	vi.spyOn(iframe.contentWindow!, 'postMessage').mockImplementation(() => {});
	const navigate = vi.fn(async () => {});
	const service = new SandboxBridgeService(iframe, {
		extensionId: 'board',
		manifest: { capabilities: ['navigate'] },
		callSync: vi.fn(),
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
	let id = 0;
	return {
		async navigateTo(path: string) {
			send({ kind: 'navigate', id: ++id, path });
			await new Promise((resolve) => setTimeout(resolve, 0));
		},
		navigate
	};
}

describe('a sandboxed extension’s navigate', () => {
	it('takes the member to a page of the app', async () => {
		const extension = await sandboxedExtension();
		await extension.navigateTo('/extensions/voting/../vault?tab=1');
		expect(extension.navigate).toHaveBeenCalledWith('/extensions/vault?tab=1');
	});

	it('never loads a file of the realm in its window', async () => {
		const extension = await sandboxedExtension();
		await extension.navigateTo('/ext/board/1.0.0/frontend/dist/pwn.html');
		await extension.navigateTo('/dashboard/%2e%2e/custom/logo.png');
		expect(extension.navigate).not.toHaveBeenCalled();
	});
});

describe("a sandboxed extension's dialogs", () => {
	it('go with it when its bridge is destroyed', async () => {
		const { bridgeModalRequest, requestBridgeModal, EXTENSION_CLOSED } = await import('$lib/stores/bridge-modal');
		const { get } = await import('svelte/store');
		const iframe = document.createElement('iframe');
		document.body.appendChild(iframe);
		const service = new SandboxBridgeService(iframe, {
			extensionId: 'board',
			manifest: { capabilities: ['modal'] },
			callSync: vi.fn(),
			callAsync: vi.fn(),
			navigate: vi.fn(async () => {}),
			getHostState: () => ({}) as any,
			subscribeHostState: () => () => {},
		});
		const shown = requestBridgeModal({ from: 'board', title: 't', body: 'one', actions: [] });
		const waiting = requestBridgeModal({ from: 'board', title: 't', body: 'two', actions: [] });
		service.destroy();
		await expect(shown).rejects.toThrow(EXTENSION_CLOSED);
		await expect(waiting).rejects.toThrow(EXTENSION_CLOSED);
		expect(get(bridgeModalRequest)).toBeNull();
	});
});
