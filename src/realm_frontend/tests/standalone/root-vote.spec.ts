// Who decides for the root department, on the realm wizard.spec.ts launched (the founder and a second member in it)
// and proposals.spec.ts made the founder an administrator of:
//   scripts/e2e_ui.sh --project=root-vote
//
// The other specs run with one officer deciding for the root: scripts/e2e_standalone_realm.py chooses it in setup,
// and proposals.spec.ts has the members vote it back after the launch, where the codex puts the root to a vote.
// This one puts the root to a vote of all members: a root call made on a page is proposed and the page says so, one
// yes of the two members leaves it open, the second carries it out, and a call the members vote against changes
// nothing. It ends by voting the root back to one officer, for the specs after it. The wizard set the voting window
// to zero, so a proposal closes as soon as its outcome is certain.
import { expect, test } from '@playwright/test';
import type { Ed25519KeyIdentity } from '@icp-sdk/core/identity';
import { openExtension } from './fixtures/extension';
import { done } from './fixtures/ops';
import {
	founderIdentity,
	loadRealm,
	memberIdentity,
	readOp,
	runOp,
	type StandaloneRealm
} from './fixtures/realm';
import { snap } from './fixtures/snap';

let realm: StandaloneRealm;
// Titles are told apart by run.
const RUN = Date.now().toString(36);
const ROOT = 'Administration';
// The setup wizard's two choices for the root: one officer decides, or a vote of all members (a policy that counts
// the votes cast is always a vote, at 1 of 1 too).
const ONE_OFFICER = { m: 1, n: 1 };
const ALL_MEMBERS = { m: 1, n: 1, threshold_of: 'cast' };
// The voters: the two members this spec holds the keys of, which is every member at this point of the run.
const founder = () => founderIdentity(realm);
const member = memberIdentity();

test.describe.configure({ mode: 'serial' });

test.beforeAll(() => {
	realm = loadRealm();
});

test.afterAll(async () => {
	// The specs after this one need one officer deciding for the root, also when a test above stopped early.
	if ((await rootPolicy()).threshold_of === 'cast') await backToOneOfficer();
});

async function rootPolicy(): Promise<Record<string, unknown>> {
	const reply = await readOp(realm, 'department_get', { department: ROOT }, founder());
	return (reply.department as { policy: Record<string, unknown> }).policy;
}

async function proposal(id: string): Promise<{ status: string; eligible: number }> {
	const reply = await readOp(realm, 'proposal_get', { proposal: id }, founder());
	return {
		status: (reply.proposal as { status: string }).status,
		eligible: reply.eligible as number
	};
}

async function vote(id: string, who: Ed25519KeyIdentity, choice: 'yes' | 'no'): Promise<string> {
	await done(realm, 'proposal_vote', { proposal: id, choice }, who);
	return (await proposal(id)).status;
}

async function welcome(): Promise<string> {
	return ((await readOp(realm, 'realm_info')).realm as { welcome_message: string }).welcome_message;
}

/** Both members vote the root back to one officer, by a realm-wide proposal. */
async function backToOneOfficer() {
	const action = { op: 'department_set_policy', args: { department: ROOT, ...ONE_OFFICER } };
	const filed = await done(
		realm,
		'proposal_create',
		{ title: `One officer decides for the root ${RUN}`, action },
		founder()
	);
	const id = filed.proposal as string;
	expect(await vote(id, founder(), 'yes'), 'one yes of two leaves it open').toBe('voting');
	expect(await vote(id, member, 'yes'), 'the second yes carries it out').toBe('executed');
}

let proposed = '';
let wanted = '';

test('one officer puts the root to a vote of all members', async () => {
	expect(await rootPolicy(), 'one officer decides, as setup chose').not.toHaveProperty(
		'threshold_of'
	);
	await done(realm, 'department_set_policy', { department: ROOT, ...ALL_MEMBERS }, founder());
	expect((await rootPolicy()).threshold_of).toBe('cast');
});

test('a root call made on a page is proposed, and the page says so', async ({ page }) => {
	const before = await welcome();
	wanted = `The members agreed on this welcome ${RUN}`;
	const { app, frame, close } = await openExtension(page, realm, founder(), 'realm_settings');
	try {
		await app.locator('#rs-welcome').fill(wanted);
		await app.getByRole('button', { name: 'Save Settings' }).click();
		await frame.getByRole('button', { name: 'Continue' }).click();
		const said = app.getByText(/Submitted as proposal P-\d+/).first();
		await expect(said).toBeVisible({ timeout: 60_000 });
		proposed = (await said.textContent())!.match(/P-\d+/)![0];
		await snap(page, 'proposed');
	} finally {
		await close();
	}
	expect(await welcome(), 'nothing changes before the vote').toBe(before);
	expect(await proposal(proposed)).toEqual({ status: 'voting', eligible: 2 });
});

test('one yes of the two members leaves it open', async () => {
	expect(await vote(proposed, founder(), 'yes')).toBe('voting');
	expect(await welcome()).not.toBe(wanted);
});

test('the last yes it needs carries it out', async () => {
	expect(await vote(proposed, member, 'yes')).toBe('executed');
	expect(await welcome()).toBe(wanted);
});

test('a root call the members vote against changes nothing', async () => {
	const reply = await runOp(
		realm,
		'realm_configure',
		{ welcome_message: `Not this one ${RUN}` },
		founder()
	);
	expect(reply.requires_vote, 'the call is proposed').toBe(true);
	expect(await vote(reply.proposal as string, member, 'no'), 'one no of two decides it').toBe(
		'rejected'
	);
	expect(await welcome()).toBe(wanted);
});

test('the members vote the root back to one officer', async () => {
	await backToOneOfficer();
	expect(await rootPolicy()).not.toHaveProperty('threshold_of');
});
