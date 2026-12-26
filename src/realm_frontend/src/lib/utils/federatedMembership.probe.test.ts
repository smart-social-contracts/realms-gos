import { beforeEach, describe, expect, it, vi } from 'vitest';

const member = { ok: true, user: { id: 'p', profiles: ['member'] } };
const stranger = { ok: false, error: 'not a user of this realm' };

const { probed, setActiveQuarter, members, portal, gates, down, remembered, likely, city, earlier, directory } = vi.hoisted(() => ({
	probed: [] as string[],
	setActiveQuarter: vi.fn(async () => {}),
	members: new Set<string>(),
	/** Quarters the portal has not cleared yet (a promise), or could not (false). */
	portal: { covers: new Map<string, Promise<boolean>>(), asked: [] as string[] },
	/** Quarters that answer only when told to. */
	gates: new Map<string, Promise<void>>(),
	down: new Set<string>(),
	remembered: new Map<string, { quarter: string; onDevice?: boolean }>(),
	likely: { quarter: '' },
	city: { size: 4 },
	/** What a browser kept before 0.8.3: one bare quarter id, nobody's in particular. */
	earlier: { quarter: '' },
	/** The realm's quarter_directory cannot be read. */
	directory: { down: false },
}));

async function me(id: string) {
	probed.push(id);
	await gates.get(id);
	if (down.has(id)) throw new Error('IC0301');
	return members.has(id) ? member : stranger;
}

/** Let one quarter's answer, or the portal's word on it, wait for `open`. */
function held<T>(map: Map<string, Promise<T>>, id: string): (value: T) => Promise<void> {
	let open!: (value: T) => void;
	map.set(id, new Promise<T>((r) => (open = r)));
	return async (value) => {
		open(value);
		await settle();
	};
}
const settle = () => new Promise((r) => setTimeout(r, 0));

vi.mock('$lib/realm', () => ({
	read: async (name: string) =>
		name === 'quarter_directory' && directory.down
			? Promise.reject(new Error('IC0301'))
			: name === 'quarter_directory'
			? {
					ok: true,
					capital: 'cap',
					quarters: [
						{ id: 'cap', capital: true },
						{ id: 'q1', capital: false, index: 1, name: 'Russafa' },
						{ id: 'q2', capital: false, index: 2, name: 'Benimaclet' },
						{ id: 'q3', capital: false, index: 3, name: 'Quarter 3' },
					].slice(0, city.size),
				}
			: me('cap'),
	must: async (reply: any) => reply,
}));
vi.mock('$lib/canisters', () => ({
	createQuarterActor: async (id: string) => ({ read: async () => JSON.stringify(await me(id)) }),
	setActiveQuarter,
}));
vi.mock('$lib/portal-bridge', () => ({
	whenPortalCovers: (id: string) => portal.covers.get(id) ?? Promise.resolve(true),
	requestQuarterFirst: (id: string) => void portal.asked.push(id),
}));
vi.mock('$lib/stores/auth.js', async () => ({ principal: (await import('svelte/store')).writable('visitor') }));
vi.mock('$lib/homeQuarter', async (original) => {
	// What is remembered per person is tested in homeQuarter.test.ts: here it is a plain map.
	const real = await original<typeof import('$lib/homeQuarter')>();
	return {
		...real,
		rememberedQuarter: async (who: string) => remembered.get(who)?.quarter ?? null,
		likelyQuarter: () => likely.quarter,
		rememberQuarter: async (who: string, quarter: string, onDevice?: boolean) => void remembered.set(who, { quarter, onDevice }),
		rememberNoQuarter: async (who: string) => void remembered.set(who, { quarter: '' }),
		forgetQuarter: async (who: string) => void remembered.delete(who),
		earlierQuarter: () => earlier.quarter,
		dropEarlierQuarter: () => void (earlier.quarter = ''),
	};
});
vi.mock('$lib/stores/quarters', async () => {
	const { writable } = await import('svelte/store');
	return { activeQuarterId: writable(null) };
});

import { get, type Writable } from 'svelte/store';
import { principal as principalStore } from '$lib/stores/auth.js';
import { quarterSearch } from '$lib/stores/quarterSearch';
import { homeQuarter, saveOnDevice } from '$lib/homeQuarter';
import { activeQuarterId } from '$lib/stores/quarters';
import { forgetDirectory } from '$lib/realmQuarters';
import { concurrencyLimit, recognizeVisitor, searchQuarters, tryQuarter, verifyAssignedQuarter } from './federatedMembership';

const principal = principalStore as unknown as Writable<string>;
const ref = (id: string, index: number) => ({ id, index, name: '', is_capital: false });

beforeEach(() => {
	probed.length = 0;
	members.clear();
	portal.covers.clear();
	portal.asked.length = 0;
	gates.clear();
	down.clear();
	remembered.clear();
	likely.quarter = '';
	earlier.quarter = '';
	city.size = 4;
	directory.down = false;
	setActiveQuarter.mockClear();
	forgetDirectory();
	saveOnDevice.set(true);
	homeQuarter.set({ status: 'checking' });
	principal.set('visitor');
	vi.spyOn(console, 'warn').mockImplementation(() => {});
});

describe('recognizeVisitor: what every page does', () => {
	it('asks the remembered quarter, and no other', async () => {
		members.add('q2');
		remembered.set('visitor', { quarter: 'q2', onDevice: true });
		expect((await recognizeVisitor())?.canisterId).toBe('q2');
		expect(probed).toEqual(['q2']);
		expect(get(homeQuarter)).toEqual({ status: 'known' });
		expect(get(activeQuarterId)).toBe('q2');
		expect(setActiveQuarter).toHaveBeenCalledWith('q2');
	});

	it('never searches: without a remembered quarter it asks the realm itself, then leaves it to the sign-in step', async () => {
		members.add('q2');
		const seen: boolean[] = [];
		const stop = quarterSearch.subscribe((s) => seen.push(s.looking));
		expect(await recognizeVisitor()).toBeNull();
		stop();
		expect(probed).toEqual(['cap']);
		expect(seen).not.toContain(true);
		expect(get(homeQuarter)).toEqual({ status: 'needed' });
		expect(get(quarterSearch).quarters.map((q) => q.name)).toContain('Russafa');
		expect(setActiveQuarter).not.toHaveBeenCalled();
	});

	it('a member of the capital is never asked which quarter is theirs', async () => {
		members.add('cap');
		expect((await recognizeVisitor())?.isCapital).toBe(true);
		expect(get(homeQuarter).status).toBe('known');
		expect(remembered.size, 'nothing is saved without the question').toBe(0);
	});

	it('says why the remembered quarter does not do: they left it, or it is silent', async () => {
		members.add('q3');
		remembered.set('visitor', { quarter: 'q1' });
		expect(await recognizeVisitor()).toBeNull();
		expect(probed).toEqual(['q1']);
		expect(get(homeQuarter)).toEqual({ status: 'needed', problem: { quarter: 'Russafa', why: 'left' } });
		expect(remembered.has('visitor'), 'forgotten').toBe(false);

		remembered.set('visitor', { quarter: 'q1' });
		down.add('q1');
		expect(await recognizeVisitor()).toBeNull();
		expect(get(homeQuarter)).toEqual({ status: 'needed', problem: { quarter: 'Russafa', why: 'silent' } });
		expect(remembered.get('visitor')?.quarter, 'kept: it may answer next time').toBe('q1');
	});

	it('a realm of one canister has no question to ask, nor has someone every quarter said no to', async () => {
		city.size = 1;
		await recognizeVisitor();
		expect(get(homeQuarter).status).toBe('none');
		city.size = 4;
		remembered.set('visitor', { quarter: '' });
		await recognizeVisitor();
		expect(get(homeQuarter).status).toBe('none');
		expect(probed).toEqual(['cap', 'cap']);
	});

	it('has the portal verify this person’s quarter first when it was getting another one ready', async () => {
		members.add('q2');
		remembered.set('visitor', { quarter: 'q2' });
		likely.quarter = 'q2';
		await recognizeVisitor();
		expect(portal.asked).toEqual([]);
		likely.quarter = 'q1';
		await recognizeVisitor();
		expect(portal.asked).toEqual(['q2']);
	});

	it('after the upgrade, the quarter the browser kept before is tried once and becomes theirs on this device', async () => {
		members.add('q2');
		earlier.quarter = 'q2';
		expect((await recognizeVisitor())?.canisterId).toBe('q2');
		expect(probed).toEqual(['q2']);
		expect(remembered.get('visitor')).toEqual({ quarter: 'q2', onDevice: true });
		expect(earlier.quarter, 'gone: it is theirs now').toBe('');
		expect(get(homeQuarter)).toEqual({ status: 'known' });
	});

	it('after the upgrade, a kept quarter that does not know them goes, and nothing says they left it', async () => {
		members.add('q2');
		earlier.quarter = 'q1'; // someone else's, perhaps: whoever signed in last
		expect(await recognizeVisitor()).toBeNull();
		expect(probed).toEqual(['q1']);
		expect(get(homeQuarter)).toEqual({ status: 'needed' });
		expect(earlier.quarter).toBe('');
		expect(remembered.has('visitor')).toBe(false);

		earlier.quarter = 'q1';
		down.add('q1');
		expect(await recognizeVisitor()).toBeNull();
		expect(get(homeQuarter)).toEqual({ status: 'needed' });
		expect(earlier.quarter, 'tried once, even when it was silent').toBe('');
		await recognizeVisitor();
		expect(probed).toEqual(['q1', 'q1', 'cap']);
	});

	it('the kept quarter is not tried for someone this browser already knows', async () => {
		members.add('q2');
		remembered.set('visitor', { quarter: 'q2', onDevice: true });
		earlier.quarter = 'q1';
		await recognizeVisitor();
		expect(probed).toEqual(['q2']);
		expect(earlier.quarter, 'left for the next person').toBe('q1');
	});

	it('an answer about someone who left decides nothing', async () => {
		members.add('q2');
		remembered.set('visitor', { quarter: 'q2' });
		const answer = held(gates, 'q2');
		const asked = recognizeVisitor();
		await settle();
		principal.set('someone else');
		await answer(undefined);
		expect(await asked).toBeNull();
		expect(setActiveQuarter).not.toHaveBeenCalled();
		expect(get(homeQuarter).status).toBe('checking');
	});

	it('never asks a remembered canister the realm does not list: it asks the realm itself', async () => {
		members.add('aaaaa-aa');
		remembered.set('visitor', { quarter: 'aaaaa-aa', onDevice: true });
		expect(await recognizeVisitor()).toBeNull();
		expect(probed).toEqual(['cap']);
		expect(portal.asked).toEqual([]);
		expect(get(homeQuarter)).toEqual({ status: 'needed' });
		expect(setActiveQuarter).not.toHaveBeenCalled();

		remembered.clear();
		probed.length = 0;
		earlier.quarter = 'aaaaa-aa';
		expect(await recognizeVisitor()).toBeNull();
		expect(probed).toEqual(['cap']);
		expect(earlier.quarter, 'dropped').toBe('');
	});

	it('when the realm cannot say which quarters it has, the remembered one is not asked and counts as silent', async () => {
		members.add('q2');
		directory.down = true;
		remembered.set('visitor', { quarter: 'q2', onDevice: true });
		expect(await recognizeVisitor()).toBeNull();
		expect(probed).toEqual(['cap']);
		expect(get(homeQuarter)).toEqual({ status: 'needed', problem: { quarter: 'q2', why: 'silent' } });
		expect(remembered.get('visitor')?.quarter, 'kept: it may answer next time').toBe('q2');
	});

	it('a quarter named while it was asking wins', async () => {
		members.add('q2');
		const answer = held(gates, 'cap');
		const asked = recognizeVisitor();
		await settle();
		await tryQuarter(ref('q2', 2));
		await answer(undefined);
		expect((await asked)?.canisterId).toBe('q2');
		expect(get(homeQuarter).status).toBe('known');
	});
});

describe('searchQuarters: the sign-in step', () => {
	it('ends at the first quarter that knows the caller, without waiting for a slow one', async () => {
		members.add('q2');
		held(gates, 'q1');
		const { hits, named } = await searchQuarters();
		expect(hits.map((h) => h.canisterId)).toEqual(['q2']);
		expect(named).toBe(false);
		expect(setActiveQuarter).toHaveBeenCalledWith('q2');
		expect(remembered.get('visitor')).toEqual({ quarter: 'q2', onDevice: true });
		expect(get(homeQuarter).status).toBe('known');
		expect(get(quarterSearch).looking).toBe(false);
	});

	it('remembers the quarter for the tab only when the visitor unticked "save"', async () => {
		members.add('q2');
		saveOnDevice.set(false);
		await searchQuarters();
		expect(remembered.get('visitor')).toEqual({ quarter: 'q2', onDevice: false });
	});

	it('asks each quarter as soon as the portal clears it, and says how far it is', async () => {
		members.add('q3');
		const clear = { q1: held(portal.covers, 'q1'), q2: held(portal.covers, 'q2'), q3: held(portal.covers, 'q3') };
		const search = searchQuarters();
		await settle();
		expect(probed).toEqual(['cap']);
		expect(get(quarterSearch)).toMatchObject({ looking: true, asked: 1, total: 4 });
		await clear.q2(true);
		expect(probed).toEqual(['cap', 'q2']);
		expect(get(quarterSearch).asked).toBe(2);
		await clear.q3(true);
		expect((await search).hits[0].canisterId).toBe('q3');
		await clear.q1(true);
		expect(probed, 'no question after the search is over').toEqual(['cap', 'q2', 'q3']);
	});

	it('a member of no quarter is known as such, unless some quarter could not be asked', async () => {
		expect(await searchQuarters()).toMatchObject({ hits: [], unanswered: 0 });
		expect(get(homeQuarter).status).toBe('none');
		expect(remembered.get('visitor')).toEqual({ quarter: '' });
		remembered.clear();
		down.add('q1');
		held(portal.covers, 'q2')(false);
		expect(await searchQuarters()).toMatchObject({ hits: [], unanswered: 2 });
		expect(remembered.size, 'not certain, so not remembered').toBe(0);
	});

	it('does not route whoever signed in meanwhile to the quarter it found', async () => {
		members.add('q2');
		const answer = held(gates, 'q2');
		const search = searchQuarters();
		await settle();
		principal.set('someone else');
		await answer(undefined);
		await search;
		expect(setActiveQuarter).not.toHaveBeenCalled();
		expect(remembered.size).toBe(0);
	});

	it('asks every quarter for a member of several, and leaves the choice to them', async () => {
		members.add('q1');
		members.add('q3');
		const { hits } = await searchQuarters({ all: true });
		expect(hits.map((h) => h.canisterId)).toEqual(['q1', 'q3']);
		expect(probed).toHaveLength(4);
		expect(setActiveQuarter).not.toHaveBeenCalled();
		expect(remembered.size).toBe(0);
	});
});

describe('tryQuarter', () => {
	it('ends the running search when the quarter the person named knows them', async () => {
		members.add('q3');
		held(gates, 'q1');
		held(gates, 'q2');
		const listed = held(portal.covers, 'q3');
		const search = searchQuarters();
		await settle();
		const tried = tryQuarter(ref('q3', 3));
		await settle();
		expect(portal.asked).toEqual(['q3']);
		await listed(true);
		expect(await tried).toBe('member');
		expect((await search).named || (await search).hits[0]?.canisterId === 'q3').toBe(true);
		expect(remembered.get('visitor')?.quarter).toBe('q3');
		expect(get(quarterSearch).looking).toBe(false);
	});

	it('says when the quarter does not know them, and the search goes on', async () => {
		members.add('q2');
		const answer = held(gates, 'q2');
		const search = searchQuarters();
		await settle();
		expect(await tryQuarter(ref('q1', 1))).toBe('stranger');
		expect(get(quarterSearch).looking).toBe(true);
		await answer(undefined);
		expect((await search).hits[0].canisterId).toBe('q2');
	});

	it('says when the quarter could not be asked', async () => {
		down.add('q1');
		expect(await tryQuarter(ref('q1', 1))).toBe('unanswered');
		held(portal.covers, 'q2')(false);
		expect(await tryQuarter(ref('q2', 2))).toBe('unanswered');
	});

	it('makes the quarter theirs when no search is running, and asks no other', async () => {
		members.add('q1');
		expect(await tryQuarter(ref('q1', 1))).toBe('member');
		expect(probed).toEqual(['q1']);
		expect(setActiveQuarter).toHaveBeenCalledWith('q1');
		expect(remembered.get('visitor')).toEqual({ quarter: 'q1', onDevice: true });
		expect(get(homeQuarter).status).toBe('known');
	});
});

describe('concurrencyLimit', () => {
	it('runs no more than the limit at a time, and all of them', async () => {
		const limited = concurrencyLimit(3);
		let open = 0;
		let most = 0;
		const done = await Promise.all(
			Array.from({ length: 10 }, (_, i) =>
				limited(async () => {
					most = Math.max(most, ++open);
					await settle();
					open--;
					if (i === 4) throw new Error('one fails');
					return i;
				}).catch(() => -1)
			)
		);
		expect(most).toBe(3);
		expect(done).toEqual([0, 1, 2, 3, -1, 5, 6, 7, 8, 9]);
	});
});

describe('verifyAssignedQuarter', () => {
	const capitalHit = (assigned: string) => ({
		canisterId: 'cap',
		isCapital: true,
		profiles: ['member'],
		response: { success: true, data: { userGet: { profiles: ['member'], assigned_quarter: assigned } } },
	});

	it('ignores an assigned quarter that does not know the caller', async () => {
		members.add('cap');
		expect(await verifyAssignedQuarter(capitalHit('q3'))).toBeNull();
		expect(probed).toEqual(['q3']);
	});

	it('follows an assigned quarter that recognizes the caller', async () => {
		members.add('q3');
		const hit = await verifyAssignedQuarter(capitalHit('q3'));
		expect(hit?.canisterId).toBe('q3');
		expect(hit?.isCapital).toBe(false);
	});

	it('does nothing without an assigned quarter', async () => {
		expect(await verifyAssignedQuarter(capitalHit(''))).toBeNull();
		expect(probed).toEqual([]);
	});

	it('never asks an assigned canister the realm does not list', async () => {
		members.add('aaaaa-aa');
		expect(await verifyAssignedQuarter(capitalHit('aaaaa-aa'))).toBeNull();
		expect(probed).toEqual([]);
	});
});

