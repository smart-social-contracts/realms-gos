import { describe, expect, it } from 'vitest';
import { formatQuarterLabel, formatQuarterShortLabel, quarterOwnName } from './quarterLabels';

describe('formatQuarterLabel', () => {
	it('labels the capital', () => {
		expect(formatQuarterLabel({ index: 0, is_capital: true })).toBe('Quarter 0 (Capital)');
	});

	it('labels sub-quarters by index', () => {
		expect(formatQuarterLabel({ index: 1, is_capital: false, name: 'agora-quarter-1' })).toBe(
			'Quarter 1'
		);
		expect(formatQuarterLabel({ index: 2, is_capital: false, name: 'agora-quarter-2' })).toBe(
			'Quarter 2'
		);
	});

	it('uses the name the realm gave the quarter', () => {
		expect(formatQuarterLabel({ index: 12, name: 'Russafa' })).toBe('Russafa');
		expect(formatQuarterLabel({ index: 0, is_capital: true, name: 'Ciutat Vella' })).toBe('Ciutat Vella (Capital)');
		// the default a quarter is registered with is no name of its own
		expect(formatQuarterLabel({ index: 3, name: 'Quarter 3' })).toBe('Quarter 3');
		expect(quarterOwnName({ index: 1, name: 'agora-quarter-1' })).toBe('');
		expect(quarterOwnName({ index: 1, name: '  ' })).toBe('');
	});

	it('falls back safely', () => {
		expect(formatQuarterLabel(null)).toBe('Quarter');
		// candid status() drops is_capital — index 0 alone must still read as capital
		expect(formatQuarterLabel({ index: 0 })).toBe('Quarter 0 (Capital)');
	});
});

describe('formatQuarterShortLabel', () => {
	it('uses a compact Q-index form', () => {
		expect(formatQuarterShortLabel({ index: 0, is_capital: true })).toBe('Q0');
		expect(formatQuarterShortLabel({ index: 2, is_capital: false })).toBe('Q2');
		expect(formatQuarterShortLabel(null)).toBe('Q');
	});

	it('shows a short own name whole, and a long one as Q-index', () => {
		expect(formatQuarterShortLabel({ index: 40, name: 'Benimaclet' })).toBe('Benimaclet');
		expect(formatQuarterShortLabel({ index: 50, name: 'el Cabanyal-el Canyamelar' })).toBe('Q50');
	});
});
