// The GaaS portal as the gos.earth specs use it: signed in without Internet Identity, and a realm launched from it.
import { expect, type Page } from '@playwright/test';
import type { PublicKey, SignIdentity } from '@icp-sdk/core/agent';
import { DelegationChain, DelegationIdentity, Ed25519KeyIdentity } from '@icp-sdk/core/identity';
import { Principal } from '@icp-sdk/core/principal';

const SESSION_MS = 2 * 60 * 60 * 1000;
const INTERNET_IDENTITY = Principal.fromText('rdmx6-jaaaa-aaaaa-aaadq-cai');

/** In the page: two keys that cannot leave the browser, as @icp-sdk/auth makes them; returns their public halves. */
async function makeKeys() {
	const algorithm = { name: 'ECDSA', namedCurve: 'P-256' };
	const pair = () => crypto.subtle.generateKey(algorithm, false, ['sign', 'verify']);
	const keys = { session: await pair(), app: await pair() };
	Object.assign(window, { __sessionKeys: keys });
	const der = async (key: CryptoKey) => [
		...new Uint8Array(await crypto.subtle.exportKey('spki', key))
	];
	return { session: await der(keys.session.publicKey), app: await der(keys.app.publicKey) };
}

interface Stored {
	/** What each sign-in library reads from IndexedDB, by name. */
	slots: Record<string, unknown>;
	chains: { session: string; app: string };
	state: string;
}

/** In the page: keeps the session where the portal's sign-in library looks for it. */
function storeSession({ slots, chains, state }: Stored) {
	const { session, app } = (window as unknown as { __sessionKeys: Record<string, CryptoKeyPair> })
		.__sessionKeys;
	const records = {
		...slots,
		session: { keyPair: session, chain: chains.session },
		app: { keyPair: app, chain: chains.app }
	};
	localStorage.setItem('ic-session-state', state);
	return new Promise<void>((resolve, reject) => {
		const open = indexedDB.open('auth-client-db', 1);
		open.onupgradeneeded = () => open.result.createObjectStore('ic-keyval');
		open.onerror = () => reject(open.error);
		open.onsuccess = () => {
			const tx = open.result.transaction('ic-keyval', 'readwrite');
			for (const [slot, record] of Object.entries(records))
				tx.objectStore('ic-keyval').put(record, slot);
			tx.oncomplete = () => resolve();
			tx.onerror = () => reject(tx.error);
		};
	});
}

/**
 * Signs ``user`` in on the portal at ``portalUrl``, as Internet Identity would: their key delegates to the browser's
 * session keys (for a session of `user`, one more link of its chain). The session is kept for both libraries a portal may be built with: @dfinity/auth-client (`identity`,
 * `delegation`) and @icp-sdk/auth v11 (`session`, which may only call Internet Identity, `app`, and who is signed in).
 */
export async function signIn(page: Page, portalUrl: string, user: SignIdentity) {
	const previous = user instanceof DelegationIdentity ? user.getDelegation() : undefined;
	const ends = previous?.delegations.map((d) => Number(d.delegation.expiration / 1_000_000n)) ?? [];
	const until = new Date(Math.min(Date.now() + SESSION_MS, ...ends));
	const chain = async (der: Uint8Array, targets?: Principal[]) => {
		const key = { toDer: () => der } as PublicKey;
		const signed = await DelegationChain.create(user, key, until, { targets, previous });
		return JSON.stringify(signed.toJSON());
	};
	const session = Ed25519KeyIdentity.generate();
	await page.goto(portalUrl);
	const keys = await page.evaluate(makeKeys);
	await page.evaluate(storeSession, {
		slots: {
			identity: JSON.stringify(session.toJSON()),
			delegation: await chain(session.getPublicKey().toDer())
		},
		chains: {
			session: await chain(Uint8Array.from(keys.session), [INTERNET_IDENTITY]),
			app: await chain(Uint8Array.from(keys.app))
		},
		state: `${user.getPrincipal().toText()}|${until.getTime()}000000`
	});
}

/**
 * The portal's launch wizard for a realm called ``realmName``: platform, basics (the name), subnet, review & deploy.
 * Alpha has no payment step: the review shows the realm's price in credits and nothing to pay. (A registry in
 * can_test_mode, as on every local stack, launches without taking the credits, so the balance is not checked
 * here.) Returns the job id.
 */
export async function launchFromPortal(
	page: Page,
	portalUrl: string,
	realmName: string,
	snap: (page: Page, label: string) => Promise<void>
): Promise<string> {
	await page.goto(`${portalUrl}/deploy-gos`, { waitUntil: 'networkidle' });
	const next = page.getByRole('button', { name: 'Continue' });
	const name = page.locator('#name');
	// The first click can land before the wizard has hydrated: click until the next step shows.
	await expect(async () => {
		await next.click();
		await expect(name).toBeVisible({ timeout: 2_000 });
	}).toPass({ timeout: 60_000 });
	await name.fill(realmName);
	await snap(page, 'portal-basics');
	await next.click();
	await next.click();
	const launch = page.getByRole('button', { name: 'Launch realm' });
	// The credits load after the page: refresh them until the launch button shows.
	const refresh = page.getByRole('button', { name: 'Refresh' });
	await expect(async () => {
		if (await refresh.isVisible()) await refresh.click();
		await expect(launch).toBeVisible({ timeout: 3_000 });
	}).toPass({ timeout: 60_000 });
	await snap(page, 'portal-review');
	await expect(page.locator('.deploy-cost')).toHaveText(/Cost: \d+ credits/);
	await expect(page.getByText(/pay with card|stripe/i), 'Alpha has no payment step').toHaveCount(0);
	await launch.click();
	await page.waitForURL(/\/my-dashboard\/deployments\?job=/, { timeout: 120_000 });
	await snap(page, 'portal-deployment');
	return new URL(page.url()).searchParams.get('job')!;
}
