/**
 * A member's email address (realms-gos#893), encrypted in the browser with vetKeys IBE under the public key of the
 * canister that keeps the member (``crypto_public_key`` on their home quarter). The realm keeps two ciphertexts and
 * never the address:
 *
 * - ``for_senders``, for the identity ``email-senders:<epoch>``, whose vetKey the realm hands only to its Email
 *   senders (``email_sender_key``): they mail the member;
 * - ``own_copy``, for the member's own principal, so that Settings can show the address again.
 *
 * The plaintext is the address as UTF-8, with no framing: the sending program decrypts it the same way.
 */
import {
	DerivedPublicKey,
	IbeCiphertext,
	IbeIdentity,
	IbeSeed,
	type VetKey
} from '@dfinity/vetkeys';
import { bytesToHex, hexToBytes, identityBytesFor } from './sharing';

/** The longest address mail can be sent to (RFC 5321 path limit). */
export const ADDRESS_MAX = 254;

const ADDRESS = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** ``text`` as an address the realm can take: trimmed and lower-cased, or null when it is not one. */
export function normalizeAddress(text: string): string | null {
	const address = text.trim().toLowerCase();
	return address.length <= ADDRESS_MAX && ADDRESS.test(address) ? address : null;
}

/** The IBE identity the Email senders of ``epoch`` hold the key of. */
export function sendersIdentity(epoch: number): Uint8Array {
	return new TextEncoder().encode(`email-senders:${epoch}`);
}

function encryptFor(dpk: DerivedPublicKey, identity: Uint8Array, text: string): string {
	const message = new TextEncoder().encode(text);
	return bytesToHex(
		IbeCiphertext.encrypt(
			dpk,
			IbeIdentity.fromBytes(identity),
			message,
			IbeSeed.random()
		).serialize()
	);
}

/** The two ciphertexts ``email_set`` takes for ``address``. */
export function encryptAddress(
	dpk: DerivedPublicKey,
	epoch: number,
	myPrincipal: string,
	address: string
) {
	return {
		for_senders: encryptFor(dpk, sendersIdentity(epoch), address),
		own_copy: encryptFor(dpk, identityBytesFor(myPrincipal), address)
	};
}

/** The address in ``ciphertext`` (hex), opened with the vetKey of the identity it was encrypted for. */
export function openAddress(vetKey: VetKey, ciphertext: string): string {
	return new TextDecoder().decode(
		IbeCiphertext.deserialize(hexToBytes(ciphertext)).decrypt(vetKey)
	);
}
