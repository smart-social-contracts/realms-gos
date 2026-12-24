// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { frameInPortal, sendBridgeInit } from './test-stubs/portal-frame';
import { DelegationChain, Ed25519KeyIdentity, Ed25519PublicKey } from '@icp-sdk/core/identity';

/**
 * Under @icp-sdk/auth v11 the portal's own delegation lasts five minutes, and the one it hands an embedded realm
 * extends it, so the portal pushes a renewed one before it lapses. Actors are built once, with the identity of the
 * first `portal:auth`: that same identity must sign with the renewed delegation, or every actor stops working five
 * minutes after the realm opened.
 */

/** A fresh module instance: portal-bridge keeps the port and the identity in module state. */
async function freshBridge() {
	vi.resetModules();
	frameInPortal();
	return await import('./portal-bridge.ts');
}

/** Messages are delivered on a macrotask in jsdom. */
const delivered = () => new Promise((resolve) => setTimeout(resolve, 0));

/** The portal's side: hand over a port, then answer the realm's delegation requests as `visitor`. */
async function portal(bridge: () => Awaited<ReturnType<typeof freshBridge>>) {
	const channel = new MessageChannel();
	const sent: Array<Record<string, any>> = [];
	channel.port1.onmessage = (event) => sent.push(event.data);
	channel.port1.start?.();
	sendBridgeInit(channel.port2);
	let ask: Record<string, any> | undefined;
	for (let tick = 0; tick < 50 && !ask; tick++) {
		await delivered();
		ask = sent.find((msg) => msg.type === 'auth:request-delegation');
	}
	if (!ask) throw new Error('the realm did not ask for a delegation');
	const sessionKey = Ed25519PublicKey.fromDer(new Uint8Array(ask.payload.sessionPublicKeyDer));
	return {
		async deliver(visitor: Ed25519KeyIdentity, minutes: number) {
			const expiration = new Date(Date.now() + minutes * 60_000);
			const chain = await DelegationChain.create(visitor, sessionKey, expiration);
			channel.port1.postMessage({
				type: 'auth:delegation',
				payload: { delegation: chain.toJSON(), backendCanisterId: 'realm', expiresAt: expiration.getTime() }
			});
			// Until the realm holds this chain: one macrotask is not always enough under a parallel run.
			const expected = JSON.stringify(chain.toJSON());
			for (let tick = 0; tick < 50; tick++) {
				await delivered();
				const held = bridge().getPortalDelegationIdentity();
				if (held && JSON.stringify(held.getDelegation().toJSON()) === expected) break;
			}
			return chain;
		},
		async logout() {
			channel.port1.postMessage({ type: 'auth:logout' });
			for (let tick = 0; tick < 50 && bridge().getPortalDelegationIdentity(); tick++) await delivered();
		}
	};
}

/** What an actor's agent sends: the delegation the identity signs with. */
async function signsWith(identity: { transformRequest: (r: any) => Promise<any> }) {
	const out = await identity.transformRequest({
		endpoint: 'call',
		request: {},
		body: { method_name: 'whoami', arg: new Uint8Array([]) }
	});
	return out.body.sender_delegation;
}

let auths: Event[] = [];
const onAuth = (event: Event) => auths.push(event);

beforeEach(() => {
	sessionStorage.setItem('realms:portal-embed', '1');
	auths = [];
	window.addEventListener('portal:auth', onAuth);
});

afterEach(() => {
	window.removeEventListener('portal:auth', onAuth);
	sessionStorage.clear();
});

describe('a renewed portal delegation', () => {
	it('is what the identity actors already hold signs with', async () => {
		const bridge = await freshBridge();
		const dispose = bridge.initPortalBridge();
		const host = await portal(() => bridge);
		const visitor = Ed25519KeyIdentity.generate();

		const first = await host.deliver(visitor, 5);
		const held = bridge.getPortalDelegationIdentity();
		expect(held).not.toBeNull();
		expect(await signsWith(held!)).toEqual(first.delegations);

		const renewed = await host.deliver(visitor, 10);
		dispose();

		expect(await signsWith(held!)).toEqual(renewed.delegations);
		expect(held!.getDelegation()).toBe(bridge.getPortalDelegationIdentity()!.getDelegation());
		expect(held!.getPrincipal().toText()).toBe(visitor.getPrincipal().toText());
		expect(auths).toHaveLength(1);
	});

	it('for another principal is refused until the member signs out, then is a new identity, announced again', async () => {
		const bridge = await freshBridge();
		const dispose = bridge.initPortalBridge();
		const host = await portal(() => bridge);
		const visitor = Ed25519KeyIdentity.generate();
		const other = Ed25519KeyIdentity.generate();

		const ignored = vi.fn();
		window.addEventListener('portal:other-account', ignored);
		await host.deliver(visitor, 5);
		const before = bridge.getPortalDelegationIdentity();
		await host.deliver(other, 5);
		window.removeEventListener('portal:other-account', ignored);
		expect(ignored).toHaveBeenCalledTimes(1);
		expect(bridge.getPortalDelegationIdentity()).toBe(before);
		expect(before!.getPrincipal().toText()).toBe(visitor.getPrincipal().toText());
		expect(auths).toHaveLength(1);

		await host.logout();
		await host.deliver(other, 5);
		dispose();

		const after = bridge.getPortalDelegationIdentity();
		expect(after).not.toBe(before);
		expect(after!.getPrincipal().toText()).toBe(other.getPrincipal().toText());
		expect(auths).toHaveLength(2);
	});

	it('for another principal, once the first session ran out, is a new sign-in', async () => {
		const bridge = await freshBridge();
		const dispose = bridge.initPortalBridge();
		const host = await portal(() => bridge);
		const other = Ed25519KeyIdentity.generate();

		await host.deliver(Ed25519KeyIdentity.generate(), -1);
		const before = bridge.getPortalDelegationIdentity();
		await host.deliver(other, 5);
		dispose();

		const after = bridge.getPortalDelegationIdentity();
		expect(after).not.toBe(before);
		expect(after!.getPrincipal().toText()).toBe(other.getPrincipal().toText());
		expect(auths).toHaveLength(2);
	});
});
