import { get } from 'svelte/store';
import { describe, expect, it } from 'vitest';
import {
	endQuarterSearch,
	knownQuarters,
	quarterAsked,
	quarterSearch,
	quartersNamed,
	startQuarterSearch,
	type QuarterRef
} from './quarterSearch';

const quarter = (index: number, name: string): QuarterRef => ({ id: `id-${index}`, index, name, is_capital: index === 0 });
const CITY = [
	quarter(0, 'Ciutat Vella'),
	quarter(1, 'Russafa'),
	quarter(2, 'Sant Antoni'),
	quarter(3, 'Sant Isidre'),
	quarter(12, 'La Creu del Grau'),
	quarter(13, 'Quarter 13'),
	quarter(21, "L'Illa Perduda"),
	quarter(30, 'Camí Fondo')
];
const named = (text: string) => quartersNamed(text, CITY).map((q) => q.index);

describe('quartersNamed', () => {
	it('takes a name whatever its capitals, accents and punctuation', () => {
		expect(named('Russafa')).toEqual([1]);
		expect(named('  russafa ')).toEqual([1]);
		expect(named('cami fondo')).toEqual([30]);
		expect(named('l’illa perduda')).toEqual([21]);
	});

	it('takes a number, alone or after a word', () => {
		for (const text of ['12', 'Quarter 12', 'quarter 12', 'Q12', 'barri 12']) expect(named(text), text).toEqual([12]);
		expect(named('Quarter 13')).toEqual([13]);
		expect(named('0')).toEqual([0]);
		expect(named('99')).toEqual([]);
	});

	it('takes a part of a name, and says when several quarters have it', () => {
		expect(named('creu')).toEqual([12]);
		expect(named('sant i')).toEqual([3]);
		expect(named('sant')).toEqual([2, 3]);
	});

	it("takes the labels its own list offers, the capital's too, and a canister id", () => {
		expect(named('Ciutat Vella (Capital)')).toEqual([0]);
		expect(named('Quarter 0 (Capital)')).toEqual([0]);
		expect(named('id-21')).toEqual([21]);
	});

	it('finds nothing for an empty, unknown or meaningless text', () => {
		for (const text of ['', '   ', '?', '(x)', 'Madrid']) expect(named(text), text).toEqual([]);
	});
});

describe('quarterSearch', () => {
	it('counts up to the total and keeps the list when it ends', () => {
		startQuarterSearch(CITY);
		expect(get(quarterSearch)).toMatchObject({ looking: true, asked: 0, total: 8 });
		for (let i = 0; i < 10; i++) quarterAsked();
		expect(get(quarterSearch).asked).toBe(8);
		endQuarterSearch();
		expect(get(quarterSearch)).toMatchObject({ looking: false, asked: 0, total: 0 });
		expect(get(quarterSearch).quarters).toHaveLength(8);
		quarterAsked();
		expect(get(quarterSearch).asked).toBe(0);
	});

	it('knows the quarters before any search, and a search keeps its count when they are read again', () => {
		knownQuarters(CITY.slice(0, 2));
		expect(get(quarterSearch)).toMatchObject({ looking: false, total: 0 });
		expect(get(quarterSearch).quarters).toHaveLength(2);
		startQuarterSearch(CITY);
		quarterAsked();
		knownQuarters(CITY);
		expect(get(quarterSearch)).toMatchObject({ looking: true, asked: 1, total: 8 });
	});
});
