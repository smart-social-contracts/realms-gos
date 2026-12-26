// What a release journey is run against: one JSON file, named by JOURNEY_JSON. Keys are given as paths to files.
import { readFileSync } from 'node:fs';
import type { SignIdentity } from '@icp-sdk/core/agent';
import { Ed25519KeyIdentity } from '@icp-sdk/core/identity';
import { Secp256k1KeyIdentity } from '@icp-sdk/core/identity/secp256k1';

export interface Target {
	/** Where the results and the recordings go. */
	out: string;
	network_url: string;
	portal_url?: string;
	marketplace_url?: string;
	token_ledger?: string;
	/** Pages that name the version they run; each is opened and has to name this one. */
	versions?: { url: string; version: string }[];
	founder_key?: string;
	member_key?: string;
	invitation_code?: string;
	realm_name?: string;
	codex?: string;
	/** Who pays the new realm's treasury; or `mint`, on a ledger in test mode. */
	payer_key?: string;
	mint?: boolean;
	/** A realm this release upgraded, with what it held before. `url` is its address in the portal. */
	upgraded?: {
		url?: string;
		key?: string;
		version?: string;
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

/** The key in `path`: a PEM file (Ed25519 or secp256k1), an Ed25519 seed in hex, or a seed phrase. */
export function loadKey(path: string): SignIdentity {
	const text = readFileSync(path, 'utf8').trim();
	if (/^[0-9a-f]{64}$/i.test(text)) return Ed25519KeyIdentity.generate(Buffer.from(text, 'hex'));
	if (!text.startsWith('-----')) return Secp256k1KeyIdentity.fromSeedPhrase(text.split(/\s+/));
	const pem = /-----BEGIN [A-Z ]*PRIVATE KEY-----([^-]+)/.exec(text)?.[1] ?? '';
	const der = Buffer.from(pem, 'base64').toString('hex');
	const seed = /04220420([0-9a-f]{64})/.exec(der)?.[1];
	if (seed) return Ed25519KeyIdentity.generate(Buffer.from(seed, 'hex'));
	const secret = der.includes('2b8104000a') && /0201010420([0-9a-f]{64})/.exec(der)?.[1];
	if (secret) return Secp256k1KeyIdentity.fromSecretKey(Buffer.from(secret, 'hex'));
	throw new Error(`${path} holds no Ed25519 or secp256k1 key`);
}
