// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PORTAL_ORIGIN, frameInPortal, sendBridgeInit } from './test-stubs/portal-frame';

/**
 * Who may open the realm's channel to its portal, the way to the member's session: only the window that embeds
 * the page, and only from a portal's origin (portal-origins.js).
 */

let bridge: typeof import('./portal-bridge');
let dispose = () => {};
const ports: MessagePort[] = [];

/** Offers the realm a channel the way `send` does; resolves with what the realm said on it. */
async function offerChannel(send: (port: MessagePort) => void) {
	const channel = new MessageChannel();
	ports.push(channel.port1 as unknown as MessagePort);
	const said: string[] = [];
	channel.port1.onmessage = (event) => said.push(event.data?.type);
	send(channel.port2 as unknown as MessagePort);
	await new Promise((resolve) => setTimeout(resolve, 30));
	return said;
}

beforeEach(async () => {
	vi.resetModules();
	sessionStorage.setItem('realms:portal-embed', '1');
	delete (globalThis as any).__CANISTER_IDS;
	bridge = await import('./portal-bridge');
});

afterEach(() => {
	dispose();
	for (const port of ports.splice(0)) port.close();
	sessionStorage.clear();
	delete (globalThis as any).__CANISTER_IDS;
});

describe('the channel to the portal', () => {
	it('is opened by the portal that embeds the page, which is then asked for the session', async () => {
		frameInPortal();
		dispose = bridge.initPortalBridge();
		const said = await offerChannel((port) => sendBridgeInit(port));
		expect(said).toEqual(['bridge:ready', 'auth:request-delegation']);
	});

	it('is opened by the portal this realm was deployed for, wherever it runs', async () => {
		(globalThis as any).__CANISTER_IDS = { portal_url: 'https://portal.example.org' };
		frameInPortal();
		dispose = bridge.initPortalBridge();
		const said = await offerChannel((port) => sendBridgeInit(port, { origin: 'https://portal.example.org' }));
		expect(said).toEqual(['bridge:ready', 'auth:request-delegation']);
	});

	it('is not opened by the embedding window from an origin that is no portal', async () => {
		frameInPortal();
		dispose = bridge.initPortalBridge();
		for (const origin of ['https://evil.example', 'null', 'https://bkyz2-fmaaa-aaaaa-qaaaq-cai.raw.icp0.io', '']) {
			expect(await offerChannel((port) => sendBridgeInit(port, { origin }))).toEqual([]);
		}
	});

	it('is not opened by a frame inside the page, such as a sandboxed extension', async () => {
		frameInPortal();
		dispose = bridge.initPortalBridge();
		const extension = document.createElement('iframe');
		document.body.appendChild(extension);
		const said = await offerChannel((port) =>
			sendBridgeInit(port, { origin: 'null', source: extension.contentWindow })
		);
		expect(said).toEqual([]);
		// Not even when it claims a portal's origin.
		expect(
			await offerChannel((port) => sendBridgeInit(port, { origin: PORTAL_ORIGIN, source: extension.contentWindow }))
		).toEqual([]);
	});

	it('is not opened by a window that opened the page, nor in a page no portal embeds', async () => {
		Object.defineProperty(window, 'parent', { value: window, configurable: true });
		dispose = bridge.initPortalBridge();
		const opener = document.createElement('iframe');
		document.body.appendChild(opener);
		expect(await offerChannel((port) => sendBridgeInit(port, { source: opener.contentWindow }))).toEqual([]);
		expect(await offerChannel((port) => sendBridgeInit(port, { source: window }))).toEqual([]);
	});

	it('is not replaced by a stranger once the portal opened it', async () => {
		frameInPortal();
		dispose = bridge.initPortalBridge();
		const portal = await offerChannel((port) => sendBridgeInit(port));
		await offerChannel((port) => sendBridgeInit(port, { origin: 'https://evil.example' }));
		bridge.portalNavPush('/proposals');
		await new Promise((resolve) => setTimeout(resolve, 30));
		expect(portal).toContain('nav:push');
	});
});
