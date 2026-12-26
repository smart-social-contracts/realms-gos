/**
 * Saving a member's private data under their sharing key. On a realm with
 * vetKeys the data is never saved in the clear: a key that cannot be derived
 * right now (the daily limits of api/crypto.py, the realm's cycles, a passing
 * error) is a reason to try again, not to save it unencrypted.
 */
import {
	buildSharePlan,
	deriveMySharingVetKey,
	getSharingRootPublicKey,
	grantScopeData,
	RevokeFailed,
	userScope
} from './sharing';

/** The IC's answer when the realm asks for a vetKD key it does not have: such a realm has no vetKeys. */
const NO_VETKEYS = /unknown (or disabled )?threshold key/i;

function messageOf(e: unknown): string {
	return e instanceof Error ? e.message : String(e);
}

export type EncryptionCheck =
	| { available: true }
	| { available: false; plaintextAllowed: boolean; reason: string };

/**
 * Whether the member's private data can be encrypted now. The realm has vetKeys when its vetKD public key answers;
 * then a failure to derive the member's key never allows a plaintext save. Only a realm whose key the IC does not
 * know may keep private data unencrypted.
 */
export async function checkEncryption(backend: unknown, owner: string): Promise<EncryptionCheck> {
	let rootDpk;
	try {
		rootDpk = await getSharingRootPublicKey(backend);
	} catch (e) {
		const reason = messageOf(e);
		return { available: false, plaintextAllowed: NO_VETKEYS.test(reason), reason };
	}
	try {
		await deriveMySharingVetKey(backend, owner, rootDpk);
		return { available: true };
	} catch (e) {
		return { available: false, plaintextAllowed: false, reason: messageOf(e) };
	}
}

type Run = (operation: string, args: Record<string, unknown>) => Promise<{ ok: boolean; error?: string }>;

/** What a save did. ``stored`` is the private data the realm now holds; ``holders`` who hold its key, the owner aside. */
export type SaveOutcome =
	| { status: 'saved'; stored: string; holders: string[] }
	| { status: 'revoke_failed'; stored: string; holders: string[]; notRevoked: string[]; reason: string }
	| { status: 'not_saved'; stored: string; reason: string }
	| { status: 'unreadable'; stored: string; reason: string };

/**
 * Encrypt ``data`` with a fresh key, write it, then give the key to the owner and ``recipients`` and take it from the
 * other ``holders``. The key is granted after the write, as a grant replaces the envelopes the stored data is opened
 * with; if the grant fails, the private data stored before (``previous``) is written back, which the envelopes still
 * open, so nothing changed. ``run`` is the realm's run.
 */
export async function saveEncryptedPrivateData(
	backend: unknown,
	run: Run,
	opts: { owner: string; recipients: string[]; data: unknown; previous: string; holders: string[] }
): Promise<SaveOutcome> {
	const { owner, recipients, data, previous, holders } = opts;
	const plan = await buildSharePlan(backend, [owner, ...recipients], data);
	const written = await run('private_data_update', { private_data: plan.ciphertext });
	if (!written.ok) return { status: 'not_saved', stored: previous, reason: written.error ?? '' };
	try {
		const granted = await grantScopeData(backend, userScope(owner), plan.wrappedDeks, {
			previousRecipients: holders,
			keep: [owner]
		});
		return { status: 'saved', stored: plan.ciphertext, holders: granted.filter((p) => p !== owner) };
	} catch (e) {
		if (e instanceof RevokeFailed) {
			const still = [...e.granted, ...e.notRevoked].filter((p) => p !== owner);
			return {
				status: 'revoke_failed',
				stored: plan.ciphertext,
				holders: still,
				notRevoked: e.notRevoked,
				reason: e.message
			};
		}
		const reason = messageOf(e);
		const restored = await run('private_data_update', { private_data: previous }).catch(() => ({ ok: false }));
		return restored.ok
			? { status: 'not_saved', stored: previous, reason }
			: { status: 'unreadable', stored: plan.ciphertext, reason };
	}
}
