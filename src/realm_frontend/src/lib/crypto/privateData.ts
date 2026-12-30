/**
 * Saving a member's private data under their sharing key. On a realm with
 * vetKeys the data is never saved in the clear: a key that cannot be derived
 * right now (the daily limits of api/crypto.py, the realm's cycles, a passing
 * error) is a reason to try again, not to save it unencrypted. Nor is anything
 * saved over private data the page could not read, or could not open.
 */
import {
	buildSharePlan,
	decryptScopeData,
	deriveMySharingVetKey,
	getSharingRootPublicKey,
	grantScopeData,
	RevokeFailed,
	userScope
} from './sharing';
import { decryptPrivateData } from './vetkeys';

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
type Read = (operation: string, args?: Record<string, unknown>) => Promise<{ ok: boolean; [key: string]: any }>;

/**
 * The member's private data as the page read it. ``stored`` is the text the realm holds, null when it could not be
 * read; ``opened`` whether the page could open it (empty, plain JSON, or decrypted), and then ``data`` holds its
 * fields; ``encrypted`` whether it was opened with the member's key.
 */
export interface StoredPrivateData {
	stored: string | null;
	opened: boolean;
	encrypted: boolean;
	data: Record<string, string>;
}

function plainObject(text: string): Record<string, string> | null {
	try {
		const value = JSON.parse(text);
		return value && typeof value === 'object' && !Array.isArray(value) ? value : null;
	} catch {
		return null;
	}
}

/**
 * Read the member's private data (``read('me')``) and open it: with the data key of their scope, else with their own
 * vetKey (the older way), else as plain JSON. Ciphertext that neither key opens now (the daily limits, low cycles, a
 * passing error) is not opened: it is kept apart from empty data.
 */
export async function openStoredPrivateData(backend: unknown, owner: string, read: Read): Promise<StoredPrivateData> {
	const unread: StoredPrivateData = { stored: null, opened: false, encrypted: false, data: {} };
	let stored: string;
	try {
		const me = await read('me');
		if (!me.ok) return unread;
		stored = me.private_data || '';
	} catch (e) {
		console.warn('Reading private data failed:', e);
		return unread;
	}
	if (!stored) return { stored, opened: true, encrypted: false, data: {} };
	const scoped = await decryptScopeData<Record<string, string>>(backend, userScope(owner), owner, stored).catch(
		() => null
	);
	if (scoped && typeof scoped === 'object') return { stored, opened: true, encrypted: true, data: scoped };
	const legacy = await decryptPrivateData(backend, stored).catch((e) => {
		console.warn('Legacy vetKeys decryption failed:', e);
		return null;
	});
	if (legacy && typeof legacy === 'object') return { stored, opened: true, encrypted: true, data: legacy };
	const plain = plainObject(stored);
	return plain ? { stored, opened: true, encrypted: false, data: plain } : { stored, opened: false, encrypted: false, data: {} };
}

/**
 * Why a save must not go ahead now: the stored data is not known (``not_known``), or the page could not open it
 * (``not_opened``), so a save would write over data the member has not seen. null when it may. ``replace`` is the
 * member's confirmed choice to replace data that cannot be opened.
 */
export function saveBlocked(
	current: Pick<StoredPrivateData, 'stored' | 'opened'>,
	replace = false
): 'not_known' | 'not_opened' | null {
	if (current.stored === null) return 'not_known';
	if (!current.opened && !replace) return 'not_opened';
	return null;
}

export type SaveReadiness =
	| { ready: true; current: StoredPrivateData }
	| { ready: false; why: 'not_known' | 'not_opened' | 'loaded'; current: StoredPrivateData };

/**
 * Whether a save may go ahead over ``current``. Data that was not known is read again first (``readAgain``): when it
 * still cannot be read, nothing is saved; when the realm holds data the form did not show, it is shown first
 * (``loaded``) rather than saved over. ``current`` in the answer is the state the page shows from now on.
 */
export async function readyToSave(
	current: StoredPrivateData,
	readAgain: () => Promise<StoredPrivateData>,
	replace = false
): Promise<SaveReadiness> {
	if (current.stored === null) {
		const fresh = await readAgain();
		if (fresh.stored === null) return { ready: false, why: 'not_known', current: fresh };
		if (fresh.stored !== '') return { ready: false, why: fresh.opened ? 'loaded' : 'not_opened', current: fresh };
		current = fresh;
	}
	const blocked = saveBlocked(current, replace);
	return blocked ? { ready: false, why: blocked, current } : { ready: true, current };
}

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
