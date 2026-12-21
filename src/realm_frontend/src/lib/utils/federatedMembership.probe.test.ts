import { beforeEach, describe, expect, it, vi } from 'vitest';

const member = { ok: true, user: { id: 'p', profiles: ['member'] } };
const stranger = { ok: false, error: 'not a user of this realm' };

const { probed, setActiveQuarter, members, portal, gates, down } = vi.hoisted(() => ({
	probed: [] as string[],
	setActiveQuarter: vi.fn(async () => {}),
	members: new Set<string>(),
	/** Quarters the portal has not cleared yet (a promise), or could not (false). */
	portal: { covers: new Map<string, Promise<boolean>>(), asked: [] as string[] },
	/** Quarters that answer only when told to. */
	gates: new Map<string, Promise<void>>(),
	down: new Set<string>(),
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
		name === 'quarter_directory'
			? {
					ok: true,
					capital: 'cap',
					quarters: [
						{ id: 'cap', capital: true },
						{ id: 'q1', capital: false, index: 1, name: 'Russafa' },
						{ id: 'q2', capital: false, index: 2, name: 'Benimaclet' },
						{ id: 'q3', capital: false, index: 3, name: 'Quarter 3' },
					],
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
vi.mock('$lib/stores/quarters', async () => {
	const { writable } = await import('svelte/store');
	return { activeQuarterId: writable(null) };
});

const store = new Map<string, string>();
vi.stubGlobal('localStorage', {
	getItem: (k: string) => store.get(k) ?? null,
	setItem: (k: string, v: string) => void store.set(k, v),
	removeItem: (k: string) => void store.delete(k),
	clear: () => store.clear(),
});

import { get, type Writable } from 'svelte/store';
import { principal as principalStore } from '$lib/stores/auth.js';
import { quarterSearch } from '$lib/stores/quarterSearch';
import {
	concurrencyLimit,
	forgetRecentMiss,
	probeFederatedMembership,
	tryQuarter,
	verifyAssignedQuarter,
} from './federatedMembership';

const principal = principalStore as unknown as Writable<string>;
const boot = { stopAtCachedHit: true, stopAtFirstHit: true };
const ref = (id: string, index: number) => ({ id, index, name: '', is_capital: false });

beforeEach(() => {
	probed.length = 0;
	members.clear();
	portal.covers.clear();
	portal.asked.length = 0;
	gates.clear();
	down.clear();
	setActiveQuarter.mockClear();
	localStorage.clear();
	forgetRecentMiss();
	principal.set('visitor');
	vi.spyOn(console, 'warn').mockImplementation(() => {});
});

describe('probeFederatedMembership', () => {
	it('stops at the cached home quarter when asked to', async () => {
		members.add('q2');
		localStorage.setItem('home_quarter', 'q2');
		const { primary, hits } = await probeFederatedMembership({ stopAtCachedHit: true });
		expect(probed).toEqual(['q2']);
		expect(primary?.canisterId).toBe('q2');
		expect(hits).toHaveLength(1);
		expect(setActiveQuarter).toHaveBeenCalledWith('q2');
	});

	it('falls back to probing everything when the cache is stale', async () => {
		members.add('q3');
		localStorage.setItem('home_quarter', 'q1');
		const { primary } = await probeFederatedMembership({ stopAtCachedHit: true });
		expect(new Set(probed)).toEqual(new Set(['q1', 'cap', 'q2', 'q3']));
		expect(primary?.canisterId).toBe('q3');
	});

	it('returns every membership in candidate order for a full scan', async () => {
		members.add('q3');
		members.add('q1');
		const { hits } = await probeFederatedMembership({ activate: false });
		expect(hits.map((h) => h.canisterId)).toEqual(['q1', 'q3']);
		expect(setActiveQuarter).not.toHaveBeenCalled();
	});

	it('caches the capital for capital members so the next reload stops early', async () => {
		members.add('cap');
		localStorage.setItem('home_quarter', 'q1');
		const first = await probeFederatedMembership({ stopAtCachedHit: true });
		expect(first.primary?.canisterId).toBe('cap');
		expect(localStorage.getItem('home_quarter')).toBe('cap');
		probed.length = 0;
		await probeFederatedMembership({ stopAtCachedHit: true });
		expect(probed).toEqual(['cap']);
	});
});

describe('the search the app waits for', () => {
	it('ends at the first quarter that knows the caller, without waiting for a slow one', async () => {
		members.add('q2');
		held(gates, 'q1');
		const { primary } = await probeFederatedMembership(boot);
		expect(primary?.canisterId).toBe('q2');
		expect(setActiveQuarter).toHaveBeenCalledWith('q2');
		expect(localStorage.getItem('home_quarter')).toBe('q2');
		expect(get(quarterSearch).looking).toBe(false);
	});

	it('asks each quarter as soon as the portal clears it, and says how far it is', async () => {
		members.add('q3');
		const clear = { q1: held(portal.covers, 'q1'), q2: held(portal.covers, 'q2'), q3: held(portal.covers, 'q3') };
		const search = probeFederatedMembership(boot);
		await settle();
		expect(probed).toEqual(['cap']);
		expect(get(quarterSearch)).toMatchObject({ looking: true, asked: 1, total: 4 });
		await clear.q2(true);
		expect(probed).toEqual(['cap', 'q2']);
		expect(get(quarterSearch).asked).toBe(2);
		await clear.q3(true);
		expect((await search).primary?.canisterId).toBe('q3');
		await clear.q1(true);
		expect(probed, 'no question after the search is over').toEqual(['cap', 'q2', 'q3']);
	});

	it('does not call itself a search while it only asks the remembered quarter', async () => {
		members.add('q2');
		localStorage.setItem('home_quarter', 'q2');
		const seen: boolean[] = [];
		const stop = quarterSearch.subscribe((s) => seen.push(s.looking));
		await probeFederatedMembership(boot);
		stop();
		expect(seen).not.toContain(true);
		expect(probed).toEqual(['q2']);
	});

	it('counts the quarters that could not be asked when none knows the caller', async () => {
		down.add('q1');
		held(portal.covers, 'q2')(false);
		const { primary, unanswered } = await probeFederatedMembership(boot);
		expect(primary).toBeNull();
		expect(unanswered).toBe(2);
		members.add('q3');
		expect((await probeFederatedMembership(boot)).unanswered).toBe(0);
	});

	it('lets a caller reuse a moment-old miss, of the same person only', async () => {
		await probeFederatedMembership(boot);
		probed.length = 0;
		await probeFederatedMembership({ ...boot, reuseRecent: true });
		expect(probed).toEqual([]);
		await probeFederatedMembership(boot);
		expect(probed).toHaveLength(4);
		probed.length = 0;
		principal.set('someone else');
		await probeFederatedMembership({ ...boot, reuseRecent: true });
		expect(probed).toHaveLength(4);
		probed.length = 0;
		forgetRecentMiss();
		await probeFederatedMembership({ ...boot, reuseRecent: true });
		expect(probed).toHaveLength(4);
	});

	it('does not route whoever signed in meanwhile to the quarter it found', async () => {
		members.add('q2');
		const answer = held(gates, 'q2');
		const search = probeFederatedMembership(boot);
		await settle();
		principal.set('someone else');
		await answer(undefined);
		expect((await search).primary?.canisterId).toBe('q2');
		expect(setActiveQuarter).not.toHaveBeenCalled();
		expect(localStorage.getItem('home_quarter')).toBeNull();
	});

	it('a full scan reports nothing and waits for every quarter', async () => {
		members.add('q1');
		members.add('q3');
		const seen: boolean[] = [];
		const stop = quarterSearch.subscribe((s) => seen.push(s.looking));
		const { hits } = await probeFederatedMembership({ activate: false });
		stop();
		expect(hits.map((h) => h.canisterId)).toEqual(['q1', 'q3']);
		expect(seen).not.toContain(true);
	});
});

describe('tryQuarter', () => {
	it('ends the running search when the quarter the person named knows them', async () => {
		members.add('q3');
		held(gates, 'q1');
		held(gates, 'q2');
		const listed = held(portal.covers, 'q3');
		const search = probeFederatedMembership(boot);
		await settle();
		const tried = tryQuarter(ref('q3', 3));
		await settle();
		expect(portal.asked).toEqual(['q3']);
		await listed(true);
		expect(await tried).toBe('member');
		expect((await search).primary?.canisterId).toBe('q3');
		expect(localStorage.getItem('home_quarter')).toBe('q3');
	});

	it('says when the quarter does not know them, and the search goes on', async () => {
		members.add('q2');
		const answer = held(gates, 'q2');
		const search = probeFederatedMembership(boot);
		await settle();
		expect(await tryQuarter(ref('q1', 1))).toBe('stranger');
		expect(get(quarterSearch).looking).toBe(true);
		await answer(undefined);
		expect((await search).primary?.canisterId).toBe('q2');
	});

	it('says when the quarter could not be asked', async () => {
		down.add('q1');
		expect(await tryQuarter(ref('q1', 1))).toBe('unanswered');
		held(portal.covers, 'q2')(false);
		expect(await tryQuarter(ref('q2', 2))).toBe('unanswered');
	});

	it('makes the quarter theirs when no search is running', async () => {
		members.add('q1');
		expect(await tryQuarter(ref('q1', 1))).toBe('member');
		expect(setActiveQuarter).toHaveBeenCalledWith('q1');
		expect(localStorage.getItem('home_quarter')).toBe('q1');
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
});

