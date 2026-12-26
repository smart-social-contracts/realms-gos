// What films the release journey, tested on pages of its own: no network, no canister, no JOURNEY_JSON.
import { generateKeyPairSync, type KeyObject } from 'node:crypto';
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { DelegationChain, Ed25519KeyIdentity } from '@icp-sdk/core/identity';
import { Secp256k1KeyIdentity } from '@icp-sdk/core/identity/secp256k1';
import { buildSync } from 'esbuild';
import { signIn } from '../gaas/portal';
import { Film, type Scene } from './recording';
import { loadKey, loadTarget, missing, type Key, type Target } from './target';

const PORTAL = 'http://localhost:4999';
const CODE = 'ABCD-1234';

const serve = (page: Page, body: string) =>
	page.route(`${PORTAL}/**`, (route) => route.fulfill({ contentType: 'text/html', body }));

const filmed = (out: string): Scene[] =>
	JSON.parse(readFileSync(join(out, 'journey.json'), 'utf8')).scenes;

const target = (out: string, more: Partial<Target> = {}): Target => ({
	out,
	network_url: '',
	invitation_code: CODE,
	...more
});

test('keys are read from every kind of file, and anything else is refused', async () => {
	const file = (text: string) => {
		const path = test.info().outputPath('key');
		writeFileSync(path, text);
		return path;
	};
	const principal = async (text: string) => (await loadKey(file(text))).getPrincipal().toText();
	const pem = (key: KeyObject, type: 'pkcs8' | 'sec1' = 'pkcs8') =>
		key.export({ format: 'pem', type }) as string;
	const secret = (key: KeyObject) => Buffer.from(key.export({ format: 'jwk' }).d!, 'base64url');

	const ed = generateKeyPairSync('ed25519').privateKey;
	const edPrincipal = Ed25519KeyIdentity.generate(secret(ed)).getPrincipal().toText();
	expect(await principal(pem(ed))).toBe(edPrincipal);
	expect(await principal(secret(ed).toString('hex'))).toBe(edPrincipal);

	const k1 = generateKeyPairSync('ec', { namedCurve: 'secp256k1' }).privateKey;
	const k1Principal = Secp256k1KeyIdentity.fromSecretKey(secret(k1)).getPrincipal().toText();
	expect(await principal(pem(k1))).toBe(k1Principal);
	expect(await principal(pem(k1, 'sec1'))).toBe(k1Principal);

	const phrase = `${'abandon '.repeat(11)}about`;
	const phrased = Secp256k1KeyIdentity.fromSeedPhrase(phrase).getPrincipal().toText();
	expect(await principal(`${phrase}\n`)).toBe(phrased);

	const p384 = generateKeyPairSync('ec', { namedCurve: 'P-384' }).privateKey;
	await expect(principal(pem(p384))).rejects.toThrow('holds no key this reads');
});

async function sessionOf(account: Ed25519KeyIdentity, minutes: number): Promise<Key> {
	const { privateKey, publicKey } = generateKeyPairSync('ec', { namedCurve: 'P-256' });
	const der = publicKey.export({ type: 'spki', format: 'der' });
	const until = new Date(Date.now() + minutes * 60_000);
	const signed = await DelegationChain.create(account, { toDer: () => der } as never, until);
	const chain = JSON.parse(JSON.stringify(signed.toJSON()));
	for (const { delegation } of chain.delegations) delegation.targets = null;
	const paths = { session: 'session.pem', delegation: 'chain.json' };
	const key = test.info().outputPath(paths.session);
	const delegation = test.info().outputPath(paths.delegation);
	writeFileSync(key, privateKey.export({ format: 'pem', type: 'pkcs8' }));
	writeFileSync(delegation, JSON.stringify(chain));
	return { session: key, delegation };
}

test('the target names what it lacks', () => {
	expect(() => loadTarget('')).toThrow('JOURNEY_JSON');
	const path = test.info().outputPath('target.json');
	const given = { network_url: 'N', mint: false, upgraded: { yes: 0, no: 1 } };
	writeFileSync(path, JSON.stringify(given));
	const t = loadTarget(path);
	expect(t.out).toBe('test-results/release');
	const inputs = [
		'network_url',
		'upgraded.yes',
		'upgraded.balance',
		'payer_key|mint',
		'network_url|mint'
	];
	expect(missing(t, inputs)).toEqual(['upgraded.balance', 'payer_key|mint']);
	expect(missing({ ...t, mint: true, upgraded: undefined }, inputs)).toEqual([
		'upgraded.yes',
		'upgraded.balance'
	]);
});

test('a portal finds the session signIn stores, with either library', async ({ page }) => {
	const contents = `import { AuthClient } from '@icp-sdk/auth/client';
		const client = new AuthClient();
		client.ready().then(async () => {
			const identity = await client.getIdentity();
			document.title = client.isAuthenticated() + ' ' + identity.getPrincipal().toText();
		});`;
	const { outputFiles } = buildSync({
		stdin: { contents, resolveDir: process.cwd() },
		bundle: true,
		format: 'esm',
		write: false
	});
	await serve(page, `<body><script type="module">${outputFiles[0].text}</script></body>`);
	const user = Ed25519KeyIdentity.generate();
	const signedInAs = `true ${user.getPrincipal().toText()}`;
	await signIn(page, PORTAL, await loadKey(await sessionOf(user, 30)));
	await page.goto(PORTAL);
	await expect(page).toHaveTitle(signedInAs);
	const state = await page.evaluate(() => localStorage.getItem('ic-session-state')!);
	const left = Number(state.split('|')[1]) / 1e6 - Date.now();
	expect(left, 'the session ends when the account said').toBeLessThanOrEqual(30 * 60_000);

	await signIn(page, PORTAL, user);
	await page.goto(PORTAL);
	await expect(page).toHaveTitle(signedInAs);

	const old = await page.evaluate(
		() =>
			new Promise<string[]>((resolve) => {
				const open = indexedDB.open('auth-client-db', 1);
				open.onsuccess = () => {
					const store = open.result.transaction('ic-keyval').objectStore('ic-keyval');
					const [key, chain] = [store.get('identity'), store.get('delegation')];
					chain.onsuccess = () => resolve([key.result, chain.result]);
				};
			})
	);
	const session = Ed25519KeyIdentity.fromJSON(old[0]).getPublicKey().toDer();
	const [{ delegation }] = JSON.parse(old[1]).delegations;
	expect(delegation.pubkey).toBe(Buffer.from(session).toString('hex'));
});

test('codes and email addresses are covered wherever a page shows them', async ({ browser }) => {
	let shots = 0;
	const shot = async (code: string, email: string) => {
		const out = test.info().outputPath(`film${++shots}`);
		const film = new Film(browser, target(out), ['Masks']);
		film.hide(code);
		let picture = '';
		await film.scene('Masks', { needs: [] }, () =>
			film.visit(async (page) => {
				await serve(
					page,
					`<style>* { font: 20px monospace }</style>
					<p>Your code is ${code}.</p><input><p id="late"></p><b>syntropia@1.3.1</b>`
				);
				await page.goto(PORTAL);
				await page.locator('input').fill(code);
				await page.locator('#late').evaluate((p, text) => (p.textContent = text), email);
				await page.mouse.click(600, 600);
				picture = (await page.screenshot({ caret: 'hide' })).toString('base64');
			})
		);
		expect(film.scenes[0].status, film.scenes[0].reason).toBe('pass');
		return picture;
	};
	const covered = await shot('WXYZ-1111', 'someone@example.org');
	expect(await shot('QRST-2222', 'another@example.com')).toBe(covered);
	expect(await shot('QRST-2222', 'nobody at all, here')).not.toBe(covered);
});

test('each scene ends as passed, failed or not run, and says why', async ({ browser }) => {
	const out = test.info().outputPath('film');
	const names = ['Good', 'Bad', 'Soft', 'Stuck', 'Late', 'Blank', 'Lacking', 'Dependent', 'Never'];
	const film = new Film(browser, target(out), names);
	const reason = 'the run stopped before this scene';
	expect(filmed(out)[0]).toEqual({ name: 'Good', status: 'not run', reason, spans: [] });

	const free = { needs: [] };
	await film.scene('Good', free, () =>
		film.visit(async (page, say) => {
			await page.setContent('<h1>One</h1>');
			await say('First');
			await page.waitForTimeout(7_000);
			await say('Second');
		})
	);
	await film.scene('Bad', free, () =>
		film.visit(async (page, say) => {
			await say('Fine');
			await say('Broken');
			expect(filmed(out)[1].reason).toBe('the run stopped during this scene');
			throw new Error(`\u001b[31mno\u001b[39m ${CODE}\n  for me@example.org`);
		})
	);
	await film.scene('Soft', free, async () => {
		const message =
			'Error: it did not answer\n\n\u001b[2mexpect(\u001b[22mlocator).toBeVisible() failed';
		test.info().errors.push({ message });
	});
	test.info().errors.pop();
	await film.scene('Stuck', free, () =>
		film.visit(async (page, say) => {
			await say('Press it');
			await page.locator('button').click({ timeout: 100 });
		})
	);
	await film.scene('Late', free, () => film.visit((page) => page.waitForTimeout(60_000), 0.02));
	await film.scene('Blank', free, () => Promise.reject('refused'));
	await film.scene('Lacking', { needs: ['founder_key', 'out'] }, () => Promise.reject());
	await film.scene('Dependent', { needs: [], after: ['Good', 'Bad'] }, () => Promise.reject());

	const [good, bad, soft, stuck, late, blank, lacking, dependent, never] = filmed(out);
	expect(good.status).toBe('pass');
	expect(good.reason).toBeUndefined();
	expect(Date.parse(good.ended!)).toBeGreaterThan(Date.parse(good.started!));
	expect(good.spans.map((s) => s.text)).toEqual(['First', 'First', 'Second']);
	const [read, wait] = good.spans;
	expect(read).toMatchObject({ video: 'recordings/01-good.webm', speed: 1 });
	expect(read.to - read.from).toBeCloseTo(3, 1);
	expect(wait.from).toBe(read.to);
	expect((wait.to - wait.from) / wait.speed).toBeCloseTo(5, 1);
	expect(existsSync(join(out, wait.video))).toBe(true);

	expect(bad).toMatchObject({ status: 'fail', reason: 'no ••• for •••' });
	const red = bad.spans.filter((s) => s.failed);
	expect(new Set(red.map((s) => s.text))).toEqual(new Set(['Broken']));
	expect(red.at(-1)!.to - red.at(-1)!.from).toBeCloseTo(3, 1);
	expect(soft).toMatchObject({ status: 'fail', reason: 'it did not answer', spans: [] });
	expect(stuck.reason).toBe('this step did not finish: Press it');
	expect(stuck.error).toContain('Timeout 100ms exceeded');
	expect(late).toMatchObject({ status: 'fail', reason: 'it took more than 0.02 minutes' });
	expect(late.spans).toMatchObject([{ text: 'Late', failed: true }]);
	expect(blank).toMatchObject({ status: 'fail', reason: 'refused' });
	expect(lacking).toMatchObject({ status: 'not run', reason: 'not given: founder_key' });
	expect(dependent.reason).toBe('it needs "Bad", which did not pass');
	expect(never.reason).toBe(reason);
});

test('a sitting films the scenes chosen, in a folder of its own', async ({ browser }) => {
	const order = ['Portal: in', 'Realm: made', 'Realm: used', 'Vote'];
	const sitting = (out: string, more: Partial<Target>) =>
		new Film(browser, target(test.info().outputPath(out), more), order);
	const scenes = ['Realm: used', 'Vote'];
	const film = sitting('second', { scenes });
	expect(film.scenes.map((s) => s.name)).toEqual(scenes);
	const kept = JSON.parse(readFileSync(test.info().outputPath('second/journey.json'), 'utf8'));
	expect(kept.order).toEqual(order);

	let runs = 0;
	const run = async () => void runs++;
	await film.scene('Portal: in', { needs: [] }, run);
	const after = ['Realm: made'];
	await film.scene('Realm: used', { needs: [], after, instead: ['realm_url'] }, run);
	expect(film.scenes[0]).toMatchObject({ status: 'not run', reason: 'not given: realm_url' });
	await film.scene('Vote', { needs: [], after, instead: ['invitation_code'] }, run);
	expect(film.scenes[1].status).toBe('pass');
	expect(runs).toBe(1);

	expect(() => sitting('second', { scenes })).toThrow('already holds a take');
	expect(() => sitting('third', { scenes: ['Votes'] })).toThrow('no scene is called Votes');
	expect(sitting('fourth', { scenes: ['Realm'] }).scenes).toHaveLength(2);
});
