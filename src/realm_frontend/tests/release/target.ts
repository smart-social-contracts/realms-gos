// What a release journey is run against: one JSON file, named by JOURNEY_JSON. Keys are given as paths to files.
import { createPublicKey } from 'node:crypto';
import { readFileSync } from 'node:fs';
import type { SignIdentity } from '@icp-sdk/core/agent';
import {
	DelegationChain,
	DelegationIdentity,
	ECDSAKeyIdentity,
	Ed25519KeyIdentity
} from '@icp-sdk/core/identity';
import { Secp256k1KeyIdentity } from '@icp-sdk/core/identity/secp256k1';

/**
 * A key file, or a session of an account whose key stays where it is: a throwaway key's file, and the chain
 * `icp identity delegation sign --key-pem <its public key> --identity <account>` prints.
 */
export type Key = string | { session: string; delegation: string };

export interface Target {
	/** A new folder for the results and the recordings of this sitting. */
	out: string;
	/** The scenes to film, by the words before the colon in their names; all of them when left out. */
	scenes?: string[];
	network_url: string;
	portal_url?: string;
	marketplace_url?: string;
	token_ledger?: string;
	/** Pages that name the version they run; each is opened and has to name this one. */
	versions?: { url: string; version: string }[];
	/** The new realm's founder and second member: people made for this sitting unless given. */
	founder_key?: Key;
	member_key?: Key;
	invitation_code?: string;
	realm_name?: string;
	codex?: string;
	/** The Realms GOS version under test: the new realm and the upgraded one have to run it. */
	realm_version?: string;
	/** The address in the portal of the realm an earlier sitting made, to film more scenes in it with the same two keys. */
	realm_url?: string;
	/** Who pays the new realm's treasury; or `mint`, on a ledger in test mode. */
	payer_key?: Key;
	mint?: boolean;
	/** A realm this release upgraded, with what it held before. `url` is its address in the portal. */
	upgraded?: {
		url?: string;
		key?: Key;
		members?: number;
		proposal?: string;
		yes?: number;
		no?: number;
		balance?: string;
	};
	browser_args?: string[];
}

export const loadTarget = (path = process.env.JOURNEY_JSON): Target => {
	if (!path) throw new Error('JOURNEY_JSON names the JSON file that says what to run against');
	return { out: 'test-results/release', ...JSON.parse(readFileSync(path, 'utf8')) };
};

/** Those of `inputs` ("a", "a.b", or "a|b" for either) that `target` does not give. */
export function missing(target: Target, inputs: string[]): string[] {
	const given = (path: string) => {
		const value = path.split('.').reduce<unknown>((at, key) => (at as never)?.[key], target);
		return value !== undefined && value !== '' && value !== false;
	};
	return inputs.filter((input) => !input.split('|').some(given));
}

/** Who `key` signs for. A key file is a PEM (Ed25519, secp256k1 or P-256), an Ed25519 seed in hex, or a seed phrase. */
export async function loadKey(key: Key): Promise<SignIdentity> {
	if (typeof key === 'string') return readKey(key);
	const { publicKey, delegations } = JSON.parse(readFileSync(key.delegation, 'utf8'));
	for (const { delegation } of delegations) delegation.targets ??= undefined;
	const chain = DelegationChain.fromJSON({ publicKey, delegations });
	return DelegationIdentity.fromDelegation(await readKey(key.session), chain);
}

async function readKey(path: string): Promise<SignIdentity> {
	const text = readFileSync(path, 'utf8').trim();
	if (/^[0-9a-f]{64}$/i.test(text)) return Ed25519KeyIdentity.generate(Buffer.from(text, 'hex'));
	if (!text.startsWith('-----')) return Secp256k1KeyIdentity.fromSeedPhrase(text.split(/\s+/));
	const pem = /-----BEGIN [A-Z ]*PRIVATE KEY-----([^-]+)/.exec(text)?.[1] ?? '';
	const bytes = Buffer.from(pem, 'base64');
	const der = bytes.toString('hex');
	const seed = /04220420([0-9a-f]{64})/.exec(der)?.[1];
	if (seed) return Ed25519KeyIdentity.generate(Buffer.from(seed, 'hex'));
	const secret = der.includes('2b8104000a') && /0201010420([0-9a-f]{64})/.exec(der)?.[1];
	if (secret) return Secp256k1KeyIdentity.fromSecretKey(Buffer.from(secret, 'hex'));
	if (der.includes('2a8648ce3d030107')) {
		const p256 = { name: 'ECDSA', namedCurve: 'P-256' };
		const spki = createPublicKey(text).export({ type: 'spki', format: 'der' });
		const privateKey = await crypto.subtle.importKey('pkcs8', bytes, p256, false, ['sign']);
		const publicKey = await crypto.subtle.importKey('spki', spki, p256, true, ['verify']);
		return ECDSAKeyIdentity.fromKeyPair({ privateKey, publicKey });
	}
	throw new Error(`${path} holds no key this reads`);
}
