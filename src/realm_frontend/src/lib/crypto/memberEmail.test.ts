import { describe, it, expect, vi } from 'vitest';
import { bls12_381 } from '@noble/curves/bls12-381';
import { augmentedHashToG1, DerivedPublicKey, VetKey } from '@dfinity/vetkeys';

vi.mock('$lib/canisters', () => ({ quarterBackend: {} }));
vi.mock('$lib/realm', () => ({}));

import { encryptAddress, normalizeAddress, openAddress, sendersIdentity } from './memberEmail';
import { identityBytesFor } from './sharing';

/** A canister's vetKD key made locally: its public key, and the vetKey of any identity (as in sharing.test.ts). */
function canisterKey() {
	const bytes = crypto.getRandomValues(new Uint8Array(32));
	let sk = 0n;
	for (const b of bytes) sk = (sk << 8n) | BigInt(b);
	sk = (sk % (bls12_381.params.r - 1n)) + 1n;
	const dpk = new DerivedPublicKey(bls12_381.G2.ProjectivePoint.BASE.multiply(sk));
	const vetKey = (identity: Uint8Array) =>
		new VetKey(augmentedHashToG1(dpk, identity).multiply(sk));
	return { dpk, vetKey };
}

const ALICE = 'aaaaa-aa';

describe('a member email address', () => {
	it('opens for the senders of its epoch and for the member, and for nobody else', () => {
		const { dpk, vetKey } = canisterKey();
		const { for_senders, own_copy } = encryptAddress(dpk, 3, ALICE, 'alice@example.org');
		expect(for_senders).toMatch(/^[0-9a-f]+$/);
		expect(for_senders.length).toBeLessThan(2048); // the realm's CIPHERTEXT_MAX
		expect(openAddress(vetKey(sendersIdentity(3)), for_senders)).toBe('alice@example.org');
		expect(openAddress(vetKey(identityBytesFor(ALICE)), own_copy)).toBe('alice@example.org');
		expect(() => openAddress(vetKey(sendersIdentity(2)), for_senders)).toThrow();
		expect(() => openAddress(vetKey(identityBytesFor('bbbbb-bb')), own_copy)).toThrow();
	});

	it('fits the realm even at the longest address', () => {
		const { dpk } = canisterKey();
		const longest = `${'a'.repeat(64)}@${'b'.repeat(185)}.org`;
		expect(normalizeAddress(longest)).toBe(longest);
		expect(encryptAddress(dpk, 1, ALICE, longest).for_senders.length).toBeLessThanOrEqual(2048);
	});

	it('is the identity the realm derives the senders key for', () => {
		expect(new TextDecoder().decode(sendersIdentity(12))).toBe('email-senders:12');
	});

	it('is trimmed and lower-cased, and refused when it is no address', () => {
		expect(normalizeAddress('  Alice@Example.ORG ')).toBe('alice@example.org');
		for (const wrong of [
			'',
			'alice',
			'alice@example',
			'a b@example.org',
			'alice@example.org\r\nBcc: x@example.org',
			`${'a'.repeat(250)}@example.org`
		]) {
			expect(normalizeAddress(wrong)).toBeNull();
		}
	});
});
