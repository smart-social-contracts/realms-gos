/**
 * Federated membership probe (issue #156).
 *
 * There is no central principal→quarter index. A returning user's quarter is
 * recovered by probing known canisters with read('me'). Shared by
 * the profiles store (login auto-route) and /join (prevent accidental
 * double-registration).
 */
import { get } from 'svelte/store';
import type { Readable } from 'svelte/store';
import type { Reply } from '$lib/realm';
import type { QuarterRef } from '$lib/stores/quarterSearch';

const TRY_TIMEOUT_MS = 20_000;

/**
 * ``read('me')`` in the shape of the old get_my_user_status reply (``data.userGet``), which
 * membership callers read. Fails when the caller is not a user here. ``departments`` is always
 * empty: ``me`` does not list seats.
 */
export function userStatusFromMe(reply: Reply): any {
	if (!reply.ok) return { success: false, data: { error: reply.error } };
	const user = reply.user;
	if (!user.profiles) return { success: false, data: { error: 'not a user of this realm' } };
	return {
		success: true,
		data: {
			userGet: {
				principal: user.id,
				nickname: user.nickname ?? '',
				avatar: user.avatar ?? '',
				profiles: user.profiles,
				departments: [],
				assigned_quarter: user.home_quarter ?? '',
				private_data: reply.private_data ?? ''
			}
		}
	};
}

export type MembershipHit = {
	canisterId: string;
	isCapital: boolean;
	response: any;
	profiles: string[];
};

export type ProbeResult = {
	/** First hit (preferred: valid cache, else first federated match). */
	primary: MembershipHit | null;
	/** The quarters where the caller has profiles: all of them, or those known when the search stopped. */
	hits: MembershipHit[];
	capitalId: string;
	/** When no quarter recognized the caller: how many could not be asked, so "not a member" is not certain. */
	unanswered: number;
};

export function hasMembership(r: any): boolean {
	return !!(
		r &&
		r.success &&
		r.data &&
		r.data.userGet &&
		(r.data.userGet.profiles || []).length > 0
	);
}

function profilesOf(r: any): string[] {
	return (r?.data?.userGet?.profiles || []) as string[];
}

/**
 * Choose which membership to activate when several exist.
 * Prefers a still-valid localStorage cache; otherwise the first hit.
 */
export function pickPrimaryHit(
	hits: MembershipHit[],
	cachedCanisterId: string = ''
): MembershipHit | null {
	if (!hits.length) return null;
	if (cachedCanisterId) {
		const cached = hits.find((h) => h.canisterId === cachedCanisterId);
		if (cached) return cached;
	}
	return hits[0];
}

/**
 * Activate a membership hit for this browser session (actor + optional cache).
 */
export async function activateMembership(
	hit: MembershipHit,
	capitalId: string,
	options?: { cache?: boolean }
): Promise<void> {
	const cache = options?.cache !== false;
	// @ts-ignore
	const { setActiveQuarter } = await import('$lib/canisters');
	// @ts-ignore
	const { activeQuarterId } = await import('$lib/stores/quarters');

	const cid = hit.canisterId;
	if (cid && !hit.isCapital && cid !== capitalId) {
		activeQuarterId.set(cid);
		await setActiveQuarter(cid);
		if (cache && typeof localStorage !== 'undefined') {
			localStorage.setItem('home_quarter', cid);
		}
	} else {
		activeQuarterId.set(null);
		await setActiveQuarter(null);
		if (cache && typeof localStorage !== 'undefined') {
			// Capital members cache the capital too, so reloads stop at one call.
			if (capitalId) localStorage.setItem('home_quarter', capitalId);
			else localStorage.removeItem('home_quarter');
		}
	}
}

/**
 * A user record's `assigned_quarter` is only a hint (it can point at a quarter
 * that never received the record). Returns a hit for it only when that quarter
 * recognizes the caller; otherwise the caller should stay where they were found.
 */
export async function verifyAssignedQuarter(primary: MembershipHit): Promise<MembershipHit | null> {
	const assigned = String(primary.response?.data?.userGet?.assigned_quarter || '').trim();
	if (!assigned || assigned === primary.canisterId) return null;
	// @ts-ignore
	const { createQuarterActor } = await import('$lib/canisters');
	const { requestQuarterFirst, whenPortalCovers } = await import('$lib/portal-bridge');
	try {
		requestQuarterFirst(assigned);
		if (!(await whenPortalCovers(assigned, TRY_TIMEOUT_MS))) throw new Error('the portal could not verify it');
		const actor = await createQuarterActor(assigned);
		const r = userStatusFromMe(JSON.parse(await actor.read('me', '{}')));
		if (hasMembership(r)) {
			return { canisterId: assigned, isCapital: false, response: r, profiles: profilesOf(r) };
		}
	} catch (e) {
		console.warn('assigned_quarter probe failed for', assigned, e);
	}
	console.warn(
		`assigned_quarter ${assigned} does not recognize the caller; staying on ${primary.canisterId}`
	);
	return null;
}

/** Run at most `limit` of the given calls at a time, in the order they come in. */
export function concurrencyLimit(limit: number): <T>(fn: () => Promise<T>) => Promise<T> {
	let running = 0;
	const waiting: (() => void)[] = [];
	return async (fn) => {
		if (running >= limit) await new Promise<void>((resolve) => waiting.push(resolve));
		else running++;
		try {
			return await fn();
		} finally {
			// A finished call hands its place to the next one.
			const next = waiting.shift();
			if (next) next();
			else running--;
		}
	};
}

const PROBE_CONCURRENCY = 24;
/** How long "a member of no quarter" is not checked again by a caller that accepts it (`reuseRecent`). */
const RECENT_MISS_MS = 60_000;

type Federation = {
	capitalId: string;
	selfId: string;
	quarters: QuarterRef[];
	read: (name: string, args?: object) => Promise<Reply>;
	createQuarterActor: (id: string) => Promise<any>;
};

/** What a quarter answers to "am I a member here?"; 'unanswered' when it could not be asked. */
export type QuarterAnswer = 'member' | 'stranger' | 'unanswered';

async function readFederation(): Promise<Federation> {
	const { read, must } = await import('$lib/realm');
	// @ts-ignore
	const { createQuarterActor } = await import('$lib/canisters');
	const calls = { read, createQuarterActor };
	try {
		const directory = await must(read('quarter_directory'));
		return {
			...calls,
			capitalId: directory.capital,
			selfId: directory.quarters[0].id,
			quarters: directory.quarters.map(
				(q: { id: string; capital: boolean; index?: number; name?: string }) => ({
					id: q.id,
					is_capital: q.capital,
					index: Number(q.index ?? 0),
					name: q.name ?? ''
				})
			)
		};
	} catch (e) {
		console.warn('quarter_directory failed during membership probe:', e);
		return { ...calls, capitalId: '', selfId: '', quarters: [{ id: '', is_capital: true, index: 0, name: '' }] };
	}
}

/** Ask one canister of the realm whether the caller is a member there. */
async function askQuarter(
	q: { id: string; is_capital?: boolean },
	{ capitalId, selfId, read, createQuarterActor }: Federation
): Promise<MembershipHit | 'stranger' | 'unanswered'> {
	const cid = q.id || '';
	try {
		const reply: Reply =
			!cid || cid === selfId
				? await read('me')
				: JSON.parse(await (await createQuarterActor(cid)).read('me', '{}'));
		const r = userStatusFromMe(reply);
		if (!hasMembership(r)) return 'stranger';
		return {
			canisterId: cid || capitalId,
			isCapital: !!(q.is_capital || (capitalId && cid === capitalId) || !cid),
			response: r,
			profiles: profilesOf(r)
		};
	} catch (qe) {
		console.warn('Quarter membership probe failed for', cid || '(capital)', qe);
		return 'unanswered';
	}
}

const isHit = (answer: MembershipHit | 'stranger' | 'unanswered'): answer is MembershipHit =>
	typeof answer !== 'string';

/** The search the app waits for, when one is running: a quarter the person names can end it. */
let running: { federation: Federation; found: (hit: MembershipHit) => void } | null = null;
let recentMiss: { principal: string; at: number; result: ProbeResult } | null = null;

/** Forget that the caller was found in no quarter (they may have joined one since). */
export function forgetRecentMiss(): void {
	recentMiss = null;
}

/**
 * Probe capital + every quarter from quarter_directory for the caller's membership.
 * Prefers a valid localStorage home_quarter cache when it still recognizes the caller.
 *
 * `stopAtCachedHit`: when the cached home quarter still recognizes the caller,
 * return it without probing the other canisters (boot/login only needs the
 * primary; a realm can have dozens of quarters).
 * `stopAtFirstHit`: return as soon as any quarter recognizes the caller. This is the search the
 * app waits for, so it reports its progress in the `quarterSearch` store.
 * `reuseRecent`: accept that a search a moment ago found the caller in no quarter.
 */
export async function probeFederatedMembership(options?: {
	activate?: boolean;
	cache?: boolean;
	stopAtCachedHit?: boolean;
	stopAtFirstHit?: boolean;
	reuseRecent?: boolean;
}): Promise<ProbeResult> {
	const activate = options?.activate !== false;
	const cache = options?.cache !== false;
	const stopAtCachedHit = options?.stopAtCachedHit === true;
	const stopAtFirstHit = options?.stopAtFirstHit === true;

	// @ts-ignore
	const { principal } = await import('$lib/stores/auth.js');
	const who = String(get(principal as Readable<string>) || '');
	if (options?.reuseRecent && recentMiss?.principal === who && Date.now() - recentMiss.at < RECENT_MISS_MS) {
		return recentMiss.result;
	}
	const { whenPortalCovers } = await import('$lib/portal-bridge');
	const { startQuarterSearch, quarterAsked, endQuarterSearch } = await import('$lib/stores/quarterSearch');

	const federation = await readFederation();
	const { capitalId, quarters } = federation;
	const cached =
		typeof localStorage !== 'undefined' ? localStorage.getItem('home_quarter') || '' : '';

	// Prefer probing the cached quarter first so we short-circuit when possible.
	const ordered: QuarterRef[] = [...quarters];
	if (cached) {
		const idx = ordered.findIndex((q) => q.id === cached);
		if (idx > 0) {
			const [pref] = ordered.splice(idx, 1);
			ordered.unshift(pref);
		} else if (idx < 0) {
			ordered.unshift({ id: cached, is_capital: false, index: -1, name: '' });
		}
	}

	const answers = new Map<string, MembershipHit | 'stranger' | 'unanswered'>();
	let remaining = ordered;
	if (stopAtCachedHit && cached && ordered[0]?.id === cached) {
		const answer = (await whenPortalCovers(cached)) ? await askQuarter(ordered[0], federation) : 'unanswered';
		answers.set(cached, answer);
		remaining = isHit(answer) ? [] : ordered.slice(1);
	}

	if (remaining.length) {
		const limited = concurrencyLimit(PROBE_CONCURRENCY);
		let over = false;
		let found: (hit: MembershipHit) => void = () => {};
		const firstHit = new Promise<void>((resolve) => {
			found = (hit) => {
				answers.set(hit.canisterId, hit);
				resolve();
			};
		});
		const search = { federation, found };
		const shown = stopAtFirstHit && ordered.length > 1;
		if (stopAtFirstHit) running = search;
		if (shown) startQuarterSearch(quarters, ordered.length - remaining.length);
		const everyone = Promise.all(
			remaining.map(async (q) => {
				// The portal clears a realm's quarters for use one by one: ask each as soon as it is.
				const covered = await whenPortalCovers(q.id);
				if (over) return;
				const answer = covered
					? await limited(async () => (over ? 'unanswered' : askQuarter(q, federation)))
					: 'unanswered';
				if (over) return;
				if (shown) quarterAsked();
				if (isHit(answer) && stopAtFirstHit) found(answer);
				else answers.set(q.id, answer);
			})
		);
		await (stopAtFirstHit ? Promise.race([everyone, firstHit]) : everyone);
		over = true;
		if (running === search) running = null;
		if (shown) endQuarterSearch();
	}

	const hits = ordered
		.map((q) => answers.get(q.id || capitalId) ?? answers.get(q.id))
		.filter((a): a is MembershipHit => a !== undefined && isHit(a));
	const unanswered = hits.length ? 0 : [...answers.values()].filter((a) => a === 'unanswered').length;
	const primary = pickPrimaryHit(hits, cached);
	const result: ProbeResult = { primary, hits, capitalId, unanswered };
	recentMiss = !primary && stopAtFirstHit ? { principal: who, at: Date.now(), result } : null;

	// The visitor may have signed out, or in as someone else, while the quarters were asked.
	if (primary && activate && String(get(principal as Readable<string>) || '') === who) {
		await activateMembership(primary, capitalId, { cache });
	}

	return result;
}

/**
 * Ask the quarter a person says is theirs, before the ones still to be asked. When it knows them it becomes their
 * active quarter, and the search the app waits for ends there.
 */
export async function tryQuarter(q: QuarterRef): Promise<QuarterAnswer> {
	const { requestQuarterFirst, whenPortalCovers } = await import('$lib/portal-bridge');
	const search = running;
	const federation = search?.federation ?? (await readFederation());
	requestQuarterFirst(q.id);
	if (!(await whenPortalCovers(q.id, TRY_TIMEOUT_MS))) return 'unanswered';
	const answer = await askQuarter(q, federation);
	if (!isHit(answer)) return answer;
	forgetRecentMiss();
	if (search && running === search) search.found(answer);
	else await activateMembership(answer, federation.capitalId, { cache: true });
	return 'member';
}
