// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const poa = vi.hoisted(() => ({
	acceptDelegation: vi.fn(async () => ({ success: true })),
	grantDelegation: vi.fn(async () => ({ success: true, data: { status: 'active' } }))
}));

vi.mock('$lib/canisters', () => ({ backend: {}, quarterBackend: {} }));
vi.mock('$lib/stores/auth', async () => {
	const { writable } = await import('svelte/store');
	return { isAuthenticated: writable(true), principal: writable('alice') };
});
vi.mock('$lib/stores/delegation.js', async () => {
	const { writable } = await import('svelte/store');
	const realm = { read: async () => ({ ok: true, actions: [], next: null }), run: async () => ({ ok: true }) };
	return {
		...poa,
		resolveDelegationRealm: async () => realm,
		loadDelegations: async () => {},
		loadDelegationGroups: async () => [
			{ id: 'vote', label: 'Vote for me', summary: '', risk: '', longest: 365 * 86400, confirms: false }
		],
		revokeDelegation: async () => ({ success: true }),
		revokeAllDelegations: async () => ({ success: true, data: { revoked: 0 } }),
		loadDelegationActivity: async () => ({ ok: true, events: [], next: null }),
		memberNickname: async () => '',
		delegationsAsGrantor: writable([]),
		delegationsAsDelegate: writable([]),
		requestsToMe: writable([]),
		pendingDelegations: writable([
			{
				id: 'D-7',
				grantor: 'bob',
				delegate: 'alice',
				label: 'Bob',
				description: '',
				scope: { groups: ['vote'] },
				status: 'pending',
				starts_at: 0,
				expires_at: 4_000_000_000
			}
		])
	};
});

import { page } from '$app/stores';
import { bootI18n } from '$lib/i18n/boot';
import { delegationLink } from '$lib/utils/delegationLinks';
import Page from '../../../routes/(sidebar)/delegations/+page.svelte';

const at = (search: string) =>
	page.set({ params: {}, url: new URL(`http://localhost/delegations${search}`) } as never);
const opened = async () => {
	render(Page);
	await screen.findByRole('heading', { level: 1 });
	await screen.findByText('Bob');
};

beforeEach(() => {
	bootI18n();
	poa.acceptDelegation.mockClear();
	poa.grantDelegation.mockClear();
	Element.prototype.scrollIntoView = vi.fn();
});
afterEach(() => cleanup());

describe('delegationLink', () => {
	it('names the screen a link opens, and nothing else', () => {
		expect(delegationLink(new URLSearchParams('accept=D-7'))).toEqual({ section: 'poa-pending', accept: 'D-7' });
		expect(delegationLink(new URLSearchParams('delegate=x&groups=vote,money&hours=8760'))).toEqual({
			section: 'poa-grant'
		});
		expect(delegationLink(new URLSearchParams(''))).toBeNull();
	});
});

describe('a link to the power of attorney page', () => {
	it('?accept= shows the grant waiting for the member, and accepts it only on their click', async () => {
		at('?accept=D-7');
		await opened();
		await new Promise((r) => setTimeout(r, 0));
		expect(poa.acceptDelegation).not.toHaveBeenCalled();
		const item = (await screen.findByText('Bob')).closest('li')!;
		expect(item.getAttribute('aria-current')).toBe('true');
		await fireEvent.click(screen.getByRole('button', { name: 'Accept' }));
		await waitFor(() => expect(poa.acceptDelegation).toHaveBeenCalledWith('D-7'));
	});

	it('?accept= for a grant not waiting for the member says so, and accepts nothing', async () => {
		at('?accept=D-99');
		await opened();
		expect((await screen.findByRole('alert')).textContent).toContain('not waiting for you');
		expect(poa.acceptDelegation).not.toHaveBeenCalled();
	});

	it('?delegate= opens the grant form with nothing filled in, and grants nothing', async () => {
		at('?delegate=stranger-principal&name=Tax%20office&groups=vote&hours=8760');
		await opened();
		const form = document.getElementById('poa-grant')!;
		const filled = [...form.querySelectorAll('input[type="text"], input:not([type]), textarea')].map(
			(el) => (el as HTMLInputElement).value
		);
		expect(filled.every((value) => value === '')).toBe(true);
		expect([...form.querySelectorAll('input[type="checkbox"]')].some((el) => (el as HTMLInputElement).checked)).toBe(
			false
		);
		expect(form.textContent).not.toContain('stranger-principal');
		expect(poa.grantDelegation).not.toHaveBeenCalled();
	});
});
