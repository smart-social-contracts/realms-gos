// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { frameInPortal, sendBridgeInit } from './test-stubs/portal-frame';

/**
 * `ui:ready` lifts the portal's splash. The portal opens a new channel for every `bridge:hello` and closes the one
 * before, so a `ui:ready` sent on the old one can be lost: the realm says it again on every new channel.
 */

async function freshBridge() {
	vi.resetModules();
	frameInPortal();
	return await import('./portal-bridge.ts');
}

const FLUSH = 'test:flush';

/** Hand the realm a port the way the portal host does, and record what it posts there. */
function handshake(): { sent: Array<Record<string, unknown>>; delivered: () => Promise<void> } {
	const channel = new MessageChannel();
	const sent: Array<Record<string, unknown>> = [];
	let flushed = () => {};
	channel.port1.onmessage = (event) => {
		if (event.data?.type === FLUSH) flushed();
		else sent.push(event.data);
	};
	channel.port1.start?.();
	sendBridgeInit(channel.port2);
	// Everything the realm has posted on this port so far has arrived. The channel is Node's (jsdom has none), and a
	// setTimeout(0) can run before it delivers; a port keeps its order, so a marker posted after arrives after.
	const delivered = () =>
		new Promise<void>((resolve) => {
			flushed = resolve;
			channel.port2.postMessage({ type: FLUSH });
		});
	return { sent, delivered };
}
const readies = (sent: Array<Record<string, unknown>>) => sent.filter((msg) => msg.type === 'ui:ready').length;

beforeEach(() => sessionStorage.setItem('realms:portal-embed', '1'));
afterEach(() => sessionStorage.clear());

describe('ui:ready', () => {
	it('is said again on a channel the portal opens after the realm was ready', async () => {
		const bridge = await freshBridge();
		const dispose = bridge.initPortalBridge();
		handshake();
		// Said on the first channel, which the second handshake closes: that one may never arrive.
		expect(bridge.portalUiReady()).toBe(true);
		const second = handshake();
		await second.delivered();
		dispose();
		expect(readies(second.sent)).toBe(1);
	});

	it('is not said before the realm is ready', async () => {
		const bridge = await freshBridge();
		const dispose = bridge.initPortalBridge();
		const { sent, delivered } = handshake();
		await delivered();
		dispose();
		expect(readies(sent)).toBe(0);
	});

	it('said before there is a channel, it goes on the first one', async () => {
		const bridge = await freshBridge();
		const dispose = bridge.initPortalBridge();
		expect(bridge.portalUiReady()).toBe(false);
		const { sent, delivered } = handshake();
		await delivered();
		dispose();
		expect(readies(sent)).toBe(1);
	});
});
