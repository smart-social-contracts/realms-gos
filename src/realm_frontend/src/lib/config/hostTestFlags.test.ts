import { describe, expect, it } from 'vitest';
import { isTokenChoiceSelectable, monetaryUnavailableLabel, resolveDisableMonetaryTokens } from './hostTestFlags';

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
		expect(isTokenChoiceSelectable(true, true)).toBe(false);
		expect(isTokenChoiceSelectable(true, false)).toBe(true);
		expect(isTokenChoiceSelectable(false, true)).toBe(true);
	});

	it('uses the specified unavailable labels', () => {
		expect(monetaryUnavailableLabel('en')).toBe('Not available in this demo');
		expect(monetaryUnavailableLabel('es')).toBe('No disponible en esta demo');
		expect(monetaryUnavailableLabel('ca-valencia')).toBe('Not available in this demo');
	});
});
