// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { bls12_381 } from '@noble/curves/bls12-381';
import { augmentedHashToG1, DerivedPublicKey, VetKey } from '@dfinity/vetkeys';

/** The quarter's vetKD key, made locally (as in memberEmail.test.ts): its public key, and the vetKey of an identity. */
const key = vi.hoisted(() => ({
	sk: 0n,
	dpk: null as unknown,
	vetKey: (_: Uint8Array): unknown => null
}));
const realm = vi.hoisted(() => ({ read: vi.fn(), run: vi.fn() }));

vi.mock('$lib/canisters.js', async () => {
	const { writable } = await import('svelte/store');
	return { backend: {}, quarterBackend: {}, quarterBackendStore: writable(null) };
});
vi.mock('$lib/realm', () => {
	class RealmError extends Error {}
	return {
		quarter: realm,
		RealmError,
		must: async (reply: Promise<any>) => {
			const r = await reply;
			if (!r.ok) throw new RealmError(r.error);
			return r;
		}
	};
});
vi.mock('$lib/crypto/sharing', async (actual) => ({
	...(await actual<typeof import('$lib/crypto/sharing')>()),
	getSharingRootPublicKey: async () => key.dpk,
	deriveMySharingVetKey: async (_: unknown, principal: string) => {
		const { identityBytesFor } = await actual<typeof import('$lib/crypto/sharing')>();
		return { vetKey: key.vetKey(identityBytesFor(principal)) };
	}
}));
vi.mock('$lib/stores/bridge-modal', () => ({
	showBridgeAlert: vi.fn(),
	showBridgeNotice: vi.fn()
}));

import { bootI18n } from '$lib/i18n/boot';
import { encryptAddress, openAddress, sendersIdentity } from '$lib/crypto/memberEmail';
import { identityBytesFor } from '$lib/crypto/sharing';
import MemberEmail from './MemberEmail.svelte';

const ALICE = 'aaaaa-aa';
const SENDER = {
	principal: 'mail-sender-principal',
	name: 'Mail of the realm',
	since: 1_766_000_000
};
const asked = {
	epoch: 2,
	verified: false,
	enabled: true,
	bounced: false,
	code: 'asked',
	code_expires: 0,
	tries_left: 0
};

function newKey() {
	const bytes = crypto.getRandomValues(new Uint8Array(32));
	let sk = 0n;
	for (const b of bytes) sk = (sk << 8n) | BigInt(b);
	key.sk = (sk % (bls12_381.params.r - 1n)) + 1n;
	const dpk = new DerivedPublicKey(bls12_381.G2.ProjectivePoint.BASE.multiply(key.sk));
	key.dpk = dpk;
	key.vetKey = (identity: Uint8Array) =>
		new VetKey(augmentedHashToG1(dpk, identity).multiply(key.sk));
}

const status = (email: object | null, senders = [SENDER]) => ({
	ok: true,
	senders,
	epoch: 2,
	topics: ['*'],
	email
});
const addressInput = () => screen.getByLabelText('Email address') as HTMLInputElement;

beforeEach(() => {
	bootI18n();
	newKey();
	realm.read.mockReset();
	realm.run.mockReset();
});
afterEach(() => cleanup());

describe("the member's email address in Settings", () => {
	it('says that nobody could mail the member while the realm names no senders, and asks for no address', async () => {
		realm.read.mockResolvedValue(status(null, []));
		render(MemberEmail, { principal: ALICE });
		await screen.findByTestId('email-no-senders');
		expect(screen.queryByLabelText('Email address')).toBeNull();
	});

	it('names who can read the address, then seals what the member types for them and for the member alone', async () => {
		realm.read.mockResolvedValue(status(null));
		realm.run.mockResolvedValue({ ok: true, email: { ...asked, own_copy: 'ab' } });
		render(MemberEmail, { principal: ALICE });
		const readers = await screen.findByTestId('email-readers');
		expect(readers.textContent).toContain('Your address can be read by:');
		expect(readers.textContent).toContain(`Mail of the realm (${SENDER.principal}), since`);

		await fireEvent.input(addressInput(), { target: { value: '  Alice@Example.org ' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Send verification code' }));
		await screen.findByTestId('email-code-asked');

		const [op, args] = realm.run.mock.calls[0];
		expect(op).toBe('email_set');
		expect(args.epoch).toBe(2);
		expect(openAddress(key.vetKey(sendersIdentity(2)) as VetKey, args.for_senders)).toBe(
			'alice@example.org'
		);
		expect(openAddress(key.vetKey(identityBytesFor(ALICE)) as VetKey, args.own_copy)).toBe(
			'alice@example.org'
		);
		expect(JSON.stringify(args)).not.toContain('example.org');
	});

	it('shows the address again from the member’s own copy, and deletes it', async () => {
		const { own_copy } = encryptAddress(key.dpk as DerivedPublicKey, 2, ALICE, 'alice@example.org');
		realm.read.mockResolvedValue(status({ ...asked, own_copy, verified: true, code: '' }));
		realm.run.mockResolvedValue({ ok: true, email: null });
		render(MemberEmail, { principal: ALICE });
		await waitFor(() => expect(addressInput().value).toBe('alice@example.org'));
		expect(screen.getByText('Verified')).toBeTruthy();

		await fireEvent.click(screen.getByRole('button', { name: 'Delete my address' }));
		await waitFor(() => expect(addressInput().value).toBe(''));
		expect(realm.run).toHaveBeenCalledWith('email_delete');
	});

	it('takes the code the sender mailed', async () => {
		const { own_copy } = encryptAddress(key.dpk as DerivedPublicKey, 2, ALICE, 'alice@example.org');
		const sent = { ...asked, own_copy, code: 'sent', code_expires: 1_766_000_900, tries_left: 5 };
		realm.read.mockResolvedValue(status(sent));
		realm.run.mockResolvedValue({ ok: true, email: { ...sent, verified: true, code: '' } });
		render(MemberEmail, { principal: ALICE });
		const field = (await screen.findByLabelText('Verification code')) as HTMLInputElement;

		await fireEvent.input(field, { target: { value: ' 271828 ' } });
		await fireEvent.click(screen.getByRole('button', { name: 'Verify' }));
		await screen.findByText('Verified');
		expect(realm.run).toHaveBeenCalledWith('email_verify', { code: '271828' });
	});
});
