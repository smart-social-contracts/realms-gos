// A realm that takes the Agora codex, from the wizard to its first payments, filmed for people to watch:
//   E2E_CODEX=agora scripts/e2e_ui.sh --project=film
// Each test is one scene and one video, with a caption over the page. Every payment is read back from the token
// ledger. The steps nobody needs to watch (a tenth vote like the nine before) are calls to the realm's operations.
import { createHash } from 'node:crypto';
import { expect, test, type BrowserContext, type FrameLocator, type Page } from '@playwright/test';
import { Ed25519KeyIdentity } from '@icp-sdk/core/identity';
import { openExtension } from './fixtures/extension';
import { balanceOf, mint } from './fixtures/ledger';
import { done, type Reply } from './fixtures/ops';
import {
	exposeSigner,
	founderIdentity,
	loadRealm,
	openInPortal,
	readOp,
	runOp,
	type StandaloneRealm
} from './fixtures/realm';
import { submitProposal, voteYes } from './fixtures/voting';
import { LAUNCH_TIMEOUT, launchThroughWizard, toolbarButton } from './fixtures/wizard';

const CODEX = process.env.E2E_CODEX || 'agora';
const SYMBOL = 'E2E';
const UNIT = 100_000_000n;
const CODE = 'AGORA-2026';
const WELCOME = 'Welcome to Agora, a parliamentary democracy.';
const MANIFESTO =
	'Parliament decides, the Government governs, the judges judge, and the members vote.';

const PARLIAMENT = ['Sara', 'Rosa', 'Raul', 'Rita']; // four of its six seats: enough to decide
const SEATS: Record<string, { department: string; position: string; salary: bigint }> = {
	Sara: { department: 'Parliament', position: 'parliament.speaker', salary: 5000n },
	Rosa: { department: 'Parliament', position: 'parliament.representative', salary: 4000n },
	Raul: { department: 'Parliament', position: 'parliament.representative', salary: 4000n },
	Rita: { department: 'Parliament', position: 'parliament.representative', salary: 4000n },
	Pablo: { department: 'Government', position: 'government.prime_minister', salary: 5000n },
	Tina: { department: 'Economy', position: 'economy.treasurer', salary: 4500n },
	Julia: { department: 'Justice', position: 'justice.judge', salary: 5000n }
};
const FUNDS = ['DEPT-PARLIAMENT', 'DEPT-GOVERNMENT', 'DEPT-ECONOMY', 'DEPT-JUSTICE'];
const EVERYONE = ['Founder', ...Object.keys(SEATS), 'Carl'];

let realm: StandaloneRealm;
test.beforeAll(() => {
	realm = loadRealm();
});
// One scene leaves the realm as the next one needs it.
test.describe.configure({ mode: 'serial' });

function person(name: string): Ed25519KeyIdentity {
	if (name === 'Founder') return founderIdentity(realm);
	return Ed25519KeyIdentity.generate(
		new Uint8Array(createHash('sha256').update(`film ${name}`).digest())
	);
}
const idOf = (name: string) => person(name).getPrincipal().toText();
const purse = (name: string) => balanceOf(realm, { owner: idOf(name) });
const tokens = (amount: bigint) =>
	`${(Number(amount) / Number(UNIT)).toLocaleString('en-US')} ${SYMBOL}`;

// --- the film ---------------------------------------------------------------------------------------

function drawCaption(text: string) {
	let bar = document.getElementById('film-caption');
	if (!bar) {
		bar = document.createElement('div');
		bar.id = 'film-caption';
		bar.style.cssText =
			'position:fixed;top:0;left:0;right:0;height:64px;z-index:9;display:flex;align-items:center;' +
			'justify-content:center;padding:0 32px;background:#111827;color:#fff;text-align:center;' +
			'font:600 21px/1.25 system-ui,sans-serif';
		document.body.appendChild(bar);
		document.body.style.paddingTop = '64px';
		document.body.style.boxSizing = 'border-box';
	}
	bar.textContent = text;
}

/** The caption the next page opens with. */
async function titled(page: Page, text: string) {
	await page.addInitScript(
		`if (window === window.top) document.addEventListener('DOMContentLoaded', () => (${drawCaption})(${JSON.stringify(text)}))`
	);
}

async function caption(page: Page, text: string, ms = 3500) {
	await page.evaluate(drawCaption, text);
	await page.waitForTimeout(ms);
}

/** A picture of what is on the screen. The other specs' snap resizes the window, which would show in the film. */
async function still(page: Page, label: string) {
	await page.waitForTimeout(1200);
	const info = test.info();
	await page.screenshot({ path: info.outputPath(`${Date.now()}-${label}.png`) });
}

async function scroll(page: Page, times: number, step = 110) {
	await page.mouse.move(760, 520);
	for (let i = 0; i < times; i++) {
		await page.mouse.wheel(0, step);
		await page.waitForTimeout(180);
	}
	await page.waitForTimeout(1200);
}

/** Films `scene` on a page of its own; the file's name keeps the order of the shots. */
async function shoot(context: BrowserContext, label: string, scene: (page: Page) => Promise<void>) {
	const page = await context.newPage();
	const name = `film-${Date.now()}-${label}.webm`;
	try {
		await scene(page);
	} finally {
		await still(page, label).catch(() => {});
		await page.close();
		await page.video()?.saveAs(test.info().outputPath(name));
	}
}

/** Films page `id` of the realm, opened by `who` under the caption `text`. */
function visit(
	context: BrowserContext,
	who: string,
	id: string,
	text: string,
	scene: (
		page: Page,
		app: Awaited<ReturnType<typeof openExtension>>['app']
	) => Promise<void> = async (page) => await page.waitForTimeout(2500)
) {
	return shoot(context, `${who}-${id}`, async (page) => {
		await titled(page, text);
		const { app, close } = await openExtension(page, realm, person(who), id);
		try {
			await page.waitForTimeout(2500);
			await scene(page, app);
		} finally {
			await still(page, `${id}-end`).catch(() => {});
			await close();
		}
	});
}

/** Films a page of the realm that is not an extension's, as `who`. */
function open(
	context: BrowserContext,
	who: string,
	path: string,
	text: string,
	scene: (page: Page, frame: FrameLocator) => Promise<void>
) {
	return shoot(context, path.slice(1), async (page) => {
		await exposeSigner(page, person(who));
		await titled(page, text);
		const { frame, close } = await openInPortal(page, realm, path);
		try {
			await scene(page, frame);
		} finally {
			await close();
		}
	});
}

// --- the realm's operations ---------------------------------------------------------------------------

async function proposalOf(id: string): Promise<Reply> {
	return (await readOp(realm, 'proposal_get', { proposal: id }, founderIdentity(realm)))
		.proposal as Reply;
}

async function castYes(id: string, names: string[]) {
	for (const name of names) {
		if ((await proposalOf(id)).status !== 'voting') return;
		await runOp(realm, 'proposal_vote', { proposal: id, choice: 'yes' }, person(name));
	}
}

async function executed(id: string): Promise<Reply> {
	await expect
		.poll(async () => (await proposalOf(id)).status, { timeout: 120_000 })
		.not.toBe('voting');
	const proposal = await proposalOf(id);
	expect(proposal.status, JSON.stringify(proposal.result)).toBe('executed');
	return proposal;
}

/** The members vote for `op`, in a vote of the whole realm. */
async function realmDecides(op: string, args: Reply, voters = EVERYONE) {
	const filed = await done<Reply>(
		realm,
		'proposal_create',
		{ title: op, action: { op, args } },
		founderIdentity(realm)
	);
	await castYes(filed.proposal as string, voters);
	return executed(filed.proposal as string);
}

async function parliamentDecides(op: string, args: Reply) {
	const filed = await done<Reply>(realm, op, args, person('Rosa'));
	await castYes(filed.proposal as string, PARLIAMENT);
	return executed(filed.proposal as string);
}

// --- the scenes -----------------------------------------------------------------------------------------

test('scene 1: the realm is formed', async ({ context }) => {
	test.setTimeout(LAUNCH_TIMEOUT + 5 * 60 * 1000);
	const says: Record<string, string> = {
		codex: 'The founder chooses its laws: the Agora codex, a parliamentary democracy',
		token: 'The currency of its treasury: a test token on a real ledger',
		branding: 'Its welcome message and its manifesto',
		languages: 'Its languages: English and Spanish',
		review: 'A last look before the launch',
		launching: 'The realm installs its extensions and the Agora codex'
	};
	const text = 'A founder forms a new realm, step by step, in the browser';
	await open(context, 'Founder', '/setup', text, async (page, frame) => {
		await launchThroughWizard(page, frame, realm, {
			codex: CODEX,
			symbol: SYMBOL,
			welcome: WELCOME,
			manifesto: MANIFESTO,
			votingWindowDays: 0,
			snap: async (shown, label) => {
				if (says[label]) await caption(shown, says[label], 2500);
				await still(shown, label);
			}
		});
		const status = await readOp(realm, 'codex_status', { count: 1 }, founderIdentity(realm));
		expect((status.codex as { id: string }).id).toMatch(new RegExp(`^${CODEX}@`));
		const proceed = toolbarButton(frame, 'Continue to the public dashboard');
		if (await proceed.isVisible().catch(() => false)) await proceed.click();
		await expect(frame.getByText(WELCOME).first()).toBeVisible({ timeout: 120_000 });
		await caption(page, 'The realm is open. This is its public web page', 4000);
		await scroll(page, 28);
	});
});

test('scene 2: its laws', async ({ context }) => {
	const text = 'The codex: the laws of this realm are code that anyone can read';
	await visit(context, 'Founder', 'codex_viewer', text, async (page, app) => {
		await expect(app.getByText('Agora').first()).toBeVisible({ timeout: 60_000 });
		await scroll(page, 30);
		await caption(page, 'Comments name the countries a rule comes from', 2500);
		await scroll(page, 30);
	});
});

test('scene 3: a citizen joins', async ({ context }) => {
	await realmDecides('role_assign', { user: idOf('Founder'), profile: 'admin' }, ['Founder']);
	await done(realm, 'invite_create', { code: CODE, max_uses: 20 }, founderIdentity(realm));
	const text = 'Carl, a citizen, joins with the invitation code he received';
	await open(context, 'Carl', '/join', text, async (page, frame) => {
		const agree = frame.locator('#join-terms-agree');
		await expect(agree).toBeVisible({ timeout: 120_000 });
		await still(page, 'terms');
		await agree.check();
		await frame.getByRole('button', { name: 'Continue' }).click();
		const code = frame.locator('#invite-code');
		await expect(code).toBeVisible({ timeout: 60_000 });
		await code.pressSequentially(CODE, { delay: 90 });
		await frame.getByRole('button', { name: 'Validate' }).click();
		await frame.locator('#display-name').pressSequentially('Carl', { delay: 90 });
		await still(page, 'code');
		await frame.getByRole('button', { name: 'Join Realm' }).click();
		await expect(frame.getByText(/You've successfully joined the realm/)).toBeVisible({
			timeout: 120_000
		});
	});
	expect((await readOp(realm, 'me', {}, person('Carl'))).user).toBeTruthy();
});

test('scene 4: Parliament takes its seats', async ({ context }) => {
	test.setTimeout(20 * 60 * 1000);
	for (const name of Object.keys(SEATS))
		await done(realm, 'realm_join', { code: CODE, nickname: name }, person(name));
	for (const [name, { department, position }] of Object.entries(SEATS)) {
		const seat = { user: idOf(name), position };
		// The members seat Parliament; once it can vote, it appoints the Government and the judges.
		if (department === 'Parliament') await realmDecides('appoint', seat);
		else await parliamentDecides('appoint', seat);
	}
	const text = 'The members voted four of them into Parliament, which appointed the others';
	await visit(context, 'Founder', 'access_manager', text, async (page, app) => {
		for (const [department, says] of [
			['Parliament', 'Parliament has 6 seats: 4 votes are needed to decide anything'],
			['Government', 'The Government, appointed by Parliament'],
			['Justice', 'Justice: here all three judges must agree']
		]) {
			await app.locator('select').first().selectOption(department);
			await caption(page, says, 2500);
			await scroll(page, 6);
			await still(page, department);
			await scroll(page, 6, -110);
		}
	});
});

test('scene 5: money arrives', async ({ context }) => {
	test.setTimeout(20 * 60 * 1000);
	await visit(context, 'Founder', 'vault', 'The treasury of the realm is empty');
	await realmDecides('treasury_configure', { config: { auto_allocate: true } });
	const drafted = await realmDecides('allocation_rule_draft', {
		source_fund: 'ROOT',
		rules: FUNDS.map((fund) => ({ fund, share: 20_000_000 }))
	});
	await realmDecides('allocation_rule_propose', { rule: (drafted.result as Reply).rule });

	// The ledger's fee is for moving the payment into the realm's own account.
	const amount = 100_000n * UNIT + 10_000n;
	const bill = await done<Reply>(
		realm,
		'invoice_create',
		{
			payer: realm.founder,
			amount: Number(amount),
			items: [{ concept: 'grant', amount: Number(amount) }]
		},
		founderIdentity(realm)
	);
	await mint(realm, bill.pay_to as { owner: string; subaccount: string }, amount);
	await done(realm, 'invoice_refresh', { invoice: bill.invoice }, founderIdentity(realm));
	expect(await balanceOf(realm, { owner: realm.realm_backend })).toBe(100_000n * UNIT);

	const text = 'A grant of 100,000 E2E arrives, split among its funds by a rule the members voted';
	await visit(context, 'Founder', 'vault', text, async (page, app) => {
		await expect(app.getByText(/100[,. ]?000/).first()).toBeVisible({ timeout: 60_000 });
		await scroll(page, 8);
	});
});

test('scene 6: the members vote a payment', async ({ context }) => {
	test.setTimeout(20 * 60 * 1000);
	const title = 'Pay Carl for repairing the school roof';
	const before = await purse('Carl');
	let id = '';
	const text = 'The founder proposes to pay Carl 250 E2E';
	await visit(context, 'Founder', 'voting', text, async (page, app) => {
		id = await submitProposal(app, {
			type: 'transaction',
			title,
			description: 'He repaired the roof of the school in December.',
			transaction: { fund: 'ROOT', token: SYMBOL, amount: String(250n * UNIT), to: idOf('Carl') }
		});
		await still(page, 'proposed');
		await caption(page, `Nobody pays alone: the members vote. Carl has ${tokens(before)}`, 3500);
		await voteYes(app, id);
		await caption(page, 'The founder votes yes', 3000);
	});
	await castYes(id, ['Tina', 'Julia', 'Pablo']);
	expect((await proposalOf(id)).status, 'four of nine votes do not decide').toBe('voting');
	expect(await purse('Carl')).toBe(before);

	const fifth = 'Three more have voted yes. Rosa casts the fifth yes of nine members';
	await visit(context, 'Rosa', 'voting', fifth, async (page, app) => {
		await voteYes(app, id);
		await executed(id);
		await expect.poll(() => purse('Carl'), { timeout: 120_000 }).toBe(before + 250n * UNIT);
		const now = tokens(await purse('Carl'));
		await caption(page, `Accepted, and paid at once. On the ledger Carl now has ${now}`, 5000);
	});
	const books = 'The payment, in the books of the treasury';
	await visit(context, 'Founder', 'vault', books, async (page) => {
		await scroll(page, 10);
		await page.waitForTimeout(2000);
	});
});

test('scene 7: Parliament opens the realm, and the salaries are paid', async ({ context }) => {
	test.setTimeout(20 * 60 * 1000);
	const stage = async () =>
		((await readOp(realm, 'realm_info')).realm as { status: string }).status;
	const filed = await done<Reply>(
		realm,
		'realm_stage_set',
		{ stage: 'beta', department: 'Parliament' },
		person('Rosa')
	);
	const id = filed.proposal as string;
	await castYes(id, ['Rosa', 'Raul', 'Rita']);
	expect(await stage(), 'three of the four votes do not decide').toBe('alpha');
	const text = 'Parliament votes on opening the realm: it has 3 of the 4 votes it needs';
	await visit(context, 'Sara', 'voting', text, async (page, app) => {
		await voteYes(app, id);
		await executed(id);
		expect(await stage()).toBe('beta');
		const says = 'Sara casts the fourth. From now on members pay a fee and officers get a salary';
		await caption(page, says, 4500);
	});

	// The codex pays the salaries by itself: nobody calls anything here.
	const names = Object.keys(SEATS);
	await expect
		.poll(
			async () => {
				const held = await Promise.all(names.map(purse));
				return names.filter((name, i) => held[i] !== SEATS[name].salary * UNIT);
			},
			{ message: 'who has not been paid', timeout: 10 * 60 * 1000, intervals: [5_000] }
		)
		.toEqual([]);
	const paid = names.map((name) => `${name} ${SEATS[name].salary.toLocaleString('en-US')}`);
	const salaries = 'The codex paid the seven salaries by itself';
	await visit(context, 'Founder', 'vault', salaries, async (page) => {
		await scroll(page, 12);
		await caption(page, `On the ledger: ${paid.join(' · ')}`, 6000);
	});

	const bills = (await readOp(realm, 'my_invoices', {}, person('Carl'))).invoices as Reply[];
	expect(bills.map((bill) => bill.reason)).toEqual(['membership']);
	const fee = 'Carl, a citizen without an office, gets his membership fee of 1 E2E';
	await visit(context, 'Carl', 'member_dashboard', fee, async (page) => await scroll(page, 10));
	const home = 'The web page of the realm, now in beta';
	await visit(context, 'Carl', 'public_dashboard', home, async (page) => await scroll(page, 24));
});
