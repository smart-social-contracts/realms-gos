// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { get } from 'svelte/store';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { tryQuarter } = vi.hoisted(() => ({ tryQuarter: vi.fn() }));
vi.mock('$lib/utils/federatedMembership', () => ({ tryQuarter }));

import { bootI18n } from '$lib/i18n/boot';
import { saveOnDevice } from '$lib/homeQuarter';
import { endQuarterSearch, quarterAsked, quarterSearch, startQuarterSearch, type QuarterRef } from '$lib/stores/quarterSearch';
import QuarterSearch from './QuarterSearch.svelte';

const quarter = (index: number, name: string): QuarterRef => ({ id: `id-${index}`, index, name, is_capital: index === 0 });
const CITY = [quarter(0, 'Ciutat Vella'), quarter(1, 'Russafa'), quarter(2, 'Sant Antoni'), quarter(3, 'Sant Isidre')];

beforeEach(() => {
	bootI18n();
	tryQuarter.mockReset();
	saveOnDevice.set(true);
	startQuarterSearch(CITY);
	quarterAsked();
});
afterEach(() => cleanup());

const text = () => screen.getByTestId('quarter-search').textContent ?? '';
async function name(quarterName: string) {
	await fireEvent.input(screen.getByPlaceholderText('Name or number'), { target: { value: quarterName } });
	await fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
	await new Promise((r) => setTimeout(r, 0));
}

describe('the search for the visitor’s quarter', () => {
	it('says what is going on, how far it is and why it takes time', async () => {
		render(QuarterSearch);
		expect(text()).toContain('Looking for your quarter');
		expect(text()).toContain('1 of 4 quarters asked');
		expect(text()).toContain('no central list');
		quarterSearch.update((s) => ({ ...s, asked: 3 }));
		await new Promise((r) => setTimeout(r, 0));
		expect(text()).toContain('3 of 4 quarters asked');
		expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('3');
	});

	it('asks the quarter the visitor names, and reports that it knows them', async () => {
		tryQuarter.mockResolvedValue('member');
		const onfound = vi.fn();
		render(QuarterSearch, { onfound });
		await name('russafa');
		expect(tryQuarter).toHaveBeenCalledWith(CITY[1]);
		expect(onfound).toHaveBeenCalledOnce();
	});

	it('says when that quarter does not know them or does not answer', async () => {
		const onfound = vi.fn();
		render(QuarterSearch, { onfound });
		tryQuarter.mockResolvedValueOnce('stranger');
		await name('1');
		expect(text()).toContain('Russafa does not know you.');
		tryQuarter.mockRejectedValueOnce(new Error('offline'));
		await name('1');
		expect(text()).toContain('Russafa did not answer.');
		expect(onfound).not.toHaveBeenCalled();
	});

	it('asks nobody when the name fits no quarter, or several', async () => {
		render(QuarterSearch);
		await name('Madrid');
		expect(text()).toContain('No quarter is called “Madrid”.');
		await name('sant');
		expect(text()).toContain('Sant Antoni, Sant Isidre');
		expect(tryQuarter).not.toHaveBeenCalled();
	});

	it('before a search: the question, "save" ticked, and the way to have every quarter asked', async () => {
		endQuarterSearch();
		const onsearch = vi.fn();
		render(QuarterSearch, { onsearch });
		expect(text()).not.toContain('Looking for your quarter');
		expect(screen.getByPlaceholderText('Name or number')).toBeTruthy();
		const save = screen.getByRole('checkbox', { name: 'Save my quarter on this device' }) as HTMLInputElement;
		expect(save.checked).toBe(true);
		await fireEvent.click(save);
		expect(get(saveOnDevice)).toBe(false);
		await fireEvent.click(screen.getByRole('button', { name: /I don't know it/ }));
		expect(onsearch).toHaveBeenCalledOnce();
		expect(tryQuarter).not.toHaveBeenCalled();
	});

	it('does not offer a second search while one runs, nor to name a quarter when all are asked anyway', () => {
		render(QuarterSearch, { onsearch: vi.fn(), naming: false });
		expect(screen.queryByRole('button')).toBeNull();
		expect(screen.queryByRole('checkbox')).toBeNull();
		expect(text()).toContain('1 of 4 quarters asked');
	});
});
