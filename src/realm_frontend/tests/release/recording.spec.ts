// What films the release journey, tested on pages of its own: no network, no canister, no JOURNEY_JSON.
import { spawnSync } from 'node:child_process';
import { generateKeyPairSync, type KeyObject } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { expect, test, type Page } from '@playwright/test';
import { DelegationChain, Ed25519KeyIdentity } from '@icp-sdk/core/identity';
import { Secp256k1KeyIdentity } from '@icp-sdk/core/identity/secp256k1';
import { buildSync } from 'esbuild';
import { backendOf, findInMarketplace, realmIn, signIn } from '../gaas/portal';
import { Film, onScreen, type Scene } from './recording';
import {
	exactly,
	loadKey,
	loadTarget,
	missing,
	placeOf,
	tokenOn,
	type Key,
	type Target
} from './target';

const PORTAL = 'http://localhost:4999';
const CODE = 'ABCD-1234';
const HTML = 'text/html; charset=utf-8';

test.describe.configure({ timeout: 180_000 });

const serve = (page: Page, body: string) =>
	page.route(`${PORTAL}/**`, (route) => route.fulfill({ contentType: HTML, body }));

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
	const read = (text: string) => loadKey(file(text), 'member_key');
	const principal = async (text: string) => (await read(text)).getPrincipal().toText();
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
	const refused = 'member_key does not name a key this can read';
	const seed = 'a1b2c3d4'.repeat(8);
	for (const text of [pem(p384), `${seed}00`, 'legal winner thank yellow', '{"a": 1}'])
		expect((await read(text).catch((e) => e)).message).toBe(refused);
	const secretly = { session: file(seed), delegation: file(seed) };
	for (const key of [secretly, test.info().outputPath('no such file')])
		expect((await loadKey(key, 'member_key').catch((e) => e)).message).toBe(refused);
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
	const unreadable = 'JOURNEY_JSON does not name a JSON file that can be read';
	expect(() => loadTarget('')).toThrow(unreadable);
	const path = test.info().outputPath('target.json');
	const load = (given: object | string) => {
		writeFileSync(path, typeof given === 'string' ? given : JSON.stringify(given));
		return loadTarget(path);
	};
	expect(() => load(`{"invitation_code": ${CODE}}`)).toThrow(new RegExp(`^${unreadable}$`));
	const network_url = 'http://localhost:4943';
	const t = load({ network_url, versions: [], mint: false, upgraded: { yes: 0, no: 1 } });
	expect(t.out).toBe('test-results/release');
	expect(missing(t, ['versions'])).toEqual(['versions']);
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

	const staging = {
		network_url: 'https://icp-api.io',
		portal_url: 'https://staging.gos.earth/',
		marketplace_url: 'https://staging.realmsgos.org',
		realm_url: 'http://abc.localhost:4943/',
		upgraded: { url: 'https://staging.gos.earth/r/old/' },
		versions: [{ url: 'https://mcp.staging.gos.earth/version', version: '1' }]
	};
	expect(load(staging)).toMatchObject({
		portal_url: 'https://staging.gos.earth',
		realm_url: 'http://abc.localhost:4943',
		upgraded: { url: 'https://staging.gos.earth/r/old' }
	});
	const production = 'https://gos.earth';
	const elsewhere = [
		{ portal_url: production },
		{ network_url: 'https://staging.gos.earth@gos.earth' },
		{ marketplace_url: 'https://icp-api.io' },
		{ realm_url: 'https://notstaging.gos.earth' },
		{ upgraded: { url: 'not an address' } },
		{ versions: [{ url: `${production}/version`, version: '1' }] }
	];
	for (const field of elsewhere)
		expect(() => load({ ...staging, ...field })).toThrow(
			`${Object.keys(field)[0]}${'upgraded' in field || 'versions' in field ? '.url' : ''} is not an address on staging`
		);

	for (const people of [{}, { member_key: 'b' }, { founder_key: 'c' }])
		expect(() => load({ payer_key: 'a', ...people })).toThrow('needs founder_key and member_key');
	expect(load({ payer_key: 'a', member_key: 'b', founder_key: 'c' }).payer_key).toBe('a');

	const { realm_url: _, ...there } = staging;
	expect(placeOf(load(there))).toBe('staging');
	expect(placeOf(load(staging))).toBe('local');
	expect(placeOf(load({}))).toBe('local');
	const tokens = [{ ledger: '' }, { ledger: 'aaaaa-aa', fee: 7 }];
	expect(tokenOn(tokens, 'aaaaa-aa')).toBe(tokens[1]);
	for (const other of ['', undefined, 'bbbbb-bb'])
		expect(() => tokenOn(tokens, other)).toThrow('not the ledger the realm keeps its money on');
});

test('a version is found, and never inside another one', () => {
	const found: [string, string][] = [
		['v1.2.0-rc1', '{"version":"1.2.0-rc1"}'],
		['1.2.0', 'It runs v1.2.0.'],
		['abababa', `commit ${'ab'.repeat(20)}`]
	];
	for (const [version, text] of found) expect(text).toMatch(exactly(version));
	const other: [string, string][] = [
		['v1.2.0-rc1', 'v1.2.0-rc10'],
		['1.2.0', '1.2.0-rc3'],
		['1.2.0', '1.2.0.1'],
		['1.2.0', '11.2.0'],
		['1.2.0', '0.1.2.0'],
		['abababa', 'cdabababa']
	];
	for (const [version, text] of other) expect(text).not.toMatch(exactly(version));
});

test('a page is filmed once it can be read, and the marketplace once it has searched', async ({
	page
}) => {
	const frame = '<iframe class="realm-frame" src="/realm"></iframe>';
	const splash = '<div class="loading-overlay" style="position:absolute;inset:0"></div>';
	const uncover = `<script>setTimeout(() => document.querySelector('.loading-overlay').remove(), 1500)</script>`;
	const cards = `<input placeholder="Search extensions…"><script>
		const input = document.querySelector('input');
		input.onkeydown = (e) => { if (e.key !== 'Enter') return; history.replaceState({}, '', '?q=' + input.value);
			document.body.insertAdjacentHTML('beforeend', '<a class="card" href="/extensions/' + input.value + '">It</a>'); };
		</script>`;
	const pages: Record<string, string> = {
		'/portal': splash + frame + uncover,
		'/realm': '<head><script src="/canister_ids.js"></script></head><body><h1>Realm</h1></body>',
		'/extensions': cards,
		'/extensions/hello': '<h1>Hello</h1>',
		'/faded': `<div style="height:3000px"></div><div id="hero" style="opacity:0"><p>Welcome</p></div>
			<script>setTimeout(() => document.querySelector('#hero').style.opacity = 1, 1500)</script>`,
		'/redrawn': `<style>@keyframes slide { to { margin-left: 200px } } p { animation: slide 1s infinite alternate }</style>
			<div style="height:3000px"></div><div id="votes"><p>1 Yes</p></div>
			<script>setTimeout(() => document.querySelector('#votes').innerHTML = '<b>1 Yes</b>', 1500)</script>`
	};
	await page.route(`${PORTAL}/**`, async (route) => {
		const { pathname } = new URL(route.request().url());
		if (pathname !== '/canister_ids.js')
			return route.fulfill({ contentType: HTML, body: pages[pathname] });
		await page.waitForTimeout(500);
		const body = 'globalThis.__CANISTER_IDS = { realm_backend: "aaaaa-aa" }';
		return route.fulfill({ contentType: 'text/javascript', body });
	});
	await page.goto(`${PORTAL}/portal`, { waitUntil: 'commit' });
	expect(await backendOf(page.frameLocator('iframe.realm-frame'))).toBe('aaaaa-aa');
	const realm = await realmIn(page);
	expect(await page.locator('.loading-overlay').count()).toBe(0);
	await expect(realm.getByText('Realm')).toBeVisible();

	await page.goto(`${PORTAL}/extensions`);
	await findInMarketplace(page, 'hello');
	await expect(page.getByRole('heading', { name: 'Hello' })).toBeVisible();

	await page.goto(`${PORTAL}/faded`);
	const welcome = page.getByText('Welcome');
	await expect(welcome).toBeVisible();
	await onScreen(welcome, 'no welcome');
	await expect(page.locator('#hero')).toHaveCSS('opacity', '1');
	await expect(welcome).toBeInViewport();
	await expect(onScreen(page.locator('h6'), 'no h6', 100)).rejects.toThrow('no h6');

	await page.goto(`${PORTAL}/redrawn`);
	await onScreen(page.getByText('1 Yes'), 'no votes');
	await expect(page.locator('b')).toBeInViewport();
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
	await signIn(page, PORTAL, await loadKey(await sessionOf(user, 30), 'upgraded.key'));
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

async function secondsOf(page: Page, video: string): Promise<number> {
	await page.route(`${PORTAL}/video`, (route) => route.fulfill({ path: video }));
	await page.route(PORTAL, (route) => route.fulfill({ contentType: HTML, body: '<video>' }));
	await page.goto(PORTAL);
	return page.locator('video').evaluate(
		(player: HTMLVideoElement) =>
			new Promise<number>((resolve, reject) => {
				player.onerror = () => reject(new Error('no video'));
				player.ondurationchange = () =>
					Number.isFinite(player.duration) && resolve(player.duration);
				player.onloadedmetadata = () => (player.currentTime = 1e9);
				player.src = '/video';
			})
	);
}

test('each scene ends as passed, failed or not run, and says why', async ({ browser, page }) => {
	const out = test.info().outputPath('film');
	const names = [
		...['Good', 'Bad', 'Soft', 'Silent', 'Stuck', 'Late', 'Blank'],
		...['Lacking', 'Dependent', 'Never']
	];
	const versions = [{ url: PORTAL, version: 'v1' }];
	const film = new Film(browser, target(out, { versions, realm_version: 'v2' }), names);
	const kept = () => JSON.parse(readFileSync(join(out, 'journey.json'), 'utf8'));
	expect(kept()).toMatchObject({ place: 'local', seen: {}, order: names });
	expect(film.problems).toEqual(['no scene ran']);
	const reason = 'the run stopped before this scene';
	expect(filmed(out)[0]).toEqual({ name: 'Good', status: 'not run', reason, spans: [] });

	const free = { needs: [] };
	await film.scene('Good', free, () =>
		film.visit(async (page, say) => {
			await page.setContent(`<style>@keyframes turn { to { transform: rotate(1turn) } }
				i { display: block; width: 90px; height: 90px; background: linear-gradient(red, blue);
					animation: turn 1s linear infinite }</style><i></i><h1>One</h1>`);
			await page.waitForTimeout(2_000);
			film.saw('the realms', 'v2');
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
	await film.scene('Silent', free, () =>
		film.visit(async (page, say) => {
			await say('Look at it');
			await expect(page.locator('h1')).toBeVisible({ timeout: 100 });
		})
	);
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

	const [good, bad, soft, silent, stuck, late, blank, lacking, dependent, never] = filmed(out);
	expect(good.status).toBe('pass');
	expect(good.reason).toBeUndefined();
	expect(Date.parse(good.ended!)).toBeGreaterThan(Date.parse(good.started!));
	expect(good.spans.map((s) => s.text)).toEqual(['First', 'First', 'Second']);
	expect(good.spans.map((s) => Math.round(s.skipped ?? 0))).toEqual([2, 0, 0]);
	expect(kept().seen).toEqual({ 'the realms': 'v2' });
	const [read, wait] = good.spans;
	expect(read).toMatchObject({ video: 'recordings/01-good.webm', speed: 1 });
	expect(read.to - read.from).toBeCloseTo(3, 1);
	expect(wait.from).toBe(read.to);
	expect((wait.to - wait.from) / wait.speed).toBeCloseTo(5, 1);
	const lasts = await secondsOf(page, join(out, wait.video));
	expect(Math.abs(lasts - good.lengths![wait.video]), 'the clock and the recording').toBeLessThan(
		1
	);

	expect(bad).toMatchObject({ status: 'fail', reason: 'no ••• for •••' });
	const red = bad.spans.filter((s) => s.failed);
	expect(new Set(red.map((s) => s.text))).toEqual(new Set(['Broken']));
	expect(red.at(-1)!.to - red.at(-1)!.from).toBeCloseTo(3, 1);
	expect(soft).toMatchObject({ status: 'fail', reason: 'it did not answer', spans: [] });
	expect(silent.reason).toBe('a check failed at: Look at it');
	expect(stuck.reason).toBe('this step did not finish: Press it');
	expect(stuck.error).toContain('Timeout 100ms exceeded');
	expect(late).toMatchObject({ status: 'fail', reason: 'it took more than 0.02 minutes' });
	expect(late.spans).toMatchObject([{ text: 'Late', failed: true }]);
	expect(blank).toMatchObject({ status: 'fail', reason: 'refused' });
	expect(lacking).toMatchObject({ status: 'not run', reason: 'not given: founder_key' });
	expect(dependent.reason).toBe('it needs "Bad", which did not pass');
	expect(never.reason).toBe(reason);
	expect(film.problems).toHaveLength(6);
	expect(film.problems[0]).toBe('Bad: no ••• for •••');
});

test('a browser that dies fails its scene, and leaves the results', async ({ playwright }) => {
	const browser = await playwright.chromium.launch();
	const out = test.info().outputPath('film');
	const film = new Film(browser, target(out), ['One', 'Two']);
	await film.scene('One', { needs: [] }, () =>
		film.visit(async (page, say) => {
			await say('First');
			await browser.close();
			await say('Second');
		})
	);
	await film.scene('Two', { needs: [] }, () => film.visit((page) => page.waitForTimeout(1)));
	const [one, two] = filmed(out);
	expect(one).toMatchObject({ status: 'fail', reason: 'this step did not finish: Second' });
	expect(one.spans.at(-1)).toMatchObject({ text: 'Second', failed: true });
	expect(two.status).toBe('fail');
});

test('a sitting that breaks keeps its results, and no text of the pages', () => {
	const dir = test.info().outputPath('run');
	mkdirSync(dir);
	const file = (name: string, text: string) => {
		writeFileSync(join(dir, name), text);
		return join(dir, name);
	};
	const config = join(process.cwd(), 'playwright.release.config.ts');
	file(
		'playwright.config.ts',
		`import base from '${config}'; export default { ...base, testDir: '.', outputDir: 'kept' };`
	);
	file(
		'leak.spec.ts',
		`import { test } from '@playwright/test';
		test('leak', async ({ page }) => { await page.setContent('<p>${CODE}</p>'); throw new Error('stop'); });`
	);
	const seeds = { founder_key: '11'.repeat(32), member_key: '22'.repeat(32) };
	const [founder_key, member_key] = Object.entries(seeds).map(([name, seed]) => file(name, seed));
	const nowhere = 'http://localhost:1';
	const urls = { network_url: nowhere, portal_url: nowhere, realm_url: nowhere };
	const people = { founder_key, member_key };
	const realm = { realm_name: 'R', realm_version: 'v1', token_ledger: 'aaaaa-aa' };
	const given = { ...urls, ...people, ...realm };
	const versions = [{ url: nowhere, version: 'v1' }];
	const scenes = ['Second member', 'Voting'];
	const sitting = { ...given, versions, out: join(dir, 'film'), scenes };
	const { PLAYWRIGHT_NO_COPY_PROMPT: _, ...env } = process.env;
	const JOURNEY_JSON = file('target.json', JSON.stringify(sitting));
	const play = (args: string[], more = {}) =>
		spawnSync('npx', ['playwright', 'test', ...args], { env: { ...env, ...more } }).status;
	expect(play(['-c', dir])).toBe(1);
	expect(readdirSync(join(dir, 'kept'), { recursive: true }).join()).not.toContain('error-context');
	const journey = ['-c', config, '--output', join(dir, 'journey'), 'journey.spec.ts'];
	expect(play(journey, { JOURNEY_JSON })).toBe(1);
	const [served, join_, voting] = filmed(sitting.out);
	expect([served.name, served.status]).toEqual(['Versions: what is running', 'fail']);
	expect(join_.status).toBe('fail');
	expect(voting.reason).toContain('did not pass');
	const nameless = { ...sitting, versions: [], out: join(dir, 'nameless') };
	const other = file('nameless.json', JSON.stringify(nameless));
	expect(play(journey, { JOURNEY_JSON: other })).toBe(1);
	expect(existsSync(nameless.out)).toBe(false);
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
