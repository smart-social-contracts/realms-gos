// @vitest-environment jsdom
import { DelegationChain, Ed25519KeyIdentity, Ed25519PublicKey } from '@icp-sdk/core/identity';
import { Principal } from '@icp-sdk/core/principal';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { frameInPortal, sendBridgeInit } from './test-stubs/portal-frame';

/** The portal's end: what the realm sent, and a way to answer with a delegation. */
let sent: any[];
let hostPort: MessagePort;
let dispose: () => void;
let bridge: typeof import('./portal-bridge');
const visitor = Ed25519KeyIdentity.generate();
const CAPITAL = 'rrkah-fqaaa-aaaaa-aaaaq-cai';
const Q1 = 'ryjl3-tyaaa-aaaaa-aaaba-cai';
const Q2 = 'r7inp-6aaaa-aaaaa-aaabq-cai';

const settle = () => new Promise((r) => setTimeout(r, 20));
const requests = () => sent.filter((m) => m.type === 'auth:request-delegation').map((m) => m.payload);

async function deliver(quarters?: { ready: string[]; done: boolean }, sessionKey = requests()[0].sessionPublicKeyDer) {
	const chain = await DelegationChain.create(
		visitor,
		Ed25519PublicKey.fromDer(new Uint8Array(sessionKey) as any),
		new Date(Date.now() + 3_600_000),
		{ targets: [CAPITAL, ...(quarters?.ready ?? [])].map((id) => Principal.fromText(id)) }
	);
	hostPort.postMessage({
		type: 'auth:delegation',
		payload: { delegation: chain.toJSON(), backendCanisterId: CAPITAL, expiresAt: Date.now() + 3_600_000, ...(quarters ? { quarters } : {}) }
	});
	await settle();
}

/** A promise's value now, or 'pending'. */
const now = (p: Promise<unknown>) => Promise.race([p, settle().then(() => 'pending')]);

beforeEach(async () => {
	vi.resetModules();
	sessionStorage.clear();
	localStorage.clear();
	window.history.replaceState({}, '', '/?portal=1');
	sent = [];
	bridge = await import('./portal-bridge');
	frameInPortal();
	dispose = bridge.initPortalBridge();
	const channel = new MessageChannel();
	hostPort = channel.port1 as unknown as MessagePort;
	hostPort.onmessage = (event) => sent.push(event.data);
	sendBridgeInit(channel.port2 as any);
	await settle();
});
afterEach(() => {
	dispose();
	hostPort.close();
});

describe('the session the portal hands over in stages', () => {
	it('asks for it in stages, with the remembered quarter first', async () => {
		expect(requests()[0]).toMatchObject({ staged: true, quarter: '', interactive: false });
		localStorage.setItem('home_quarter', JSON.stringify([['someone', Q1]]));
		bridge.requestSilentAuthProbe();
		await settle();
		expect(requests().at(-1)).toMatchObject({ staged: true, quarter: Q1 });
	});

	it('a quarter is covered once the portal says so', async () => {
		await deliver({ ready: [Q1], done: false });
		expect(await now(bridge.whenPortalCovers(CAPITAL))).toBe(true);
		expect(await now(bridge.whenPortalCovers(Q1))).toBe(true);
		const second = bridge.whenPortalCovers(Q2);
		expect(await now(second)).toBe('pending');
		await deliver({ ready: [Q1, Q2], done: false });
		expect(await now(second)).toBe(true);
	});

	it('a quarter the portal could not verify is refused when it is through', async () => {
		await deliver({ ready: [], done: false });
		const refused = bridge.whenPortalCovers(Q2);
		await deliver({ ready: [Q1], done: true });
		expect(await now(refused)).toBe(false);
		expect(await now(bridge.whenPortalCovers(Q2))).toBe(false);
	});

	it('naming a quarter asks the portal again and waits for its new word', async () => {
		await deliver({ ready: [Q1], done: true });
		const before = requests().length;
		bridge.requestQuarterFirst(Q1);
		await settle();
		expect(requests()).toHaveLength(before);
		bridge.requestQuarterFirst(Q2);
		const named = bridge.whenPortalCovers(Q2);
		expect(await now(named)).toBe('pending');
		expect(requests().at(-1).quarter).toBe(Q2);
		await deliver({ ready: [Q1, Q2], done: true });
		expect(await now(named)).toBe(true);
	});

	it('an older portal sends one delegation for everything, so nothing is waited for', async () => {
		await deliver();
		expect(await now(bridge.whenPortalCovers(Q2))).toBe(true);
		const before = requests().length;
		bridge.requestQuarterFirst(Q2);
		await settle();
		expect(requests()).toHaveLength(before);
	});

	it('gives up after a while when the portal goes silent', async () => {
		await deliver({ ready: [], done: false });
		expect(await bridge.whenPortalCovers(Q2, 30)).toBe(false);
	});

	it('ignores a delegation for another document’s key', async () => {
		const other = Array.from(new Uint8Array(Ed25519KeyIdentity.generate().getPublicKey().toDer()));
		await deliver({ ready: [Q1], done: true }, other);
		expect(bridge.getPortalDelegationIdentity()).toBeNull();
		await deliver({ ready: [Q1], done: true });
		expect(bridge.getPortalDelegationIdentity()?.getPrincipal().toText()).toBe(visitor.getPrincipal().toText());
	});

	it('announces the session without handing out its identity', async () => {
		const announced = vi.fn();
		window.addEventListener('portal:auth', announced);
		await deliver({ ready: [Q1], done: true });
		window.removeEventListener('portal:auth', announced);
		const detail = (announced.mock.calls[0][0] as CustomEvent).detail;
		expect(detail).not.toHaveProperty('identity');
		const held = bridge.getPortalDelegationIdentity();
		expect(held).not.toBeNull();
		expect(Object.values(detail)).not.toContain(held);
	});

	it('announces the session once, not on every wider delegation', async () => {
		const announced = vi.fn();
		window.addEventListener('portal:auth', announced);
		await deliver({ ready: [], done: false });
		await deliver({ ready: [Q1], done: false });
		await deliver({ ready: [Q1, Q2], done: true });
		window.removeEventListener('portal:auth', announced);
		expect(announced).toHaveBeenCalledOnce();
	});
});
