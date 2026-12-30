import { describe, it, expect, vi, beforeEach } from 'vitest';

// The tab derives a member's vetKey once per canister and principal (sharing.ts ``derived``): each derivation costs
// the realm a vetKD call, and the realm derives a member's key only so many times a day.

const { ops, calls } = vi.hoisted(() => ({
	ops: {} as Record<string, (args: Record<string, any>) => unknown>,
	calls: [] as string[]
}));

vi.mock('$lib/stores/auth', async () => {
	const { writable } = await import('svelte/store');
	return { principal: writable('') };
});

vi.mock('$lib/canisters', async () => {
	const { writable } = await import('svelte/store');
	return { quarterBackend: { proxy: 'the active quarter' }, quarterBackendStore: writable(null) };
});

vi.mock('$lib/realm', () => {
	const call = async (name: string, args: Record<string, any> = {}) => {
		calls.push(name);
		return ops[name](args);
	};
	return {
		read: call,
		run: call,
		quarter: { read: call, run: call },
		must: async (reply: Promise<{ ok: boolean; error?: string }>) => {
			const out = await reply;
			if (!out.ok) throw new Error(out.error);
			return out;
		}
	};
});

// The management canister's encrypted key cannot be made here: the derived vetKey stands in for it.
vi.mock('@dfinity/vetkeys', async (original) => ({
	...((await original()) as object),
	EncryptedVetKey: { deserialize: () => ({ decryptAndVerify: () => ({ derived: true }) }) }
}));

import { deriveMySharingVetKey } from './sharing';
// @ts-ignore
import { principal } from '$lib/stores/auth';
// @ts-ignore
import { quarterBackend, quarterBackendStore } from '$lib/canisters';

const realm = {};
const rootKey = {} as any;
const derivations = () => calls.filter((name) => name === 'crypto_derive_key').length;

beforeEach(() => {
	calls.length = 0;
	ops.crypto_derive_key = () => ({ ok: true, encrypted_key: '00' });
	principal.set(''); // a change of the signed-in principal is what empties the tab's keys
	principal.set('alice');
	quarterBackendStore.set(null);
});

describe('deriveMySharingVetKey', () => {
	it('derives once per canister and principal in a tab', async () => {
		const first = await deriveMySharingVetKey(realm, 'alice', rootKey);
		const again = await deriveMySharingVetKey(realm, 'alice', rootKey);
		expect(again.vetKey).toBe(first.vetKey);
		expect(derivations()).toBe(1);
	});

	it('derives anew for another principal and for each quarter', async () => {
		await deriveMySharingVetKey(realm, 'alice', rootKey);
		await deriveMySharingVetKey(realm, 'bob', rootKey);
		quarterBackendStore.set({ quarter: 'north' });
		await deriveMySharingVetKey(quarterBackend, 'alice', rootKey);
		await deriveMySharingVetKey(quarterBackend, 'alice', rootKey);
		quarterBackendStore.set({ quarter: 'south' });
		await deriveMySharingVetKey(quarterBackend, 'alice', rootKey);
		expect(derivations()).toBe(4);
	});

	it('forgets every key when the signed-in principal changes, signing out included', async () => {
		await deriveMySharingVetKey(realm, 'alice', rootKey);
		principal.set('');
		principal.set('alice');
		await deriveMySharingVetKey(realm, 'alice', rootKey);
		expect(derivations()).toBe(2);
	});

	it('asks again after a derivation that failed', async () => {
		ops.crypto_derive_key = () => ({ ok: false, error: 'a member key is derived at most 30 times a day' });
		await expect(deriveMySharingVetKey(realm, 'alice', rootKey)).rejects.toThrow('30 times a day');
		ops.crypto_derive_key = () => ({ ok: true, encrypted_key: '00' });
		await deriveMySharingVetKey(realm, 'alice', rootKey);
		expect(derivations()).toBe(2);
	});
});
