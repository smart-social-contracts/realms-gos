// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeAll, expect, it, vi } from 'vitest';
import { bootI18n } from '$lib/i18n/boot';
import { catalogTokenOptions, CUSTOM_TOKEN_ID } from '$lib/setup/sharedTokens';
import TokenChoiceList from './TokenChoiceList.svelte';

const TEST = { symbol: 'TEST', name: 'Test money', ledger: 'ttttt-tt', monetary: false };
const REAL = [
	{ symbol: 'ckBTC', ledger: 'bbbbb-bb', monetary: true },
	{ symbol: 'ckUSDC', ledger: 'ccccc-cc', monetary: true }
];
const headings = () => screen.getAllByRole('heading').map((h) => h.textContent);
const radio = (name: RegExp) => screen.getByRole('radio', { name }) as HTMLInputElement;

function show(tokens: Parameters<typeof catalogTokenOptions>[0], monetaryDisabled = false) {
	const onSelect = vi.fn();
	render(TokenChoiceList, { options: catalogTokenOptions(tokens), selectedId: 'TEST', monetaryDisabled, onSelect });
	return onSelect;
}

beforeAll(async () => {
	await bootI18n();
});
afterEach(cleanup);

it('keeps test money apart from real money, which its host does not offer', async () => {
	const onSelect = show([...REAL.map((token) => ({ ...token, available: false })), TEST]);
	expect(headings()).toEqual(['Test money', 'Real money: not available in Alpha', 'Your own token']);
	expect(radio(/Test money \(TEST\)/).checked).toBe(true);
	expect(screen.getByText('No real value. For trying things out.')).toBeTruthy();
	expect([radio(/ckBTC/).disabled, radio(/ckUSDC/).disabled]).toEqual([true, true]);
	expect(screen.getByRole('note').textContent).toContain("Don't use real money during Alpha");
	await fireEvent.click(radio(/Custom token/));
	expect(onSelect).toHaveBeenCalledWith(CUSTOM_TOKEN_ID);
});

it('greys real money out where the realm disables it', () => {
	show([...REAL, TEST], true);
	expect(radio(/ckBTC/).disabled).toBe(true);
	expect(radio(/Test money/).disabled).toBe(false);
});

it('offers real money, without a warning, where nobody disables it', () => {
	show(REAL);
	expect(headings()).toEqual(['Real money', 'Your own token']);
	expect(radio(/ckBTC/).disabled).toBe(false);
	expect(screen.queryByRole('note')).toBeNull();
});
