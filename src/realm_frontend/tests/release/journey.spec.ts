// The release rehearsal as a person sees it: the platform's own pages, filmed scene by scene for the release video.
// JOURNEY_JSON says what to run against (target.ts), a local stack or staging. scripts/release_video.py makes the video.
import { expect, test, type FrameLocator, type Locator, type Page } from '@playwright/test';
import type { SignIdentity } from '@icp-sdk/core/agent';
import { Ed25519KeyIdentity } from '@icp-sdk/core/identity';
import { launchFromPortal, signIn } from '../gaas/portal';
import type { ExtensionPage } from '../standalone/fixtures/extension';
import { balanceOf, mint, symbolOf, transfer } from '../standalone/fixtures/ledger';
import { expectDone } from '../standalone/fixtures/ops';
import { readOp, runOp, type StandaloneRealm } from '../standalone/fixtures/realm';
import { submitProposal, voteYes, type ProposalForm } from '../standalone/fixtures/voting';
import { LAUNCH_TIMEOUT, launchThroughWizard, passDemoNotice } from '../standalone/fixtures/wizard';
import { Film, type Say } from './recording';
import { loadKey, loadTarget, type Key } from './target';

const VERSIONS = 'Versions: what is running';
const PORTAL = 'Portal: sign in and invitation';
const NEW_REALM = 'New realm: set up and launch';
const JOIN = 'Second member: joins by invitation';
const VOTING = 'Voting: propose, vote, carry out';
const MARKETPLACE = 'Marketplace: find, install, use';
const UPGRADED = 'Upgraded realm: members and votes';
const UPGRADED_BALANCE = 'Upgraded realm: balance';
const MONEY = 'Money: a treasury payment';

/** What stands in for the scenes that make the realm, when an earlier sitting filmed them. */
const REALM_MADE = ['realm_url', 'realm_name', 'founder_key', 'member_key', 'token_ledger'];

const SLOW = { timeout: 120_000 };
const FUND = 'ROOT';
const PAID_IN = 2_000_000n;
const PAID_OUT = 1_000_000n;

const T = loadTarget();
const PORTAL_URL = T.portal_url!;
const idOf = (who: SignIdentity) => who.getPrincipal().toText();

/** The realm the journey makes; its address and its backend are known once it is launched. */
const realm = {
	network_url: T.network_url,
	token_ledger: T.token_ledger,
	name: T.realm_name
} as StandaloneRealm;

/** Opens `path` of the realm at `url` as its portal shows it; returns the realm's frame. */
async function openRealm(page: Page, url: string, path: string): Promise<FrameLocator> {
	await page.goto(url.replace(/\/$/, '') + path);
	return page.frameLocator('iframe.realm-frame');
}

/** Opens an extension's page; its controls are in its mount, or in the frame it is sandboxed in. */
async function openExtension(page: Page, url: string, id: string): Promise<ExtensionPage> {
	const frame = await openRealm(page, url, `/extensions/${id}`);
	const mount = frame.locator(`[data-extension-id="${id}"]`);
	const sandbox = mount.locator('iframe');
	const shown = sandbox.or(mount.locator('button, h1, h2, p')).first();
	await expect(shown, `the ${id} page opens`).toBeVisible(SLOW);
	return (await sandbox.count()) ? sandbox.contentFrame() : mount;
}

/** The canister the realm in the page's frame calls. */
async function backendOf(frame: FrameLocator): Promise<string> {
	const ids = () => (globalThis as never as { __CANISTER_IDS: StandaloneRealm }).__CANISTER_IDS;
	return (await frame.locator('head').evaluate(ids, null, SLOW)).realm_backend;
}

/** Expects `realm` to run the version under test. */
async function runsVersion(realm: StandaloneRealm) {
	const { version } = await readOp(realm, 'version');
	const bare = (tag: unknown) => String(tag).replace(/^v/, '');
	expect(bare(version), 'the version the realm runs').toBe(bare(T.realm_version));
}

const members = (dashboard: ExtensionPage) =>
	dashboard
		.locator('.realm-status-metric', { hasText: 'Members' })
		.locator('.realm-status-metric-value');

const holdings = (vault: ExtensionPage, symbol: string) =>
	vault.locator('.tabular-nums', { hasText: symbol }).first();

test('the release journey', async ({ browser }) => {
	const person = (key?: Key) => (key ? loadKey(key) : Ed25519KeyIdentity.generate());
	const founder = await person(T.founder_key);
	const member = await person(T.member_key);
	if (T.realm_url) {
		realm.realm_url = T.realm_url;
		const page = await browser.newPage();
		realm.realm_backend = await backendOf(await openRealm(page, T.realm_url, '/'));
		await page.close();
	}
	const film = new Film(browser, T, [
		VERSIONS,
		PORTAL,
		NEW_REALM,
		JOIN,
		VOTING,
		MARKETPLACE,
		UPGRADED,
		UPGRADED_BALANCE,
		MONEY
	]);

	/** Films a proposal the founder files with `file`, which returns its id, until both members' yes has run it. */
	const carryOut = async (file: (page: Page, say: Say) => Promise<string>) => {
		const vote = async (page: Page, say: Say, id: string, who: string): Promise<Locator> => {
			const voting = await openExtension(page, realm.realm_url, 'voting');
			await say(`${who} votes yes`);
			await voteYes(voting, id);
			const card = voting.locator(`[data-proposal-id="${id}"]`);
			await expect(card.getByTestId('my-vote'), 'the vote is recorded').toBeVisible(SLOW);
			return card;
		};
		let id = '';
		await film.visit(async (page, say) => {
			await signIn(page, PORTAL_URL, founder);
			id = await file(page, say);
			await vote(page, say, id, 'The founder');
		});
		await film.visit(async (page, say) => {
			await signIn(page, PORTAL_URL, member);
			const card = await vote(page, say, id, 'The second member');
			await expect(async () => {
				if (!(await card.getByText('Executed').isVisible())) await page.reload();
				await expect(card, 'the vote carries it out').toContainText('Executed', {
					timeout: 20_000
				});
			}).toPass({ timeout: 180_000 });
			await say('Both said yes: the proposal is carried out');
		});
	};
	const propose = (form: ProposalForm, what: string) =>
		carryOut(async (page, say) => {
			const voting = await openExtension(page, realm.realm_url, 'voting');
			await say(what);
			return submitProposal(voting, form);
		});

	await film.scene(VERSIONS, { needs: ['versions'] }, async () => {
		for (const { url, version } of T.versions!) {
			const page = await browser.newPage();
			const served = await (await page.goto(url))!.text();
			await page.close();
			expect(served, `${url} serves ${version}`).toContain(version);
		}
	});

	const portalNeeds = ['portal_url', 'invitation_code'];
	await film.scene(PORTAL, { needs: portalNeeds }, () =>
		film.visit(async (page, say) => {
			await page.goto(PORTAL_URL);
			await say('The portal, as a visitor sees it');
			await page.goto(`${PORTAL_URL}/deploy-gos`);
			const signInFirst = page.getByRole('heading', { name: 'Sign In Required' });
			await expect(signInFirst, 'the portal asks to sign in').toBeVisible(SLOW);
			await say('Launching a realm asks to sign in');
			await signIn(page, PORTAL_URL, founder);
			await page.goto(`${PORTAL_URL}/my-dashboard`);
			const account = page.locator('.principal-text');
			await expect(account, 'the portal knows who signed in').toHaveText(idOf(founder), SLOW);
			await say('Signed in, with a test key in place of Internet Identity');
			await page.goto(`${PORTAL_URL}/deploy-gos`);
			const gate = page.getByRole('heading', { name: 'Invitation Required' });
			await expect(gate, 'a new account is asked for a code').toBeVisible(SLOW);
			await page.getByPlaceholder('Enter your invitation code').fill(T.invitation_code!);
			await say('A new account enters its invitation code (masked)');
			await page.getByRole('button', { name: 'Submit Code' }).click();
			const accepted = page.getByRole('button', { name: 'Continue' });
			await expect(accepted, 'the invitation code is accepted').toBeVisible(SLOW);
			await say('The code is accepted: the account can launch a realm');
		})
	);

	const realmNeeds = ['network_url', 'token_ledger', 'realm_name', 'codex', 'realm_version'];
	await film.scene(
		NEW_REALM,
		{ needs: realmNeeds, after: [PORTAL], instead: ['founder_key'] },
		() =>
			film.visit(
				async (page, say) => {
					const captions: Record<string, string> = {
						'portal-basics': 'The new realm gets its name',
						'portal-review': 'Its price, in credits',
						'portal-deployment': 'The portal builds the realm',
						welcome: 'The realm opens on its setup wizard',
						codex: `The founder picks its rules: ${T.codex}`,
						token: 'Its currency',
						branding: 'Its welcome message and manifesto',
						languages: 'Its languages',
						review: 'The last look before the launch',
						launching: 'The realm launches',
						launched: 'Every launch step is done'
					};
					const snap = (_: Page, label: string) => say(captions[label]);
					await signIn(page, PORTAL_URL, founder);
					await launchFromPortal(page, PORTAL_URL, realm.name, snap);
					const visit = page.getByRole('link', { name: /Visit Realm/ });
					const failed = page.getByText('Deployment did not complete');
					const built = visit.or(failed).first();
					await expect(built, 'the realm is built').toBeVisible({ timeout: 30 * 60_000 });
					await expect(failed, 'the portal reports no failed deployment').toHaveCount(0);
					await say('The realm is built');
					const slug = /\/r\/([^/]+)/.exec((await visit.getAttribute('href')) ?? '')?.[1];
					const named = realm.name.toLowerCase().replace(/[^a-z0-9]+/g, '-');
					realm.realm_url = `${PORTAL_URL}/r/${slug ?? named}`;
					const frame = await openRealm(page, realm.realm_url, '/setup');
					realm.realm_backend = await backendOf(frame);
					await launchThroughWizard(page, frame, realm, {
						codex: T.codex!,
						symbol: await symbolOf(realm),
						welcome: `Welcome to ${realm.name}`,
						manifesto: 'A realm made to rehearse a release.',
						votingWindowDays: 0,
						snap
					});
					const dashboard = await openExtension(page, realm.realm_url, 'public_dashboard');
					const welcome = dashboard.getByText(`Welcome to ${realm.name}`);
					await expect(welcome, 'the realm shows its welcome message').toBeVisible(SLOW);
					await runsVersion(realm);
					await say(`The new realm is open, on ${T.realm_version}`);
				},
				40 + LAUNCH_TIMEOUT / 60_000
			)
	);

	await film.scene(JOIN, { needs: [], after: [NEW_REALM], instead: REALM_MADE }, async () => {
		const invited = await runOp(realm, 'invite_create', { max_uses: 1 }, founder);
		expectDone('invite_create', invited);
		const { code } = invited.invite as { code: string };
		film.hide(code);
		await film.visit(async (page, say) => {
			await signIn(page, PORTAL_URL, member);
			const frame = await openRealm(page, realm.realm_url, `/join?code=${code}`);
			const agree = frame.locator('#join-terms-agree');
			await passDemoNotice(frame, agree.or(frame.getByRole('button', { name: 'Join Realm' })));
			await say('A second person opens an invitation link to the realm');
			const join = frame.getByRole('button', { name: 'Join Realm' });
			await expect(async () => {
				if (await agree.isVisible()) {
					await agree.check();
					await frame.getByRole('button', { name: 'Continue' }).click({ timeout: 5_000 });
				}
				await expect(join, 'the invitation lets them join').toBeEnabled({ timeout: 10_000 });
			}).toPass(SLOW);
			await say('They accepted the terms, and join');
			await join.click();
			const joined = frame.getByText(/You've successfully joined the realm/);
			await expect(joined, 'the realm says they joined').toBeVisible(SLOW);
			await say('They are a member');
			const dashboard = await openExtension(page, realm.realm_url, 'public_dashboard');
			await expect(members(dashboard), 'the realm counts two members').toHaveText('2', SLOW);
			await say('The realm counts two members');
		});
	});

	await film.scene(VOTING, { needs: [], after: [JOIN], instead: REALM_MADE }, async () => {
		const welcome = `${realm.name}: this message was voted by its members`;
		await carryOut(async (page, say) => {
			const settings = await openExtension(page, realm.realm_url, 'realm_settings');
			await settings.locator('#rs-welcome').fill(welcome);
			await say('The founder proposes a new welcome message');
			await settings.getByRole('button', { name: 'Save Settings' }).click();
			const frame = page.frameLocator('iframe.realm-frame');
			await frame.getByRole('button', { name: 'Continue' }).click();
			const filed = settings.getByText(/Submitted as proposal P-\d+/).first();
			await expect(filed, 'the change is filed as a proposal').toBeVisible(SLOW);
			await say('It needs a vote: the realm files it as a proposal');
			return /proposal (P-\d+)/.exec(await filed.innerText())![1];
		});
		await film.visit(async (page, say) => {
			const dashboard = await openExtension(page, realm.realm_url, 'public_dashboard');
			await expect(dashboard.getByText(welcome), 'the voted message shows').toBeVisible(SLOW);
			await say('The realm shows the message its members voted');
		});
	});

	await film.scene(
		MARKETPLACE,
		{ needs: ['marketplace_url'], after: [JOIN], instead: REALM_MADE },
		async () => {
			let version = '';
			await film.visit(async (page, say) => {
				await page.goto(`${T.marketplace_url}/extensions`);
				const search = page.getByPlaceholder('Search extensions…');
				await expect(search, 'the marketplace opens').toBeVisible(SLOW);
				await say('The marketplace lists the verified extensions');
				await search.fill('hello');
				await page.locator('a.card[href="/extensions/hello_world"]').click();
				await page.waitForURL('**/extensions/hello_world');
				const meta = page.locator('.meta').first();
				await expect(meta, 'its page names a version').toContainText(/v\d+\.\d+\.\d+/, SLOW);
				version = /v(\d+\.\d+\.\d+)/.exec(await meta.innerText())![1];
				await say(`One of them: hello_world ${version}`);
			});
			await propose(
				{
					type: 'upgrade',
					title: `Install hello_world ${version}`,
					description: 'An extension from the marketplace.',
					upgrade: { target: 'extension', packageId: 'hello_world', version }
				},
				'The founder proposes to install it in the realm'
			);
			await film.visit(async (page, say) => {
				await signIn(page, PORTAL_URL, member);
				const hello = await openExtension(page, realm.realm_url, 'hello_world');
				await say('The extension is installed; a member uses it');
				await hello.locator('#hw-name').fill('staging');
				await hello.getByRole('button', { name: 'Say Hello' }).click();
				await expect(hello.getByText('Hello, staging!'), 'the extension answers').toBeVisible(SLOW);
				await say('It answers');
			});
		}
	);

	const old = T.upgraded!;
	const oldNeeds = ['url', 'key', 'members', 'proposal', 'yes', 'no'];
	const upgradedNeeds = [
		'portal_url',
		'network_url',
		'realm_version',
		...oldNeeds.map((n) => `upgraded.${n}`)
	];
	await film.scene(UPGRADED, { needs: upgradedNeeds }, () =>
		film.visit(async (page, say) => {
			await signIn(page, PORTAL_URL, await loadKey(old.key!));
			const dashboard = await openExtension(page, old.url!, 'public_dashboard');
			const frame = page.frameLocator('iframe.realm-frame');
			const upgraded = { ...realm, realm_backend: await backendOf(frame) };
			await runsVersion(upgraded);
			await say(`A realm from before this release, now on ${T.realm_version}`);
			await expect(members(dashboard), 'its members are still there').toHaveText(
				String(old.members),
				SLOW
			);
			await say(`It still has its ${old.members} members`);
			const voting = await openExtension(page, old.url!, 'voting');
			const card = voting.locator('[data-proposal-id]', { hasText: old.proposal });
			await expect(card, 'its old proposal is still there').toBeVisible(SLOW);
			await say('A proposal from before the upgrade');
			await card.getByRole('button', { name: 'View' }).click();
			const tally = (choice: string) =>
				voting.locator('.text-center', { hasText: new RegExp(`^\\s*\\d+\\s*${choice}`) });
			const count = (choice: string) => tally(choice).locator('.text-2xl');
			await expect(count('Yes'), 'its yes votes are still there').toHaveText(String(old.yes), SLOW);
			await expect(count('No'), 'its no votes are still there').toHaveText(String(old.no));
			await tally('Yes').scrollIntoViewIfNeeded();
			await say(`It still has its votes: ${old.yes} yes, ${old.no} no`);
		})
	);

	const balanceNeeds = ['portal_url', 'upgraded.url', 'upgraded.key', 'upgraded.balance'];
	await film.scene(UPGRADED_BALANCE, { needs: balanceNeeds }, () =>
		film.visit(async (page, say) => {
			await signIn(page, PORTAL_URL, await loadKey(old.key!));
			const vault = await openExtension(page, old.url!, 'vault');
			const held = vault.locator('.tabular-nums').first();
			await expect(held, 'its balance is still there').toHaveText(old.balance!, SLOW);
			await say(`Its treasury still holds ${old.balance}`);
		})
	);

	await film.scene(
		MONEY,
		{ needs: ['payer_key|mint'], after: [JOIN], instead: REALM_MADE },
		async () => {
			const symbol = await symbolOf(realm);
			const amount = Number(PAID_IN);
			const items = [{ concept: 'treasury', amount }];
			const bill = { payer: idOf(founder), amount, items };
			const billed = await runOp(realm, 'invoice_create', bill, founder);
			expectDone('invoice_create', billed);
			const account = billed.pay_to as { owner: string; subaccount: string };
			if (T.payer_key) await transfer(realm, await loadKey(T.payer_key), account, PAID_IN);
			else await mint(realm, account, PAID_IN);
			const paid = await runOp(realm, 'invoice_refresh', { invoice: billed.invoice }, founder);
			expect(paid.paid, `the realm booked the payment: ${paid.error}`).toBe(1);

			const to = { owner: idOf(member) };
			const before = await balanceOf(realm, to);
			let held = '';
			await film.visit(async (page, say) => {
				await signIn(page, PORTAL_URL, founder);
				const vault = await openExtension(page, realm.realm_url, 'vault');
				await expect(holdings(vault, symbol), 'the treasury shows its balance').toBeVisible(SLOW);
				held = await holdings(vault, symbol).innerText();
				await say(`The realm's treasury holds ${held}`);
			});
			await propose(
				{
					type: 'transaction',
					title: 'Pay the second member',
					description: 'A payment from the treasury.',
					transaction: { fund: FUND, token: symbol, amount: String(PAID_OUT), to: to.owner }
				},
				'The founder proposes to pay the second member'
			);
			const message = 'the second member holds the payment';
			await expect.poll(() => balanceOf(realm, to), { message, ...SLOW }).toBe(before + PAID_OUT);
			await film.visit(async (page, say) => {
				await signIn(page, PORTAL_URL, founder);
				const vault = await openExtension(page, realm.realm_url, 'vault');
				await expect(holdings(vault, symbol), 'the treasury shows its balance').toBeVisible(SLOW);
				await expect(holdings(vault, symbol), 'the balance went down').not.toHaveText(held, SLOW);
				await say(`Paid: the treasury now holds ${await holdings(vault, symbol).innerText()}`);
			});
		}
	);

	const failed = film.scenes
		.filter((s) => s.status === 'fail')
		.map((s) => `${s.name}: ${s.reason}`);
	expect(failed, 'scenes that failed').toEqual([]);
});
