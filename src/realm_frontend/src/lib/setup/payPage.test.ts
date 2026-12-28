// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/svelte';
import { afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';

const realm = vi.hoisted(() => ({ read: vi.fn(), run: vi.fn() }));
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
