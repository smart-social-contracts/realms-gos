// @vitest-environment jsdom
import { createHash } from 'node:crypto';
import { get } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';

/** The realm's directory, as the canister this page belongs to reports it: the capital and quarters q0 to q49. */
const directory = vi.hoisted(() => ({
	capital: 'cap',
	quarters: [{ id: 'cap' }, ...Array.from({ length: 50 }, (_, i) => ({ id: `q${i}` }))]
}));
vi.mock('$lib/realm', () => ({
	read: async (name: string) =>
		name === 'quarter_directory' ? { ok: true, ...directory } : { ok: false, error: 'not here' }
}));

let home: typeof import('./homeQuarter');
/** What a reload does: the module starts again, the browser's storage stays. */
const reload = async () => {
	vi.resetModules();
	home = await import('./homeQuarter');
};

beforeEach(async () => {
	vi.restoreAllMocks();
	localStorage.clear();
	sessionStorage.clear();
	await reload();
});

describe('the quarter a browser remembers', () => {
	it('is there after a reload and after signing out, when saved on the device', async () => {
		await home.rememberQuarter('ana', 'q43', true);
		await reload();
		expect(home.likelyQuarter()).toBe('q43');
		home.signedOut();
		await reload();
		expect(await home.rememberedQuarter('ana')).toBe('q43');
	});

	it('not saved on the device, it lasts until the visitor signs out', async () => {
		await home.rememberQuarter('ana', 'q43', false);
		await reload();
		expect(await home.rememberedQuarter('ana')).toBe('q43');
		expect(localStorage.getItem('home_quarter')).not.toContain('q43');
		home.signedOut();
		expect(await home.rememberedQuarter('ana')).toBeNull();
		expect(sessionStorage.getItem('home_quarter')).toBeNull();
	});

	it('unticking "save" also removes what the device had', async () => {
		await home.rememberQuarter('ana', 'q43', true);
		await home.rememberQuarter('ana', 'q43', false);
		home.signedOut();
		await reload();
		expect(await home.rememberedQuarter('ana')).toBeNull();
	});

	it('stays where it was when it is only renewed', async () => {
		await home.rememberQuarter('ana', 'q43', true);
		await home.rememberQuarter('ana', 'q44');
		home.signedOut();
		expect(await home.rememberedQuarter('ana')).toBe('q44');
		await home.rememberQuarter('berta', 'q7', false);
		await home.rememberQuarter('berta', 'q8');
		expect(await home.rememberedQuarter('berta')).toBe('q8');
		home.signedOut();
		expect(await home.rememberedQuarter('berta')).toBeNull();
	});

	it('is each person’s own, written down without their principal', async () => {
		await home.rememberQuarter('ana-principal', 'q43', true);
		home.signedOut();
		expect(await home.rememberedQuarter('berta-principal')).toBeNull();
		await home.rememberQuarter('berta-principal', 'q7', true);
		home.signedOut();
		await reload();
		expect(await home.rememberedQuarter('ana-principal')).toBe('q43');
		expect(await home.rememberedQuarter('berta-principal')).toBe('q7');
		expect(home.likelyQuarter()).toBe('q7');
		expect(localStorage.getItem('home_quarter')).not.toMatch(/ana|berta/);
	});

	it('keeps the last ten people', async () => {
		for (let i = 0; i < 12; i++) await home.rememberQuarter(`p${i}`, `q${i}`, true);
		home.signedOut();
		expect(await home.rememberedQuarter('p11')).toBe('q11');
		expect(await home.rememberedQuarter('p2')).toBe('q2');
		expect(await home.rememberedQuarter('p1')).toBeNull();
	});

	it('remembers for the tab that nobody knows them, and forgets a quarter they left', async () => {
		await home.rememberNoQuarter('ana');
		await reload();
		expect(await home.rememberedQuarter('ana')).toBe('');
		home.signedOut();
		await home.rememberQuarter('ana', 'q43', true);
		await home.forgetQuarter('ana');
		await reload();
		expect(await home.rememberedQuarter('ana')).toBeNull();
	});

	it('what a browser kept before 0.8.3 is nobody’s, is the likely quarter, and goes when it is dropped or replaced', async () => {
		localStorage.setItem('home_quarter', 'ryjl3-tyaaa-aaaaa-aaaba-cai'); // as earlier versions kept it
		expect(await home.rememberedQuarter('ana')).toBeNull();
		expect(home.earlierQuarter()).toBe('ryjl3-tyaaa-aaaaa-aaaba-cai');
		expect(home.likelyQuarter()).toBe('ryjl3-tyaaa-aaaaa-aaaba-cai');
		home.dropEarlierQuarter();
		expect(localStorage.getItem('home_quarter')).toBeNull();
		expect(home.likelyQuarter()).toBe('');

		localStorage.setItem('home_quarter', 'ryjl3-tyaaa-aaaaa-aaaba-cai');
		await home.rememberQuarter('ana', 'q43', true);
		expect(home.earlierQuarter()).toBe('');
		home.dropEarlierQuarter();
		expect(await home.rememberedQuarter('ana'), 'dropping it leaves what is stored now').toBe('q43');

		for (const junk of ['', 'null', '{"a":1}', '["x"]', 'not a canister']) {
			localStorage.setItem('home_quarter', junk);
			expect(home.earlierQuarter(), junk).toBe('');
		}
	});

	it('works within the page when storage is blocked, and ignores what it cannot read', async () => {
		localStorage.setItem('home_quarter', '{not json');
		expect(home.likelyQuarter()).toBe('');
		expect(await home.rememberedQuarter('ana')).toBeNull();
		const blocked = () => {
			throw new DOMException('blocked', 'SecurityError');
		};
		vi.spyOn(Storage.prototype, 'getItem').mockImplementation(blocked);
		vi.spyOn(Storage.prototype, 'setItem').mockImplementation(blocked);
		vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(blocked);
		await home.rememberQuarter('ana', 'q43', true);
		expect(await home.rememberedQuarter('ana')).toBe('q43');
		home.signedOut();
		expect(await home.rememberedQuarter('ana')).toBeNull();
	});

	it('is only ever the capital or a quarter the realm lists', async () => {
		await home.rememberQuarter('ana', 'q43', true);
		await home.rememberQuarter('ana', 'aaaaa-aa', true);
		expect(await home.rememberedQuarter('ana')).toBe('q43');
		await home.rememberQuarter('berta', 'aaaaa-aa', false);
		expect(await home.rememberedQuarter('berta')).toBeNull();
		await home.rememberQuarter('berta', 'cap', false);
		expect(await home.rememberedQuarter('berta')).toBe('cap');
		expect(localStorage.getItem('home_quarter') ?? '').not.toContain('aaaaa-aa');
		expect(sessionStorage.getItem('home_quarter') ?? '').not.toContain('aaaaa-aa');
	});

	it('signing out leaves nothing decided for the next visitor', async () => {
		home.homeQuarter.set({ status: 'known' });
		home.saveOnDevice.set(false);
		home.signedOut();
		expect(get(home.homeQuarter)).toEqual({ status: 'checking' });
		expect(get(home.saveOnDevice)).toBe(true);
	});
});

describe('the way to the sign-in step and back', () => {
	it('public pages never lead there', () => {
		for (const path of ['/', '/dashboard', '/extensions/public_dashboard', '/extensions/public_dashboard/map'])
			expect(home.isPublicPage(path), path).toBe(true);
		for (const path of ['/settings', '/extensions/member_dashboard', '/extensions/public_dashboard_2', '/proposal/1'])
			expect(home.isPublicPage(path), path).toBe(false);
	});

	it('comes back to the page it left', () => {
		const back = (href: string) => home.pageToReturnTo(new URL(href, 'https://realm.invalid').search);
		expect(back(home.signInStepHref('/extensions/voting?proposal=P-1&x=ü#a'))).toBe('/extensions/voting?proposal=P-1&x=ü#a');
		expect(home.signInStepHref()).toBe('/join');
		expect(back(home.signInStepHref('/settings', { all: true }))).toBe('/settings');
	});

	it('goes nowhere but to a page of this realm', () => {
		for (const next of ['https://evil.example', '//evil.example', '/\\evil.example', '\\\\evil.example', 'javascript:alert(1)', '/\t/evil.example', '/join', '/join?next=/settings', ''])
			expect(home.pageToReturnTo(`?next=${encodeURIComponent(next)}`), next).toBe('');
		expect(home.pageToReturnTo('?next=/joiners')).toBe('/joiners');
	});
});

it('hashes a text as the realm does, and gives none without Web Crypto', async () => {
	await reload();
	const text = 'Respecta els veïns.\n条款 🙂';
	expect(await home.sha256Hex(text)).toBe(createHash('sha256').update(text, 'utf8').digest('hex'));
	vi.stubGlobal('crypto', {});
	expect(await home.sha256Hex(text)).toBe('');
	vi.unstubAllGlobals();
});
