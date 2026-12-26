import { beforeEach, describe, expect, it, vi } from 'vitest';

type Reply = { ok: boolean; error?: string; [key: string]: unknown };

const { ops, sharing, vetkeys } = vi.hoisted(() => ({
	ops: {} as Record<string, (args: Record<string, any>) => Reply>,
	sharing: {
		buildSharePlan: vi.fn(),
		getSharingRootPublicKey: vi.fn(),
		deriveMySharingVetKey: vi.fn(),
		decryptScopeData: vi.fn()
	},
	vetkeys: { decryptPrivateData: vi.fn() }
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
vi.mock('./vetkeys', () => vetkeys);

import {
	checkEncryption,
	openStoredPrivateData,
	readyToSave,
	saveBlocked,
	saveEncryptedPrivateData,
	type StoredPrivateData
} from './privateData';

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

describe('openStoredPrivateData', () => {
	const read = async (name: string) => ops[name]({});
	const stored = (private_data: string) => (ops.me = () => ({ ok: true, user: {}, private_data }));

	it('keeps data it could not read apart from empty data', async () => {
		ops.me = () => ({ ok: false, error: 'IC0503' });
		expect(await openStoredPrivateData(backend, OWNER, read)).toMatchObject({ stored: null, opened: false });
		ops.me = () => {
			throw new Error('network down');
		};
		expect(await openStoredPrivateData(backend, OWNER, read)).toMatchObject({ stored: null, opened: false });
		stored('');
		expect(await openStoredPrivateData(backend, OWNER, read)).toEqual({ stored: '', opened: true, encrypted: false, data: {} });
	});

	it('opens data with the scope key, then the older key, then as plain JSON', async () => {
		stored('enc:v=2:iv=00:d=11');
		sharing.decryptScopeData.mockResolvedValueOnce({ email: 'a@b.c' });
		expect(await openStoredPrivateData(backend, OWNER, read)).toEqual({
			stored: 'enc:v=2:iv=00:d=11',
			opened: true,
			encrypted: true,
			data: { email: 'a@b.c' }
		});
		sharing.decryptScopeData.mockResolvedValueOnce(null);
		vetkeys.decryptPrivateData.mockResolvedValueOnce({ phone: '1' });
		expect(await openStoredPrivateData(backend, OWNER, read)).toMatchObject({ opened: true, data: { phone: '1' } });
		stored('{"locale":"es"}');
		sharing.decryptScopeData.mockResolvedValueOnce(null);
		vetkeys.decryptPrivateData.mockResolvedValueOnce(null);
		expect(await openStoredPrivateData(backend, OWNER, read)).toEqual({
			stored: '{"locale":"es"}',
			opened: true,
			encrypted: false,
			data: { locale: 'es' }
		});
	});

	it('does not open ciphertext that no key opens right now, and shows no empty form for it', async () => {
		stored('enc:v=2:iv=00:d=11');
		sharing.decryptScopeData.mockResolvedValueOnce(null);
		vetkeys.decryptPrivateData.mockRejectedValueOnce(new Error('you derived 30 keys today: try again tomorrow'));
		expect(await openStoredPrivateData(backend, OWNER, read)).toEqual({
			stored: 'enc:v=2:iv=00:d=11',
			opened: false,
			encrypted: false,
			data: {}
		});
	});
});

describe('saveBlocked', () => {
	it('saves nothing over data that is not known', () => {
		expect(saveBlocked({ stored: null, opened: false })).toBe('not_known');
		expect(saveBlocked({ stored: null, opened: false }, true)).toBe('not_known');
	});

	it('saves nothing over data it could not open, unless the member chose to replace it', () => {
		expect(saveBlocked({ stored: 'enc:v=2:iv=00:d=11', opened: false })).toBe('not_opened');
		expect(saveBlocked({ stored: 'enc:v=2:iv=00:d=11', opened: false }, true)).toBeNull();
	});

	it('saves over data it opened, or over none', () => {
		expect(saveBlocked({ stored: 'enc:v=2:iv=00:d=11', opened: true })).toBeNull();
		expect(saveBlocked({ stored: '', opened: true })).toBeNull();
	});
});

describe('readyToSave', () => {
	const unread: StoredPrivateData = { stored: null, opened: false, encrypted: false, data: {} };
	const locked: StoredPrivateData = { stored: 'enc:v=2:iv=00:d=11', opened: false, encrypted: false, data: {} };
	const empty: StoredPrivateData = { stored: '', opened: true, encrypted: false, data: {} };

	it('reads the stored data again before saving over data that was not known, and saves nothing if it still cannot', async () => {
		const readAgain = vi.fn(async () => unread);
		expect(await readyToSave(unread, readAgain)).toMatchObject({ ready: false, why: 'not_known' });
		expect(readAgain).toHaveBeenCalledOnce();
		expect(writes).toEqual([]);
	});

	it('shows the data the realm holds before anything is saved over it', async () => {
		const held: StoredPrivateData = { stored: 'enc:v=2:iv=00:d=11', opened: true, encrypted: true, data: { email: 'a@b.c' } };
		expect(await readyToSave(unread, async () => held)).toEqual({ ready: false, why: 'loaded', current: held });
		expect(await readyToSave(unread, async () => locked)).toMatchObject({ ready: false, why: 'not_opened' });
		expect(await readyToSave(unread, async () => empty)).toEqual({ ready: true, current: empty });
	});

	it('saves nothing over data it could not open, until the member confirms replacing it', async () => {
		const readAgain = vi.fn(async () => empty);
		expect(await readyToSave(locked, readAgain)).toMatchObject({ ready: false, why: 'not_opened' });
		expect(await readyToSave(locked, readAgain, true)).toEqual({ ready: true, current: locked });
		expect(readAgain).not.toHaveBeenCalled();
	});
});
