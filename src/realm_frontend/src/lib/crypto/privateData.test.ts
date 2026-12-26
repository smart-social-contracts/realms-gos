import { beforeEach, describe, expect, it, vi } from 'vitest';

type Reply = { ok: boolean; error?: string; [key: string]: unknown };

const { ops, sharing } = vi.hoisted(() => ({
	ops: {} as Record<string, (args: Record<string, any>) => Reply>,
	sharing: {
		buildSharePlan: vi.fn(),
		getSharingRootPublicKey: vi.fn(),
		deriveMySharingVetKey: vi.fn()
	}
}));

vi.mock('$lib/canisters', () => ({ quarterBackend: {}, quarterBackendStore: { subscribe: () => () => {} } }));
vi.mock('$lib/stores/auth', async () => {
	const { writable } = await import('svelte/store');
	return { principal: writable('') };
});
vi.mock('$lib/realm', () => {
	const call = async (name: string, args: Record<string, any> = {}) => ops[name](args);
	return {
		read: call,
		run: call,
		quarter: { read: call, run: call },
		must: async (reply: Promise<Reply>) => {
			const out = await reply;
			if (!out.ok) throw new Error(out.error);
			return out;
		}
	};
});
vi.mock('./sharing', async (original) => ({ ...(await original<typeof import('./sharing')>()), ...sharing }));

import { checkEncryption, saveEncryptedPrivateData } from './privateData';

const OWNER = 'owner-principal';
const backend = {};
const writes: string[] = [];
const run = async (name: string, args: Record<string, any>) => ops[name](args);

beforeEach(() => {
	for (const key of Object.keys(ops)) delete ops[key];
	writes.length = 0;
	vi.clearAllMocks();
	sharing.buildSharePlan.mockResolvedValue({
		ciphertext: 'enc:v=3:new',
		wrappedDeks: { [OWNER]: 'w-owner', bob: 'w-bob' }
	});
	ops.private_data_update = ({ private_data }) => {
		writes.push(private_data);
		return { ok: true };
	};
	ops.crypto_grant = ({ keys }) => ({ ok: true, granted: Object.keys(keys) });
	ops.crypto_revoke = ({ principals }) => ({ ok: true, revoked: principals });
});

describe('checkEncryption', () => {
	it('never allows a plaintext save on a realm with vetKeys, whatever stops the derivation', async () => {
		sharing.getSharingRootPublicKey.mockResolvedValue({});
		sharing.deriveMySharingVetKey.mockRejectedValue(new Error('you derived 30 keys today: try again tomorrow'));
		expect(await checkEncryption(backend, OWNER)).toEqual({
			available: false,
			plaintextAllowed: false,
			reason: 'you derived 30 keys today: try again tomorrow'
		});
	});

	it('does not take a passing error for a realm without vetKeys', async () => {
		sharing.getSharingRootPublicKey.mockRejectedValue(new Error('the realm is low on cycles'));
		expect(await checkEncryption(backend, OWNER)).toMatchObject({ available: false, plaintextAllowed: false });
	});

	it('allows it only when the IC does not know the realm\'s key', async () => {
		sharing.getSharingRootPublicKey.mockRejectedValue(
			new Error('Requested unknown or disabled threshold key: vetkd:Bls12_381_G2:key_1')
		);
		expect(await checkEncryption(backend, OWNER)).toMatchObject({ available: false, plaintextAllowed: true });
	});

	it('is available when the member\'s key derives', async () => {
		sharing.getSharingRootPublicKey.mockResolvedValue({});
		sharing.deriveMySharingVetKey.mockResolvedValue({});
		expect(await checkEncryption(backend, OWNER)).toEqual({ available: true });
	});
});

describe('saveEncryptedPrivateData', () => {
	const opts = { owner: OWNER, recipients: ['bob'], data: { email: 'a@b.c' }, previous: 'enc:v=3:old', holders: ['bob', 'carol'] };

	it('writes the ciphertext, then grants the key and takes it from those left out', async () => {
		const revoked: string[][] = [];
		ops.crypto_revoke = ({ principals }) => {
			revoked.push(principals);
			return { ok: true };
		};
		const out = await saveEncryptedPrivateData(backend, run, opts);
		expect(out).toEqual({ status: 'saved', stored: 'enc:v=3:new', holders: ['bob'] });
		expect(writes).toEqual(['enc:v=3:new']);
		expect(revoked).toEqual([['carol']]);
	});

	it('writes the earlier data back when the grant fails, and says nothing was saved', async () => {
		ops.crypto_grant = () => ({ ok: false, error: 'the realm is low on cycles' });
		const out = await saveEncryptedPrivateData(backend, run, opts);
		expect(out).toEqual({ status: 'not_saved', stored: 'enc:v=3:old', reason: 'the realm is low on cycles' });
		expect(writes).toEqual(['enc:v=3:new', 'enc:v=3:old']);
	});

	it('says the data cannot be opened when the earlier data cannot be written back either', async () => {
		ops.crypto_grant = () => ({ ok: false, error: 'busy' });
		let n = 0;
		ops.private_data_update = () => ({ ok: n++ === 0 });
		const out = await saveEncryptedPrivateData(backend, run, opts);
		expect(out).toMatchObject({ status: 'unreadable', reason: 'busy' });
	});

	it('reports a failed revoke as failed, with who still holds the key', async () => {
		ops.crypto_revoke = () => ({ ok: false, error: 'busy' });
		const out = await saveEncryptedPrivateData(backend, run, opts);
		expect(out).toEqual({
			status: 'revoke_failed',
			stored: 'enc:v=3:new',
			holders: ['bob', 'carol'],
			notRevoked: ['carol'],
			reason: 'busy'
		});
	});

	it('writes nothing when the write is refused', async () => {
		ops.private_data_update = () => ({ ok: false, error: 'refused' });
		const out = await saveEncryptedPrivateData(backend, run, opts);
		expect(out).toEqual({ status: 'not_saved', stored: 'enc:v=3:old', reason: 'refused' });
	});
});
