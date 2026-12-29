import { describe, expect, it } from 'vitest';
import { isTokenChoiceSelectable, isTokenContinueDisabled, resolveDisableMonetaryTokens } from './hostTestFlags';
import { catalogTokenOptions } from '$lib/setup/sharedTokens';

describe('hostTestFlags', () => {
	it('defaults monetary tokens off on gos.earth networks', () => {
		expect(resolveDisableMonetaryTokens(undefined, 'staging')).toBe(true);
		expect(resolveDisableMonetaryTokens(undefined, 'demo')).toBe(true);
		expect(resolveDisableMonetaryTokens(undefined, 'test')).toBe(true);
		expect(resolveDisableMonetaryTokens(undefined, 'ic')).toBe(false);
		expect(resolveDisableMonetaryTokens(false, 'staging')).toBe(false);
		expect(resolveDisableMonetaryTokens(true, 'ic')).toBe(true);
	});

	it('grays out monetary catalog tokens only when they are disabled', () => {
		expect(isTokenChoiceSelectable({ monetary: true, available: true }, true)).toBe(false);
		expect(isTokenChoiceSelectable({ monetary: true, available: true }, false)).toBe(true);
		expect(isTokenChoiceSelectable({ monetary: false, available: true }, true)).toBe(true);
		expect(isTokenChoiceSelectable({ monetary: false, available: false }, false)).toBe(false);
	});

	it('leaves a custom ledger to the founder', () => {
		expect(isTokenChoiceSelectable(undefined, true)).toBe(true);
	});
});

describe('isTokenContinueDisabled', () => {
	const [btc, eurc, test] = catalogTokenOptions([
		{ symbol: 'ckBTC', ledger: 'b', available: false },
		{ symbol: 'ckEURC', ledger: 'e' },
		{ symbol: 'TEST', ledger: 't', monetary: false }
	]);
	const disabled = (choice: string, { busy = false, noMoney = false, custom = ['', '', ''] } = {}) =>
		isTokenContinueDisabled(busy, choice, [btc, eurc, test], noMoney, custom);

	it('refuses a saved token the realm no longer offers', () => {
		expect([disabled('ckBTC'), disabled('ckEURC'), disabled('TEST')]).toEqual([true, false, false]);
		expect([disabled('ckEURC', { noMoney: true }), disabled('TEST', { noMoney: true })]).toEqual([true, false]);
	});

	it('waits for a choice, and for every field of a custom token', () => {
		expect([disabled(''), disabled('TEST', { busy: true }), disabled('custom')]).toEqual([true, true, true]);
		expect(disabled('custom', { custom: ['MINE', 'm', ' '] })).toBe(true);
		expect(disabled('custom', { custom: ['MINE', 'm', 'i'] })).toBe(false);
	});
});
