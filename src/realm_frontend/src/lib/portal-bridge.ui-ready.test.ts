// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

/**
 * `ui:ready` lifts the portal's splash. The portal opens a new channel for every `bridge:hello` and closes the one
 * before, so a `ui:ready` sent on the old one can be lost: the realm says it again on every new channel.
 */

async function freshBridge() {
	vi.resetModules();
	return await import('./portal-bridge.ts');
}

/** Hand the realm a port the way the portal host does, and record what it posts there. */
function handshake(): Array<Record<string, unknown>> {
	const channel = new MessageChannel();
	const sent: Array<Record<string, unknown>> = [];
	channel.port1.onmessage = (event) => sent.push(event.data);
	channel.port1.start?.();
	window.dispatchEvent(new MessageEvent('message', { data: { type: 'bridge:init', version: '1' }, ports: [channel.port2] }));
	return sent;
}

const delivered = () => new Promise((resolve) => setTimeout(resolve, 0));
const readies = (sent: Array<Record<string, unknown>>) => sent.filter((msg) => msg.type === 'ui:ready').length;

beforeEach(() => sessionStorage.setItem('realms:portal-embed', '1'));
afterEach(() => sessionStorage.clear());

describe('ui:ready', () => {
	it('is said again on a channel the portal opens after the realm was ready', async () => {
		const bridge = await freshBridge();
		const dispose = bridge.initPortalBridge();
		const first = handshake();
		expect(bridge.portalUiReady()).toBe(true);
		const second = handshake();
		await delivered();
		dispose();
		expect(readies(first)).toBe(1);
		expect(readies(second)).toBe(1);
	});

	it('is not said before the realm is ready', async () => {
		const bridge = await freshBridge();
		const dispose = bridge.initPortalBridge();
		const sent = handshake();
		await delivered();
		dispose();
		expect(readies(sent)).toBe(0);
	});

	it('said before there is a channel, it goes on the first one', async () => {
		const bridge = await freshBridge();
		const dispose = bridge.initPortalBridge();
		expect(bridge.portalUiReady()).toBe(false);
		const sent = handshake();
		await delivered();
		dispose();
		expect(readies(sent)).toBe(1);
	});
});
