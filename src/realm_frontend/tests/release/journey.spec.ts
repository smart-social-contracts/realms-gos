// The release rehearsal as a person sees it: the platform's own pages, filmed scene by scene for the release video.
import {
	expect,
	test,
	type FrameLocator,
	type Locator,
	type Page,
	type Response
} from '@playwright/test';
import type { SignIdentity } from '@icp-sdk/core/agent';
import { Ed25519KeyIdentity } from '@icp-sdk/core/identity';
import { backendOf, findInMarketplace, launchFromPortal, realmIn, signIn } from '../gaas/portal';
import type { ExtensionPage } from '../standalone/fixtures/extension';
import { balanceOf, mint, symbolOf, transfer } from '../standalone/fixtures/ledger';
import { expectDone } from '../standalone/fixtures/ops';
import { readOp, runOp, type StandaloneRealm } from '../standalone/fixtures/realm';
import { submitProposal, voteYes, type ProposalForm } from '../standalone/fixtures/voting';
import { LAUNCH_TIMEOUT, launchThroughWizard, passDemoNotice } from '../standalone/fixtures/wizard';
import { Film, onScreen, type Say } from './recording';
import { exactly, loadKey, loadTarget, tokenOn, type Key } from './target';

const VERSIONS = 'Versions: what is running';
const PORTAL = 'Portal: sign in and invitation';
const NEW_REALM = 'New realm: set up and launch';
const JOIN = 'Second member: joins by invitation';
const VOTING = 'Voting: propose, vote, carry out';
const MARKETPLACE = 'Marketplace: find, install, use';
const ASSISTANT = 'Assistant: a question from each place';
const UPGRADED = 'Upgraded realm: members and votes';
const UPGRADED_BALANCE = 'Upgraded realm: balance';
const MONEY = 'Money: a treasury payment';

const REALM_MADE = [
	'network_url',
	'portal_url',
	'realm_url',
	'realm_version',
	'realm_name',
	'founder_key',
	'member_key',
	'token_ledger'
];

const SLOW = { timeout: 120_000 };
const FUND = 'ROOT';
const TAKE = `${new Date().toISOString().slice(11, 16)} UTC`;

const T = loadTarget();
if (!T.versions?.length)
	throw new Error('versions is not given: the video has to show what was filmed');
if (T.scenes) T.scenes = ['Versions', ...T.scenes.filter((scene) => scene !== 'Versions')];
const PAID_IN = BigInt(T.amount ?? 2_000_000);
const PAID_OUT = PAID_IN / 2n;
const PORTAL_URL = T.portal_url!;
const idOf = (who: SignIdentity) => who.getPrincipal().toText();

const realm = {
	network_url: T.network_url,
	token_ledger: T.token_ledger,
	name: T.realm_name
} as StandaloneRealm;

async function openRealm(page: Page, url: string, path: string): Promise<FrameLocator> {
	await page.goto(url + path);
	return realmIn(page);
}

async function openExtension(page: Page, url: string, id: string): Promise<ExtensionPage> {
	const frame = await openRealm(page, url, `/extensions/${id}`);
	const mount = frame.locator(`[data-extension-id="${id}"]`);
	const sandbox = mount.locator('iframe');
	const shown = sandbox.or(mount.locator('button, h1, h2, p')).first();
	await expect(shown, `the ${id} page did not open`).toBeVisible(SLOW);
	return (await sandbox.count()) ? sandbox.contentFrame() : mount;
}

async function runsVersion(film: Film, realm: StandaloneRealm) {
	const { version } = await readOp(realm, 'version');
	const bare = (tag: unknown) => String(tag).replace(/^v/, '');
	expect(bare(version), `the realm does not run ${T.realm_version}`).toBe(bare(T.realm_version));
	film.saw('the realms', T.realm_version!);
}

const members = (dashboard: ExtensionPage) =>
	dashboard
		.locator('.realm-status-metric', { hasText: 'Members' })
		.locator('.realm-status-metric-value');

const counted = (count: number) => count.toLocaleString('en-US');

const amountIn = (text: string | null) => Number((text ?? '').replace(/[^\d.]/g, ''));

const holdings = (vault: ExtensionPage, symbol: string) =>
	vault.locator('[title$="base units"]', { hasText: symbol }).first();

const unitsIn = async (row: Locator) => BigInt(amountIn(await row.getAttribute('title')));

/** What the assistant's service streams, with no error status, when it cannot answer or breaks off. */
const BROKEN = /"text": ?"Error( contacting the LLM)?: /;
const NO_ANSWER = /try again tomorrow|No response from the assistant/;

/** Waits for the assistant to answer what `ask` sends it: any answer will do, an error or silence will not. */
async function answered(page: Page, where: string, ask: () => Promise<void>) {
	const panel = page.locator('.assistant-panel');
	const asked = (it: Response) => it.url().endsWith('/api/ask') && it.request().method() === 'POST';
	const answers = page.waitForResponse(asked, SLOW).catch(() => {
		throw new Error(`the assistant did not get a question ${where}`);
	});
	await Promise.all([answers, ask()]);
	const answer = await answers;
	expect(answer.status(), `the assistant did not accept a question ${where}`).toBe(200);
	expect(await answer.finished(), `the assistant did not finish its answer ${where}`).toBeNull();
	const message = `the assistant did not answer ${where}`;
	expect(await answer.text(), message).not.toMatch(BROKEN);
	await expect(panel.getByPlaceholder('Type your message…'), message).toBeEnabled(SLOW);
	await expect(panel.locator('.assistant-error'), message).toHaveCount(0);
	const said = panel.locator('.assistant-msg').last().locator('.markdown-content');
	await expect(said, message).toHaveText(/\w/);
	await expect(said, message).not.toHaveText(NO_ANSWER);
}

test('the release journey', async ({ browser }) => {
	const film = new Film(browser, T, [
		VERSIONS,
		PORTAL,
		NEW_REALM,
		JOIN,
		VOTING,
		MARKETPLACE,
		ASSISTANT,
		UPGRADED,
		UPGRADED_BALANCE,
		MONEY
	]);
	const person = async (key: Key | undefined, field: string) =>
		key ? loadKey(key, field) : Ed25519KeyIdentity.generate();
	const founder = await person(T.founder_key, 'founder_key');
	const member = await person(T.member_key, 'member_key');
	const oldMember = () => loadKey(T.upgraded!.key!, 'upgraded.key');

	const findRealm = async () => {
		if (realm.realm_backend) return;
		const page = await browser.newPage();
		realm.realm_url = T.realm_url!;
		const realm_backend = await backendOf(await openRealm(page, realm.realm_url, '/'));
		await page.close();
		await runsVersion(film, { ...realm, realm_backend });
		realm.realm_backend = realm_backend;
	};

	const carryOut = async (file: (page: Page, say: Say) => Promise<string>) => {
		await findRealm();
		const vote = async (page: Page, say: Say, id: string, who: string): Promise<Locator> => {
			const voting = await openExtension(page, realm.realm_url, 'voting');
			await say(`${who} votes yes`);
			await voteYes(voting, id);
			const card = voting.locator(`[data-proposal-id="${id}"]`);
			await onScreen(card.getByTestId('my-vote'), 'the vote was not recorded');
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
				if (!(await card.getByText('Executed').isVisible())) {
					await say('The page is loaded again, to see the result');
					await page.reload();
					await realmIn(page);
				}
				await expect(card, 'the vote did not carry the proposal out').toContainText('Executed', {
					timeout: 20_000
				});
			}).toPass({ timeout: 180_000 });
			await onScreen(card, 'the vote did not carry the proposal out');
			await say('Both said yes: the proposal is carried out');
		});
	};
	const propose = (form: ProposalForm, what: string) =>
		carryOut(async (page, say) => {
			const voting = await openExtension(page, realm.realm_url, 'voting');
			await say(what);
			return submitProposal(voting, form);
		});

	await film.scene(VERSIONS, { needs: ['versions'] }, () =>
		film.visit(async (page, say) => {
			for (const { url, version } of T.versions!) {
				const { host } = new URL(url);
				const served = await (await page.goto(url))!.text();
				expect(served, `${host} does not serve ${version}`).toMatch(exactly(version));
				film.saw(url, version);
				const named = page.getByText(exactly(version)).first();
				if (await named.isVisible()) await named.scrollIntoViewIfNeeded();
				await say(`${host} serves ${version}`);
			}
		})
	);

	const portalNeeds = ['portal_url', 'invitation_code'];
	await film.scene(PORTAL, { needs: portalNeeds }, () =>
		film.visit(async (page, say) => {
			await page.goto(PORTAL_URL);
			await say('The portal, as a visitor sees it');
			await page.goto(`${PORTAL_URL}/deploy-gos`);
			const signInFirst = page.getByRole('heading', { name: 'Sign In Required' });
			await expect(signInFirst, 'the portal did not ask to sign in').toBeVisible(SLOW);
			await say('Launching a realm asks to sign in');
			await say('The founder signs in');
			await signIn(page, PORTAL_URL, founder);
			await page.goto(`${PORTAL_URL}/my-dashboard`);
			const account = page.locator('.principal-text');
			await expect(account, 'the portal did not show who signed in').toHaveText(
				idOf(founder),
				SLOW
			);
			await say('Signed in, with a test key in place of Internet Identity');
			await page.goto(`${PORTAL_URL}/deploy-gos`);
			const gate = page.getByRole('heading', { name: 'Invitation Required' });
			await expect(gate, 'the portal did not ask the new account for a code').toBeVisible(SLOW);
			await page.getByPlaceholder('Enter your invitation code').fill(T.invitation_code!);
			await say('A new account enters its invitation code (masked)');
			await page.getByRole('button', { name: 'Submit Code' }).click();
			const accepted = page.getByRole('button', { name: 'Continue' });
			await expect(accepted, 'the portal did not accept the invitation code').toBeVisible(SLOW);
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
						launched: 'The realm has launched'
					};
					const snap = async (page: Page, label: string) => {
						const running = page
							.frameLocator('iframe.realm-frame')
							.locator('.setup-wizard__launch-step--running');
						if (label === 'launching')
							await onScreen(running, 'the realm did not show how its launch goes');
						await say(captions[label]);
					};
					await signIn(page, PORTAL_URL, founder);
					await launchFromPortal(page, PORTAL_URL, realm.name, snap);
					const visit = page.getByRole('link', { name: /Visit Realm/ });
					const failed = page.getByText('Deployment did not complete');
					const built = visit.or(failed).first();
					await expect(built, 'the portal did not finish building the realm').toBeVisible({
						timeout: 30 * 60_000
					});
					await expect(
						failed,
						'the portal did not build the realm: its deployment failed'
					).toHaveCount(0);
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
					await runsVersion(film, realm);
					await onScreen(welcome, 'the new realm did not show its welcome message');
					await say(`The new realm is open, on ${T.realm_version}`);
				},
				40 + LAUNCH_TIMEOUT / 60_000
			)
	);

	await film.scene(JOIN, { needs: [], after: [NEW_REALM], instead: REALM_MADE }, async () => {
		await findRealm();
		const invited = await runOp(realm, 'invite_create', { max_uses: 1 }, founder);
		expectDone('invite_create', invited);
		const { code } = invited.invite as { code: string };
		film.hide(code);
		await film.visit(async (page, say) => {
			await signIn(page, PORTAL_URL, member);
			const count = async () =>
				members(await openExtension(page, realm.realm_url, 'public_dashboard'));
			const early = await count();
			await expect(early, 'the realm did not count its members').toHaveText(/[1-9]/, SLOW);
			const more = counted(amountIn(await early.innerText()) + 1);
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
				await expect(join, 'the invitation did not let the second member join').toBeEnabled({
					timeout: 10_000
				});
			}).toPass(SLOW);
			await say('They accepted the terms, and join');
			await join.click();
			const joined = frame.getByText(/You've successfully joined the realm/);
			await expect(joined, 'the realm did not say that the second member joined').toBeVisible(SLOW);
			await say('They are a member');
			const late = await count();
			await expect(late, 'the realm did not count one member more').toHaveText(more, SLOW);
			await onScreen(late, 'the realm did not show its number of members');
			await say(`The realm counts one member more: ${more}`);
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
			await onScreen(filed, 'the realm did not file the change as a proposal');
			await say('It needs a vote: the realm files it as a proposal');
			return /proposal (P-\d+)/.exec(await filed.innerText())![1];
		});
		await film.visit(async (page, say) => {
			const dashboard = await openExtension(page, realm.realm_url, 'public_dashboard');
			const voted = dashboard.getByText(welcome);
			await onScreen(voted, 'the realm did not show the message its members voted');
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
				await expect(search, 'the marketplace did not open').toBeVisible(SLOW);
				await say('The marketplace lists the verified extensions');
				await findInMarketplace(page, 'hello_world');
				const meta = page.locator('.meta').first();
				await expect(meta, 'the marketplace did not name a version of hello_world').toContainText(
					/v\d+\.\d+\.\d+/,
					SLOW
				);
				version = /v(\d+\.\d+\.\d+)/.exec(await meta.innerText())![1];
				await say(`One of them: hello_world ${version}`);
			});
			await propose(
				{
					type: 'upgrade',
					title: `Install hello_world ${version} (${TAKE})`,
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
				await onScreen(hello.getByText('Hello, staging!'), 'the extension did not answer');
				await say('It answers');
			});
		}
	);

	const assistantNeeds = ['assistant', 'portal_url'];
	await film.scene(
		ASSISTANT,
		{ needs: assistantNeeds, after: [VOTING], instead: REALM_MADE },
		async () => {
			await findRealm();
			await film.visit(async (page, say) => {
				const panel = page.locator('.assistant-panel');
				const press = (name: string) => panel.getByRole('button', { name, exact: true }).click();
				const ask = async (where: string) => {
					await page.locator('.assistant-fab').click();
					await panel.getByPlaceholder('Type your message…').fill(`Can you help me ${where}?`);
					await answered(page, where, () => press('Send'));
					await say(`The assistant answers ${where}`);
					await press('Close');
				};
				await signIn(page, PORTAL_URL, member);
				await page.goto(`${PORTAL_URL}/my-dashboard`);
				await ask('in the portal');
				await openExtension(page, realm.realm_url, 'public_dashboard');
				await ask("on the realm's page");
				await openExtension(page, realm.realm_url, 'vault');
				await ask('in the treasury');
				const voting = await openExtension(page, realm.realm_url, 'voting');
				await voting.getByRole('button', { name: 'View' }).first().click();
				const opened = voting.getByText('Back to proposals');
				await expect(opened, 'the proposal did not open').toBeVisible(SLOW);
				await ask('on a proposal');
				const codex = await openExtension(page, realm.realm_url, 'codex_viewer');
				const explain = codex.getByRole('button', { name: 'Explain codex' });
				await expect(explain, 'the realm did not show its law').toBeVisible(SLOW);
				await expect(codex.getByText(/^Loading code/)).toHaveCount(0, SLOW);
				await answered(page, 'about a law', () => explain.click());
				await say('The assistant explains a law');
			}, 15);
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
			await signIn(page, PORTAL_URL, await oldMember());
			const dashboard = await openExtension(page, old.url!, 'public_dashboard');
			const frame = page.frameLocator('iframe.realm-frame');
			const upgraded = { ...realm, realm_backend: await backendOf(frame) };
			await runsVersion(film, upgraded);
			await say(`A realm from before this release, now on ${T.realm_version}`);
			await expect(
				members(dashboard),
				'the upgraded realm did not keep its number of members'
			).toHaveText(counted(old.members!), SLOW);
			await onScreen(members(dashboard), 'the upgraded realm did not show its number of members');
			await say(`It still has its ${counted(old.members!)} members`);
			const voting = await openExtension(page, old.url!, 'voting');
			await voting.getByLabel('Sort proposals').selectOption('oldest', SLOW);
			const title = page.getByRole('heading', { name: old.proposal, exact: true });
			const card = voting.locator('[data-proposal-id]', { has: title });
			await onScreen(card, 'the upgraded realm did not keep its proposal');
			await say('A proposal from before the upgrade');
			await card.getByRole('button', { name: 'View' }).click();
			const tally = (choice: string) =>
				voting.locator('.text-center', { hasText: new RegExp(`^\\s*\\d+\\s*${choice}`) });
			const count = (choice: string) => tally(choice).locator('.text-2xl');
			await expect(count('Yes'), 'the upgraded realm did not keep its yes votes').toHaveText(
				String(old.yes),
				SLOW
			);
			await expect(count('No'), 'the upgraded realm did not keep its no votes').toHaveText(
				String(old.no)
			);
			await onScreen(tally('Yes'), 'the upgraded realm did not show its votes');
			await say(`It still has its votes: ${old.yes} yes, ${old.no} no`);
		})
	);

	const balanceNeeds = [
		'portal_url',
		'network_url',
		'realm_version',
		...['url', 'key', 'balance'].map((n) => `upgraded.${n}`)
	];
	await film.scene(UPGRADED_BALANCE, { needs: balanceNeeds }, () =>
		film.visit(async (page, say) => {
			await signIn(page, PORTAL_URL, await oldMember());
			const vault = await openExtension(page, old.url!, 'vault');
			const frame = page.frameLocator('iframe.realm-frame');
			await runsVersion(film, { ...realm, realm_backend: await backendOf(frame) });
			const held = vault.locator('.tabular-nums').first();
			await onScreen(held, 'the upgraded realm did not show its balance');
			await say(`The treasury of a realm from before this release, now on ${T.realm_version}`);
			await expect(held, 'the upgraded realm did not keep its balance').toHaveText(
				old.balance!,
				SLOW
			);
			await say(`Its treasury still holds ${await held.innerText()}`);
		})
	);

	await film.scene(
		MONEY,
		{ needs: ['payer_key|mint'], after: [JOIN], instead: REALM_MADE },
		async () => {
			await findRealm();
			const { tokens } = await readOp(realm, 'treasury_view', {}, founder);
			const token = tokenOn(
				tokens as { id: string; ledger: string; fee: number }[],
				T.token_ledger
			);
			const { id: symbol, fee } = token;
			const amount = Number(PAID_IN);
			const items = [{ concept: 'treasury', amount }];
			const bill = { payer: idOf(founder), amount, items, symbol };
			const billed = await runOp(realm, 'invoice_create', bill, founder);
			expectDone('invoice_create', billed);
			const account = billed.pay_to as { owner: string; subaccount: string };
			const payer = T.payer_key && (await loadKey(T.payer_key, 'payer_key'));
			if (payer) await transfer(realm, payer, account, PAID_IN);
			else await mint(realm, account, PAID_IN);
			const paid = await runOp(realm, 'invoice_refresh', { invoice: billed.invoice }, founder);
			expect(paid.paid, `the realm did not book the payment into its treasury: ${paid.error}`).toBe(
				1
			);

			const to = { owner: idOf(member) };
			const before = await balanceOf(realm, to);
			let held = 0n;
			const treasury = async (page: Page) => {
				await signIn(page, PORTAL_URL, founder);
				const row = holdings(await openExtension(page, realm.realm_url, 'vault'), symbol);
				await onScreen(row, 'the treasury did not show its balance');
				return { row, shown: row.locator('.tabular-nums') };
			};
			await film.visit(async (page, say) => {
				const { row, shown } = await treasury(page);
				held = await unitsIn(row);
				await say(`The realm's treasury holds ${await shown.innerText()}`);
			});
			await propose(
				{
					type: 'transaction',
					title: `Pay the second member (${TAKE})`,
					description: 'A payment from the treasury.',
					transaction: { fund: FUND, token: symbol, amount: String(PAID_OUT), to: to.owner }
				},
				'The founder proposes to pay the second member'
			);
			const message = 'the second member did not get the payment';
			await expect.poll(() => balanceOf(realm, to), { message, ...SLOW }).toBe(before + PAID_OUT);
			await film.visit(async (page, say) => {
				const { row, shown } = await treasury(page);
				const left = held - PAID_OUT - BigInt(fee);
				const message = 'the treasury did not go down by the payment and its fee';
				await expect.poll(() => unitsIn(row), { message, ...SLOW }).toBe(left);
				await say(`Paid: the treasury now holds ${await shown.innerText()}`);
			});
		}
	);

	expect(film.problems, 'what the sitting did not pass').toEqual([]);
});
