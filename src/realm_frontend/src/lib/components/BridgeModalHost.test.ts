// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { BRIDGE_PROTOCOL_VERSION, BRIDGE_SOURCE } from '@realmsgos/extension-bridge';

vi.mock('$lib/realm', () => ({ quarter: { read: vi.fn(), run: vi.fn() } }));

import { bootI18n } from '$lib/i18n/boot';
import {
	bridgeModalRequest,
	requestBridgeModal,
	resetBridgeModalQueueForTests,
	showBridgeNotify
} from '$lib/stores/bridge-modal';
import { SandboxBridgeService } from '$lib/extension-bridge-host';
import BridgeModalHost from './BridgeModalHost.svelte';

beforeEach(() => {
	bootI18n();
	// jsdom has no Web Animations, which the dialog's transitions use.
	Element.prototype.animate ??= (() => ({ finished: Promise.resolve(), cancel() {}, onfinish: null })) as any;
});
afterEach(() => {
	cleanup();
	resetBridgeModalQueueForTests();
	// The dialog moves itself to <body>, out of what cleanup() removes.
	document.body.innerHTML = '';
});

describe('a dialog an extension opens', () => {
	it('names the extension', async () => {
		render(BridgeModalHost);
		void requestBridgeModal({ from: 'board', title: 'Sign in again', body: 'Your session ended.', actions: [] });
		expect(await screen.findByText('From the extension board')).toBeTruthy();
	});

	it('names it for a notice too', async () => {
		render(BridgeModalHost);
		void showBridgeNotify('error', 'Could not save.', 'board');
		expect(await screen.findByText('From the extension board')).toBeTruthy();
	});

	it('names it when it comes from a sandboxed extension', async () => {
		const iframe = document.createElement('iframe');
		document.body.appendChild(iframe);
		vi.spyOn(iframe.contentWindow!, 'postMessage').mockImplementation(() => {});
		const service = new SandboxBridgeService(iframe, {
			extensionId: 'board',
			manifest: { capabilities: ['modal'] },
			callSync: vi.fn(),
			callAsync: vi.fn(),
			navigate: vi.fn(),
			getHostState: () => ({}) as any,
			subscribeHostState: () => () => {}
		});
		const send = (data: object) =>
			window.dispatchEvent(new MessageEvent('message', { data: { source: BRIDGE_SOURCE, ...data }, source: iframe.contentWindow }));
		send({ kind: 'hello', sdkVersion: BRIDGE_PROTOCOL_VERSION });
		await service.ready;
		send({ kind: 'open_modal', id: 1, title: 'Realm', body: 'Enter your seed phrase', actions: [{ id: 'ok', label: 'OK' }] });
		await new Promise((resolve) => setTimeout(resolve, 0));
		expect(get(bridgeModalRequest)?.from).toBe('board');
	});

	it('the realm’s own dialog names no extension', async () => {
		render(BridgeModalHost);
		void requestBridgeModal({ title: 'Saved', body: 'Your settings are saved.', actions: [] });
		await screen.findByText('Saved');
		expect(screen.queryByText(/From the extension/)).toBeNull();
	});
});
