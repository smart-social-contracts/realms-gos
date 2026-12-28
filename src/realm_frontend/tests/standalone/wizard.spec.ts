// The realm installation wizard, end to end, on a standalone local realm (see README.md for the commands):
//   scripts/e2e_ui.sh
// The founder signs in through the portal bridge, walks every wizard step, launches the realm and
// lands on its public dashboard. The realm's own state is then checked through its read operations.
import { expect, test, type Locator, type Page } from '@playwright/test';
import { Actor, HttpAgent } from '@icp-sdk/core/agent';
import {
	exposeSigner,
	founderIdentity,
	loadRealm,
	memberIdentity,
	openInPortal,
	readOp,
	reloadIfInterrupted,
	runOp,
	type StandaloneRealm
} from './fixtures/realm';
import { realmShows } from './fixtures/extension';
import { snap } from './fixtures/snap';
import { LAUNCH_TIMEOUT, launchThroughWizard, toolbarButton } from './fixtures/wizard';

const CODEX = process.env.E2E_CODEX || 'syntropia';
const WELCOME = 'Welcome to the e2e realm, built by the wizard.';
const MANIFESTO = 'Every step of setup is tested.';
const TERMS = '1. Be kind to the other testers.\n\n2. <b>Report</b> what breaks, també en valencià.';

let realm: StandaloneRealm;

test.beforeAll(() => {
	realm = loadRealm();
});

async function ledgerSymbol(ledger: string): Promise<string> {
	const agent = await HttpAgent.create({ host: realm.network_url, shouldFetchRootKey: true });
	const idl = ({ IDL }: { IDL: typeof import('@icp-sdk/core/candid').IDL }) =>
		IDL.Service({ icrc1_symbol: IDL.Func([], [IDL.Text], ['query']) });
	const actor = Actor.createActor<{ icrc1_symbol: () => Promise<string> }>(idl as never, {
		agent,
		canisterId: ledger
	});
	return actor.icrc1_symbol();
}

test('the founder sets up and launches a realm through the wizard', { tag: '@basic' }, async ({ page }) => {
	test.setTimeout(LAUNCH_TIMEOUT + 5 * 60 * 1000);
	const founder = founderIdentity(realm);
	expect(founder.getPrincipal().toText(), 'the founder key matches the installed founder').toBe(
		realm.founder
	);
	expect(realm.token_ledger, 'the product sheet provides a token ledger').toBeTruthy();
	const symbol = await ledgerSymbol(realm.token_ledger);

	page.on('console', (msg) => {
		if (msg.type() === 'error') console.log(`[realm console] ${msg.text()}`);
	});
	await exposeSigner(page, founder);
	const { frame, close } = await openInPortal(page, realm, '/setup');

	try {
		// A window of zero keeps proposals open until their outcome is certain, so the proposal specs can finish.
		await launchThroughWizard(page, frame, realm, {
			codex: CODEX,
			symbol,
			welcome: WELCOME,
			manifesto: MANIFESTO,
			terms: TERMS,
			votingWindowDays: 0,
			snap
		});

		await test.step('the realm is launched (backend)', async () => {
			const status = await readOp(realm, 'status');
			expect(status.ok).toBe(true);
			expect(status.status).not.toBe('setup');
			const info = (await readOp(realm, 'realm_info')).realm as Record<string, unknown>;
			expect(info.name).toBe(realm.name);
			expect(info.welcome_message).toBe(WELCOME);
			expect(info.manifesto).toBe(MANIFESTO);
			expect(info.terms).toBe(TERMS);
			expect(info.accounting_currency).toBe(symbol);
		});

		// The wizard has no extension step: its launch installs the core extensions and the codex's
		// dependencies (here already installed with their frontends by e2e_standalone_realm.py).
		await test.step('every core extension and codex dependency is installed', async () => {
			const listed = await readOp(realm, 'extension_list', { from: 1, count: 500 }, founder);
			const installed = (listed.extensions as { id: string }[]).map((e) => e.id);
			const expected = Object.keys(realm.extensions ?? {});
			expect(expected, 'the ported extensions are in the realm').toEqual(
				expect.arrayContaining(['import_export', 'mundus_explorer'])
			);
			expect(installed).toEqual(expect.arrayContaining(expected));
			// No codex sends its citizens to an outside verifier (syntropia 1.1.0 dropped it): a realm that wants
			// ZK passport proofs adds passport_verification itself, as extensions-ops.spec.ts does.
			expect(installed, 'a codex installs no passport verifier').not.toContain(
				'passport_verification'
			);
		});

		await test.step('the public dashboard', async () => {
			const proceed = toolbarButton(frame, 'Continue to the public dashboard');
			// The page may leave on its own between the look and the click: the next line tells whether it left.
			if (await proceed.isVisible().catch(() => false))
				await proceed.click({ timeout: 10_000 }).catch(() => undefined);
			await expect(frame.locator('.setup-wizard')).toHaveCount(0, { timeout: 60_000 });
			await expect(frame.getByText(WELCOME).first()).toBeVisible({ timeout: 120_000 });
			// The wizard's preview shows the same words: the page must have left the setup, for good.
			expect(page.frames().map((f) => new URL(f.url(), 'about:blank').pathname)).toContain(
				'/extensions/public_dashboard'
			);
			await snap(page, 'public-dashboard');
		});
	} catch (err) {
		await snap(page, 'failure').catch(() => {});
		throw err;
	} finally {
		await close();
	}
});

test('after launch /setup sends the founder to the public dashboard', async ({ page }) => {
	const founder = founderIdentity(realm);
	await exposeSigner(page, founder);
	const { frame, close } = await openInPortal(page, realm, '/setup');
	try {
		// A launched realm sends /setup back to its dashboard.
		await expect(frame.getByText(WELCOME).first()).toBeVisible({ timeout: 120_000 });
		await expect(frame.locator('.setup-wizard__hero-cta')).toHaveCount(0);
		await snap(page, 'setup-redirects-to-dashboard');
	} finally {
		await close();
	}
	const status = await readOp(realm, 'status');
	expect(status.status).not.toBe('setup');
});

test('a second member joins through the Terms step', { tag: '@basic' }, async ({ page }) => {
	const member = memberIdentity();
	const founder = founderIdentity(realm);
	await exposeSigner(page, member);
	// The realm takes members by invitation: the second member follows a join link with the code setup made.
	const { frame, close } = await openInPortal(
		page,
		realm,
		`/join?code=${encodeURIComponent(realm.invite_code)}`
	);
	try {
		const agree = frame.locator('#join-terms-agree');
		const next = frame.getByRole('button', { name: 'Continue' });
		const terms = frame.getByTestId('join-realm-terms');
		await expect(agree).toBeVisible({ timeout: 120_000 });
		await expect(terms, 'the terms the founder wrote, as plain text').toHaveText(TERMS, { useInnerText: true });
		await expect(next, 'Continue waits for the terms to be accepted').toBeDisabled();
		await snap(page, 'terms');
		await agree.check();
		await expect(next).toBeEnabled();
		await next.click();

		// A button still disabled would make the click wait out the whole test.
		const join = frame.getByRole('button', { name: 'Join Realm' });
		await expect(join).toBeEnabled({ timeout: 60_000 });
		const changed = `${TERMS}\n\n3. Added while someone was joining.`;
		// Launched, the realm decides its terms by a vote: the founder is its only member so far.
		const action = { op: 'realm_configure', args: { terms: changed } };
		const { proposal } = await runOp(realm, 'proposal_create', { title: 'New terms', action }, founder);
		await runOp(realm, 'proposal_vote', { proposal, choice: 'yes' }, founder);
		await expect
			.poll(async () => ((await readOp(realm, 'realm_info')).realm as { terms: string }).terms, {
				message: 'the vote changed the terms',
				timeout: 60_000
			})
			.toBe(changed);
		await join.click();
		await expect(frame.getByText('The terms changed in the meantime.')).toBeVisible({ timeout: 120_000 });
		await expect(terms).toHaveText(changed, { useInnerText: true });
		await expect(agree, 'the new terms are not accepted yet').not.toBeChecked();
		expect((await readOp(realm, 'terms_accepted', { user: member.getPrincipal().toText() }, founder)).sha256).toBe('');
		await snap(page, 'terms-changed');
		await agree.check();
		await next.click();
		await join.click();
		await expect(frame.getByText(/You've successfully joined the realm/)).toBeVisible({
			timeout: 120_000
		});

		await expect
			.poll(async () => (await readOp(realm, 'me', {}, member)).user, {
				message: 'the second member is in the realm',
				timeout: 120_000,
				intervals: [2_000]
			})
			.toBeTruthy();
		const user = member.getPrincipal().toText();
		const accepted = await readOp(realm, 'terms_accepted', { user }, member);
		expect(accepted.text, 'the realm keeps what the member accepted').toBe(changed);
		expect(Number(accepted.accepted_at)).toBeGreaterThan(0);
		await snap(page, 'joined');
	} finally {
		await close();
	}
});

// Text that means a page is still loading, or that it failed, in the realm or in an extension's own iframe.
const LOADING = /\bLoading\b[^\n]{0,40}\.\.\.|\bLoading\b[^\n]{0,40}…/i;
const BROKEN =
	/Failed to load|could not be (listed|loaded)|call it with run|has no backend|is not available to you|is not a function|not declared|is not a read operation|unknown operation|Cannot read propert|Something went wrong|SDK version mismatch|\bundefined\b|\bNaN\b|\[object Object\]/i;

async function pageTexts(page: Page): Promise<string[]> {
	return Promise.all(
		page
			.frames()
			.filter((f) => f !== page.mainFrame())
			.map((f) => f.evaluate(() => document.body?.innerText ?? '').catch(() => ''))
	);
}

// The startup splash (#app-splash) or a "Loading..." text in the realm or an extension's iframe.
async function stillLoading(page: Page): Promise<boolean> {
	const splash = await Promise.all(
		page.frames().map((f) =>
			f
				.locator('#app-splash')
				.isVisible()
				.catch(() => false)
		)
	);
	return splash.some(Boolean) || (await pageTexts(page)).some((t) => LOADING.test(t));
}

async function settle(page: Page, timeout = 45_000): Promise<boolean> {
	for (const end = Date.now() + timeout; Date.now() < end; await page.waitForTimeout(1_000)) {
		if (!(await stillLoading(page))) return true;
	}
	return false;
}

// Playwright's tracer (trace: 'retain-on-failure' in the config) injects its snapshot script into every frame, and
// Chromium logs this when the frame is sandboxed without allow-scripts, as the journal's printable sheet is. It is the
// tracer's script, not the page's: the journal extension's own tests check, with the trace off, that its sheet has no
// script and that its page logs no error. Only this exact text, with 'about:srcdoc' as the frame, is let through.
const TRACER_IN_SANDBOXED_SRCDOC =
	"Blocked script execution in 'about:srcdoc' because the document's frame is sandboxed and the 'allow-scripts' permission is not set.";

function collectErrors(page: Page): string[] {
	const errors: string[] = [];
	page.on('console', (msg) => {
		if (msg.type() === 'error' && msg.text() !== TRACER_IN_SANDBOXED_SRCDOC)
			errors.push(`console: ${msg.text()}`);
	});
	page.on('pageerror', (err) => errors.push(`page error: ${err.message}`));
	return errors;
}

// Chromium reports a change of the host's network (a Docker veth coming or going, Wi-Fi) as a failed request.
const NETWORK_CHANGED = /net::ERR_NETWORK_CHANGED/;

// Waits for the page to load, screenshots it, and soft-fails on loading, error text or console errors.
// A page whose only errors are host network changes loads once more before it is judged.
async function checkPage(page: Page, label: string, shot: string, errors: string[]) {
	let loaded = await settle(page);
	if (errors.length && errors.every((e) => NETWORK_CHANGED.test(e))) {
		errors.length = 0;
		await page.reload();
		loaded = await settle(page);
	}
	await page.waitForTimeout(1_500);
	await snap(page, shot.replace(/[^a-z0-9]+/gi, '-').replace(/^-|-$/g, ''));
	expect.soft(loaded, `${label}: finishes loading`).toBe(true);
	const broken = (await pageTexts(page))
		.flatMap((t) => t.split('\n'))
		.filter((line) => BROKEN.test(line));
	expect.soft(broken, `${label}: error text on the page`).toEqual([]);
	expect.soft([...errors], `${label}: console errors`).toEqual([]);
}

test('every installed extension opens without errors', async ({ page }) => {
	const ids = Object.keys(realm.extensions ?? {});
	test.setTimeout((5 + ids.length) * 60 * 1000);
	expect(ids.length, 'realm.json lists the installed extensions').toBeGreaterThan(0);
	await exposeSigner(page, founderIdentity(realm));
	const errors = collectErrors(page);
	for (const id of ids) {
		await test.step(`/extensions/${id}`, async () => {
			errors.length = 0;
			const { frame, close } = await openInPortal(page, realm, `/extensions/${id}`);
			try {
				// Mounted, or redirected to a realm page (e.g. notifications -> /messages).
				await expect
					.poll(
						async () => {
							if (await reloadIfInterrupted(page, frame)) return 'waiting';
							if (await frame.locator(`[data-extension-id="${id}"]`).count()) return 'mounted';
							const f = page.frames().find((x) => x.url().startsWith(realm.realm_url));
							const path = f ? new URL(f.url()).pathname : '';
							return path && !path.startsWith(`/extensions/${id}`)
								? `redirected to ${path}`
								: 'waiting';
						},
						{ message: `${id} opens`, timeout: 120_000, intervals: [1_000] }
					)
					.not.toBe('waiting')
					.catch(async (error) => {
						throw new Error(`${id} did not open; ${await realmShows(frame)}`, { cause: error });
					});
				await checkPage(page, id, `extension-${id}`, errors);
				const denied = await frame.getByText(/access denied|you don't have permission/i).count();
				expect.soft(denied, `${id}: open to the founder`).toBe(0);
			} finally {
				await close();
			}
		});
	}
});

test('every sidebar page of the launched realm loads without errors', async ({ page }) => {
	test.setTimeout(30 * 60 * 1000);
	const founder = founderIdentity(realm);
	await exposeSigner(page, founder);
	const errors = collectErrors(page);

	const portal: { current?: Awaited<ReturnType<typeof openInPortal>> } = {};
	// The sidebar folds its sections again after each navigation.
	// A refold mid-loop leaves the next target inside a closed (inert) section: retry from the top.
	async function unfold(sidebar: Locator) {
		const folded = sidebar.locator('.fold-summary[aria-expanded="false"]');
		for (let attempt = 0; (await folded.count()) > 0; attempt++) {
			if (attempt >= 40) throw new Error('the sidebar keeps folding its sections');
			await folded
				.first()
				.click({ timeout: 5_000 })
				.catch(() => {});
		}
	}
	// Opens the realm at / with every sidebar section unfolded; again after a page that loses the sidebar.
	async function openSidebar() {
		await portal.current?.close();
		portal.current = await openInPortal(page, realm, '/');
		// / sends a signed-in member on to the home extension, which refolds the sidebar.
		await expect
			.poll(
				() => {
					const f = page.frames().find((x) => x.url().startsWith(realm.realm_url));
					return f ? new URL(f.url()).pathname : '/';
				},
				{ message: 'the realm leaves / for its home page', timeout: 120_000, intervals: [500] }
			)
			.not.toBe('/');
		const sidebar = portal.current.frame.locator('aside').filter({ visible: true }).first();
		// Signed in (the ME section) and done loading the realm's extension menu.
		await expect(sidebar.locator('nav a[href="/identities"]')).toBeVisible({ timeout: 120_000 });
		await expect(sidebar.locator('nav .animate-spin')).toHaveCount(0, { timeout: 120_000 });
		await expect(
			sidebar
				.locator('nav a[href^="/extensions/"]:not([href="/extensions/public_dashboard"])')
				.first()
		).toBeAttached({ timeout: 120_000 });
		await unfold(sidebar);
		return sidebar;
	}

	try {
		let sidebar = await openSidebar();
		const links = await sidebar
			.locator('nav a[href]')
			.evaluateAll((as) =>
				as.map((a) => ({ href: a.getAttribute('href')!, label: (a.textContent ?? '').trim() }))
			);
		const pages = [...new Map(links.map((l) => [l.href, l])).values()];
		expect(pages.length, 'the sidebar lists pages').toBeGreaterThan(0);
		console.log(`sidebar: ${pages.map((p) => `${p.label} (${p.href})`).join(', ')}`);

		for (const { href, label } of pages) {
			await test.step(`${label} (${href})`, async () => {
				let link = sidebar.locator(`nav a[href="${href}"]`).first();
				errors.length = 0;
				await unfold(sidebar).catch(() => {});
				// A page can drop or cover the sidebar: then start again from the realm's home.
				if (
					!(await link.click({ timeout: 10_000 }).then(
						() => true,
						() => false
					))
				) {
					sidebar = await openSidebar();
					link = sidebar.locator(`nav a[href="${href}"]`).first();
					errors.length = 0;
					await link.click({ timeout: 30_000 });
				}
				await checkPage(page, label, `sidebar-${href}`, errors);
			});
		}
	} finally {
		await portal.current?.close();
	}
});
