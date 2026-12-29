// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';

const realm = vi.hoisted(() => ({ read: vi.fn(), run: vi.fn() }));
const auth = vi.hoisted(() => ({ settleAuthSession: vi.fn() }));
vi.mock('$lib/auth', () => auth);
vi.mock('$lib/canisters', () => ({ backendReady: Promise.resolve() }));
vi.mock('$lib/realm', () => ({
	quarter: realm,
	must: async (reply: Promise<any>) => {
		const r = await reply;
		if (!r.ok) throw new Error(r.error);
		return r;
	}
}));

import { page } from '$app/stores';
import { isAuthenticated } from '$lib/stores/auth';
import { bootI18n } from '$lib/i18n/boot';
import Page from '../../routes/(sidebar)/pay/+page.svelte';

const pay_to = { owner: 'rrrrr-rr', subaccount: '00ff' };
const test = { id: 'INV-1', amount: '5000000042', symbol: 'TEST', decimals: 8, reason: 'Deposit', pay_to };
const open = (invoice: string) => {
	(page as any).set({ url: new URL(`https://realm.example/pay?invoice=${invoice}`), params: {} });
	render(Page);
};

beforeAll(async () => {
	await bootI18n();
});
beforeEach(() => {
	realm.read.mockReset();
	isAuthenticated.set(false);
	auth.settleAuthSession.mockImplementation(async () => isAuthenticated.set(true));
	const invoices = [{ ...test, page: 'https://test.money/' }, { ...test, id: 'INV-2', symbol: 'ckBTC', page: '' }];
	realm.read.mockResolvedValue({ ok: true, invoices });
});
afterEach(cleanup);

it('shows what the invoice asks and links to the test money page with the payment filled in', async () => {
	open('INV-1');
	const link = (await screen.findByRole('button', { name: 'Open the test money page' })) as HTMLAnchorElement;
	expect(link.href).toBe('https://test.money/?to=rrrrr-rr&subaccount=00ff&amount=50.00000042');
	expect([link.target, link.rel]).toEqual(['_blank', 'noopener noreferrer']);
	expect(screen.getByText('50.00000042 TEST for: Deposit')).toBeTruthy();
});

it.each(['INV-2', 'INV-9'])('offers no link for %s, in real money or of somebody else', async (invoice) => {
	open(invoice);
	expect(await screen.findByText(/not in test money, or it is not yours/)).toBeTruthy();
	expect(screen.queryByRole('button', { name: 'Open the test money page' })).toBeNull();
});

it('says why the realm refused to list the invoices', async () => {
	realm.read.mockResolvedValue({ ok: false, error: 'you are not a member' });
	open('INV-1');
	expect((await screen.findByRole('alert')).textContent).toBe('you are not a member');
});

it('waits until it is known who is visiting before it reads', async () => {
	let settled = () => {};
	auth.settleAuthSession.mockReturnValue(new Promise<void>((resolve) => (settled = resolve)));
	open('INV-1');
	await new Promise((resolve) => setTimeout(resolve));
	expect(realm.read).not.toHaveBeenCalled();
	isAuthenticated.set(true);
	settled();
	expect(await screen.findByRole('button', { name: 'Open the test money page' })).toBeTruthy();
});

it('asks a signed-out visitor to sign in, and to come back here', async () => {
	auth.settleAuthSession.mockResolvedValue(undefined);
	open('INV-1');
	const link = (await screen.findByRole('button', { name: 'Sign in' })) as HTMLAnchorElement;
	expect(link.getAttribute('href')).toBe('/join?next=%2Fpay%3Finvoice%3DINV-1');
	expect(realm.read).not.toHaveBeenCalled();

	isAuthenticated.set(true); // signed in meanwhile, in the portal
	expect(await screen.findByRole('button', { name: 'Open the test money page' })).toBeTruthy();
});

it.each(['paid', 'cancelled'])('offers no link for an invoice that is %s', async (status) => {
	realm.read.mockResolvedValue({ ok: true, invoices: [{ ...test, page: 'https://test.money/', status }] });
	open('INV-1');
	expect(await screen.findByText(/there is nothing to pay/)).toBeTruthy();
	expect(screen.queryByRole('button', { name: 'Open the test money page' })).toBeNull();
});

it('looks for the invoice in every page of the list', async () => {
	realm.read.mockResolvedValueOnce({ ok: true, invoices: [{ ...test, id: 'INV-0' }], next: 101 });
	realm.read.mockResolvedValueOnce({ ok: true, invoices: [{ ...test, page: 'https://test.money/' }], next: null });
	open('INV-1');
	expect(await screen.findByRole('button', { name: 'Open the test money page' })).toBeTruthy();
	expect(realm.read.mock.calls).toEqual([
		['my_invoices', { count: 100 }],
		['my_invoices', { count: 100, from: 101 }]
	]);
});

it('forgets an error, and the invoice of whoever was here before, at the next sign-in', async () => {
	auth.settleAuthSession.mockRejectedValueOnce(new Error('the portal did not answer'));
	open('INV-1');
	expect((await screen.findByRole('alert')).textContent).toBe('the portal did not answer');
	isAuthenticated.set(true);
	expect(await screen.findByRole('button', { name: 'Open the test money page' })).toBeTruthy();
	expect(screen.queryByRole('alert')).toBeNull();

	isAuthenticated.set(false);
	realm.read.mockReturnValue(new Promise(() => {}));
	await screen.findByRole('button', { name: 'Sign in' });
	isAuthenticated.set(true);
	await vi.waitUntil(() => realm.read.mock.calls.length === 2);
	expect(screen.queryByRole('button', { name: 'Open the test money page' })).toBeNull();
});

it.each([
	['invoice', { ok: true, invoices: [{ ...test, page: 'https://test.money/' }] }],
	['error', { ok: false, error: 'you are not a member' }]
])('ignores the %s that arrives late for somebody who has signed out', async (_what, late) => {
	const answers: ((reply: unknown) => void)[] = [];
	realm.read.mockImplementation(() => new Promise((resolve) => answers.push(resolve)));
	open('INV-1');
	await vi.waitUntil(() => answers.length === 1);
	isAuthenticated.set(false);
	await screen.findByRole('button', { name: 'Sign in' });
	isAuthenticated.set(true);
	await vi.waitUntil(() => answers.length === 2);
	answers[1]({ ok: true, invoices: [] });
	expect(await screen.findByText(/not in test money, or it is not yours/)).toBeTruthy();
	answers[0](late);
	await new Promise((resolve) => setTimeout(resolve));
	expect(screen.getByText(/not in test money, or it is not yours/)).toBeTruthy();
	expect(screen.queryByRole('alert')).toBeNull();
});
