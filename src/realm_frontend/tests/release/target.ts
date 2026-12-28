// What a release journey runs against: the JSON file JOURNEY_JSON names. docs/development/testing.md explains its fields.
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

/** A key file, or an account's session: a throwaway key's file and the chain `icp identity delegation sign` printed. */
export type Key = string | { session: string; delegation: string };

export interface Target {
	out: string;
	scenes?: string[];
	network_url: string;
	portal_url?: string;
	marketplace_url?: string;
	token_ledger?: string;
	versions?: { url: string; version: string }[];
	founder_key?: Key;
	member_key?: Key;
	invitation_code?: string;
	realm_name?: string;
	codex?: string;
	realm_version?: string;
	realm_url?: string;
	payer_key?: Key;
	amount?: number;
	mint?: boolean;
	assistant?: boolean;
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

const REHEARSAL = /^(127\.0\.0\.1|(.+\.)?(localhost|staging\.gos\.earth|staging\.realmsgos\.org))$/;
const GATEWAYS = ['icp-api.io', 'icp0.io', 'ic0.app'];

function address(field: string, given?: string): string | undefined {
	if (!given) return given;
	const host = URL.canParse(given) ? new URL(given).hostname : '';
	if (!REHEARSAL.test(host) && !(field === 'network_url' && GATEWAYS.includes(host)))
		throw new Error(`${field} is not an address on staging or on this computer`);
	return given.replace(/\/+$/, '');
}

export function loadTarget(path = process.env.JOURNEY_JSON): Target {
	let target: Target;
	try {
		target = {
			out: 'test-results/release',
			codex: 'agora',
			...JSON.parse(readFileSync(path ?? '', 'utf8'))
		};
	} catch {
		throw new Error('JOURNEY_JSON does not name a JSON file that can be read');
	}
	for (const field of ['network_url', 'portal_url', 'marketplace_url', 'realm_url'] as const)
		if (target[field]) target[field] = address(field, target[field])!;
	if (target.upgraded) target.upgraded.url = address('upgraded.url', target.upgraded.url);
	for (const { url } of target.versions ?? []) address('versions.url', url);
	if (target.payer_key && !(target.founder_key && target.member_key))
		throw new Error(
			'payer_key needs founder_key and member_key: a key made for the sitting is lost, with its money'
		);
	return target;
}

/** Where a sitting films: "staging" only when every address it was given is there. */
export function placeOf(t: Target): 'staging' | 'local' {
	const pages = [t.portal_url, t.marketplace_url, t.realm_url, t.upgraded?.url];
	const given = [t.network_url, ...pages, ...(t.versions ?? []).map((v) => v.url)].filter(Boolean);
	const local = given.some((url) =>
		/^(127\.0\.0\.1|(.+\.)?localhost)$/.test(new URL(url!).hostname)
	);
	return local || !given.length ? 'local' : 'staging';
}

/** Finds `version` in a page's text and no other version around it: rc1 is not rc10, 1.2.0 is not 1.2.0-rc3. */
export function exactly(version: string): RegExp {
	const plain = version.replace(/^v(?=\d)/, '').replace(/[^\w]/g, '\\$&');
	const commit = /^[0-9a-f]{7,40}$/.test(version);
	return commit
		? new RegExp(`(?<![\\w.-])${plain}[0-9a-f]*(?![\\w-])`)
		: new RegExp(`(?<![\\w.-])v?${plain}(?![\\w+-]|\\.\\w)`);
}

export function missing(target: Target, inputs: string[]): string[] {
	const given = (path: string) => {
		const value = path.split('.').reduce<unknown>((at, key) => (at as never)?.[key], target);
		return value !== undefined && value !== false && String(value) !== '';
	};
	return inputs.filter((input) => !input.split('|').some(given));
}

/** The token whose ledger is `ledger`, among those a realm's treasury keeps: money sent on another ledger is lost to it. */
export function tokenOn<T extends { ledger?: string }>(tokens: T[], ledger?: string): T {
	const token = tokens.find((t) => t.ledger && t.ledger === ledger);
	if (!token) throw new Error('token_ledger is not the ledger the realm keeps its money on');
	return token;
}

export async function loadKey(key: Key, field: string): Promise<SignIdentity> {
	try {
		return await (typeof key === 'string' ? readKey(key) : readSession(key));
	} catch {
		throw new Error(`${field} does not name a key this can read`);
	}
}

async function readSession(key: Exclude<Key, string>): Promise<SignIdentity> {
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
	throw new Error('no key');
}
