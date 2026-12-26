import { describe, expect, it, vi } from 'vitest';

vi.mock('$lib/realm', () => ({ read: vi.fn(), must: vi.fn() }));
vi.mock('$lib/i18n', () => ({ applyResolvedLocale: vi.fn() }));

import { memberLocale, plainPrivateData, saveMemberLanguage } from './userLocale';

describe('saveMemberLanguage', () => {
	it("saves the language with profile_update and never writes the member's private data", async () => {
		const run = vi.fn(async () => ({ ok: true }));
		await expect(saveMemberLanguage(run, 'es', 'en')).resolves.toBe('es');
		expect(run).toHaveBeenCalledTimes(1);
		expect(run).toHaveBeenCalledWith('profile_update', { language: 'es' });
	});

	it("saves the choice of the realm's primary language as that language", async () => {
		const run = vi.fn(async () => ({ ok: true }));
		await saveMemberLanguage(run, '', 'ca-valencia');
		expect(run).toHaveBeenCalledWith('profile_update', { language: 'ca-valencia' });
	});

	it("throws the realm's refusal", async () => {
		const run = vi.fn(async () => ({ ok: false, error: "'xx yy' is not a BCP 47 language tag" }));
		await expect(saveMemberLanguage(run, 'xx yy', 'en')).rejects.toThrow('BCP 47');
	});
});

describe('memberLocale', () => {
	it("reads the profile's language, also when the private data is ciphertext", () => {
		expect(memberLocale({ language: 'de' }, 'enc:v=2:abcdef')).toBe('de');
		expect(memberLocale({ language: '' }, 'enc:v=2:abcdef')).toBe('');
	});

	it('still reads a locale an older version kept in plain private data, while no language is set', () => {
		expect(memberLocale({ language: '' }, JSON.stringify({ locale: 'fr', email: 'a@b.c' }))).toBe('fr');
		expect(memberLocale({ language: 'it' }, JSON.stringify({ locale: 'fr' }))).toBe('it');
		expect(memberLocale(undefined, '')).toBe('');
	});
});

describe('plainPrivateData', () => {
	it('gives {} for ciphertext and for anything but a JSON object', () => {
		expect(plainPrivateData('enc:v=2:abc')).toEqual({});
		expect(plainPrivateData('[1,2]')).toEqual({});
		expect(plainPrivateData(undefined)).toEqual({});
		expect(plainPrivateData('{"locale":"es"}')).toEqual({ locale: 'es' });
	});
});
