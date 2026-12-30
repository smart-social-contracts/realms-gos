import { beforeEach, describe, expect, it, vi } from 'vitest';

const realm = vi.hoisted(() => ({
	reads: 0,
	reply: null as unknown,
	fails: false
}));

vi.mock('$lib/realm', () => ({
	read: async (name: string) => {
		if (name !== 'quarter_directory') throw new Error(`unexpected read ${name}`);
		realm.reads++;
		if (realm.fails) throw new Error('IC0301');
		return realm.reply;
	}
}));

import { forgetDirectory, isRealmQuarter, joinTarget, listedIn, noteDirectory } from './realmQuarters';

const city = (...ids: string[]) => ({ ok: true, capital: 'cap', quarters: ['cap', ...ids].map((id) => ({ id })) });

beforeEach(() => {
	forgetDirectory();
	realm.reads = 0;
	realm.fails = false;
	realm.reply = city('q1', 'q2');
	vi.spyOn(console, 'warn').mockImplementation(() => {});
});

describe('listedIn', () => {
	it('is the capital or a quarter the directory lists, and nothing else', () => {
		const directory = city('q1');
		expect(listedIn(directory, 'cap')).toBe(true);
		expect(listedIn(directory, 'q1')).toBe(true);
		expect(listedIn(directory, 'aaaaa-aa')).toBe(false);
		expect(listedIn(directory, '')).toBe(false);
		expect(listedIn(directory, null)).toBe(false);
		expect(listedIn(null, 'cap')).toBe(false);
		expect(listedIn({ capital: '', quarters: [{ id: '' }] }, '')).toBe(false);
	});
});

describe('joinTarget', () => {
	const quarters = [{ canister_id: 'cap' }, { canister_id: 'q1' }, { canister_id: 'q2' }];

	it('takes the quarter a link names when the realm lists it', () => {
		expect(joinTarget('q2', 'cap', quarters, 'q1')).toBe('q2');
		expect(joinTarget('cap', 'cap', quarters, 'q1')).toBe('cap');
	});

	it('takes the default instead of a canister the realm does not list', () => {
		expect(joinTarget('aaaaa-aa', 'cap', quarters, 'q1')).toBe('q1');
		expect(joinTarget('aaaaa-aa', 'cap', quarters)).toBe('');
		expect(joinTarget('', 'cap', quarters, 'q1')).toBe('q1');
	});

	it('takes nothing it cannot check when the directory could not be read', () => {
		expect(joinTarget('q1', '', [], '')).toBe('');
	});
});

describe('isRealmQuarter', () => {
	it('reads the directory once for the quarters it lists', async () => {
		expect(await isRealmQuarter('q1')).toBe(true);
		expect(await isRealmQuarter('cap')).toBe(true);
		expect(await isRealmQuarter('q2')).toBe(true);
		expect(realm.reads).toBe(1);
	});

	it('looks again for a quarter added since, and refuses one the realm does not list', async () => {
		expect(await isRealmQuarter('q1')).toBe(true);
		realm.reply = city('q1', 'q2', 'q3');
		expect(await isRealmQuarter('q3')).toBe(true);
		expect(await isRealmQuarter('aaaaa-aa')).toBe(false);
		expect(realm.reads).toBe(3);
	});

	it('uses a directory just read elsewhere', async () => {
		noteDirectory(city('q9'));
		expect(await isRealmQuarter('q9')).toBe(true);
		expect(realm.reads).toBe(0);
	});

	it('accepts no id while the directory cannot be read, and none that is empty', async () => {
		realm.fails = true;
		expect(await isRealmQuarter('q1')).toBe(false);
		realm.fails = false;
		realm.reply = { ok: false, error: 'busy' };
		expect(await isRealmQuarter('q1')).toBe(false);
		expect(await isRealmQuarter('')).toBe(false);
		realm.reply = city('q1');
		expect(await isRealmQuarter('q1')).toBe(true);
	});
});
