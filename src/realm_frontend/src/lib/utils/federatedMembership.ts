/**
 * Federated membership probe (issue #156).
 *
 * There is no central principal→quarter index: a canister says only whether it knows the caller, with read('me').
 *
 * - `recognizeVisitor`: what every page does when a session arrives. One question: to the quarter this browser
 *   remembers, or to the realm itself when it remembers none.
 * - `tryQuarter` and `searchQuarters`: the sign-in step (/join) only. The quarter the visitor names, or each quarter in
 *   turn, which also keeps a returning member from registering twice.
 */
import { get } from 'svelte/store';
import type { Readable } from 'svelte/store';
import type { Reply } from '$lib/realm';
import type { QuarterRef } from '$lib/stores/quarterSearch';
import {
	dropEarlierQuarter,
	earlierQuarter,
	forgetQuarter,
	homeQuarter,
	likelyQuarter,
	rememberNoQuarter,
	rememberQuarter,
	rememberedQuarter,
	saveOnDevice
} from '$lib/homeQuarter';
import { isRealmQuarter, noteDirectory } from '$lib/realmQuarters';
import { formatQuarterLabel } from './quarterLabels';

const TRY_TIMEOUT_MS = 20_000;

/**
 * ``read('me')`` in the shape of the old get_my_user_status reply (``data.userGet``), which
 * membership callers read. Fails when the caller is not a user here. ``departments`` is always
 * empty: ``me`` does not list seats. A member who holds every permission, as the founder does from their seat in the
 * root department, has the administrator's screens.
 */
export function userStatusFromMe(reply: Reply): any {
	if (!reply.ok) return { success: false, data: { error: reply.error } };
	const user = reply.user;
	if (!user.profiles) return { success: false, data: { error: 'not a user of this realm' } };
	const holdsAll = user.profiles.length > 0 && reply.permissions?.includes('all');
	return {
		success: true,
		data: {
			userGet: {
				principal: user.id,
				nickname: user.nickname ?? '',
				avatar: user.avatar ?? '',
				profiles: holdsAll ? [...new Set([...user.profiles, 'admin'])] : user.profiles,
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

export type SearchResult = {
	/** The quarters that know the caller: all of them, or the first when the search stopped there. */
	hits: MembershipHit[];
	capitalId: string;
	/** How many could not be asked. When no quarter knew the caller, "not a member" is then not certain. */
	unanswered: number;
	/** The caller named their quarter before the search came to it (`tryQuarter`). */
	named: boolean;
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

/** The app talks to this canister from now on. */
async function routeTo(hit: MembershipHit, capitalId: string): Promise<void> {
	// @ts-ignore
	const { setActiveQuarter } = await import('$lib/canisters');
	// @ts-ignore
	const { activeQuarterId } = await import('$lib/stores/quarters');
	const inCapital = !hit.canisterId || hit.isCapital || hit.canisterId === capitalId;
	const quarter = inCapital ? null : hit.canisterId;
	activeQuarterId.set(quarter);
	await setActiveQuarter(quarter);
}

/** Make this the quarter of the person signed in: the app talks to it, and the browser remembers it as they chose. */
export async function activateMembership(hit: MembershipHit, capitalId: string): Promise<void> {
	await routeTo(hit, capitalId);
	await rememberQuarter(await caller(), hit.canisterId || capitalId, get(saveOnDevice));
	homeQuarter.set({ status: 'known' });
}

async function caller(): Promise<string> {
	// @ts-ignore
	const { principal } = await import('$lib/stores/auth.js');
	return String(get(principal as Readable<string>) || '');
}

/**
 * A user record's `assigned_quarter` is only a hint (it can point at a quarter
 * that never received the record). Returns a hit for it only when it is one of the
 * realm's quarters and recognizes the caller; otherwise the caller should stay where
 * they were found.
 */
export async function verifyAssignedQuarter(primary: MembershipHit): Promise<MembershipHit | null> {
	const assigned = String(primary.response?.data?.userGet?.assigned_quarter || '').trim();
	if (!assigned || assigned === primary.canisterId) return null;
	if (!(await isRealmQuarter(assigned))) {
		console.warn(`assigned_quarter ${assigned} is not a quarter of this realm; staying on ${primary.canisterId}`);
		return null;
	}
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

type Federation = {
	capitalId: string;
	selfId: string;
	quarters: QuarterRef[];
	read: (name: string, args?: object) => Promise<Reply>;
	createQuarterActor: (id: string) => Promise<any>;
};

/** What a quarter answers to "am I a member here?"; 'unanswered' when it could not be asked. */
export type QuarterAnswer = 'member' | 'stranger' | 'unanswered';
type Answer = MembershipHit | 'stranger' | 'unanswered';

async function readFederation(): Promise<Federation> {
	const { read, must } = await import('$lib/realm');
	// @ts-ignore
	const { createQuarterActor } = await import('$lib/canisters');
	const calls = { read, createQuarterActor };
	try {
		const directory = await must(read('quarter_directory'));
		noteDirectory(directory);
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
): Promise<Answer> {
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

const isHit = (answer: Answer): answer is MembershipHit => typeof answer !== 'string';

/**
 * Who is this, as a member? Asks one canister: the quarter this browser remembers for them, or the realm itself when it
 * remembers none. The `homeQuarter` store then says whether the sign-in step has to ask which quarter is theirs.
 * Returns the membership, now active, or null.
 */
export async function recognizeVisitor(): Promise<MembershipHit | null> {
	const who = await caller();
	homeQuarter.set({ status: 'checking' });
	const { whenPortalCovers, requestQuarterFirst } = await import('$lib/portal-bridge');
	const { knownQuarters } = await import('$lib/stores/quarterSearch');
	const [federation, mine] = await Promise.all([readFederation(), rememberedQuarter(who)]);
	const { quarters, capitalId } = federation;
	knownQuarters(quarters);
	// Before 0.8.3 the browser kept one quarter, for whoever signed in last: the first person after the upgrade tries it.
	const earlier = mine === null ? earlierQuarter() : '';
	const kept = mine ?? (earlier || null);
	// Only a quarter the realm lists is asked: one it no longer lists, or never did, is as good as none.
	const remembered = kept && !(await isRealmQuarter(kept)) ? null : kept;

	const asked: QuarterRef = remembered
		? (quarters.find((q) => q.id === remembered) ?? { id: remembered, is_capital: false, index: -1, name: '' })
		: quarters[0];
	if (remembered && remembered !== likelyQuarter()) requestQuarterFirst(remembered);
	const answer = (await whenPortalCovers(asked.id, TRY_TIMEOUT_MS)) ? await askQuarter(asked, federation) : 'unanswered';
	if ((await caller()) !== who) return null; // someone else now: their own question sets the store
	if ((await rememberedQuarter(who)) !== mine) return recognizeVisitor(); // they named it meanwhile
	if (earlier) dropEarlierQuarter();

	if (isHit(answer)) {
		const hit = (await verifyAssignedQuarter(answer)) ?? answer;
		if ((await caller()) !== who) return null;
		await routeTo(hit, capitalId);
		if (remembered) await rememberQuarter(who, hit.canisterId, earlier ? true : undefined);
		homeQuarter.set({ status: 'known' });
		return hit;
	}
	if (mine && !remembered && !capitalId) {
		// The realm's directory could not be read, so the quarter remembered for them could not be checked.
		homeQuarter.set({ status: 'needed', problem: { quarter: mine, why: 'silent' } });
	} else if (remembered && !earlier) {
		if (answer === 'stranger') await forgetQuarter(who);
		const why = answer === 'stranger' ? 'left' : 'silent';
		homeQuarter.set({ status: 'needed', problem: { quarter: formatQuarterLabel(asked), why } });
	} else {
		homeQuarter.set({ status: mine === '' || quarters.length < 2 ? 'none' : 'needed' });
	}
	return null;
}

/** The search, while one is running: the person can end it by naming their quarter. */
let running: { federation: Federation; end: () => void } | null = null;

/**
 * Ask each quarter in turn whether it knows the caller. Only the sign-in step does this: in a city with many quarters
 * it takes a while, and the `quarterSearch` store says how far it is. Stops at the first that does, which becomes the
 * caller's quarter, or (`all`) asks every one and leaves the choice to them.
 */
export async function searchQuarters({ all = false } = {}): Promise<SearchResult> {
	const who = await caller();
	const { whenPortalCovers } = await import('$lib/portal-bridge');
	const { startQuarterSearch, quarterAsked, endQuarterSearch } = await import('$lib/stores/quarterSearch');
	const federation = await readFederation();
	const { capitalId, quarters } = federation;

	const answers = new Map<string, Answer>();
	const limited = concurrencyLimit(PROBE_CONCURRENCY);
	let over = false;
	let named = false;
	let stop = () => {};
	const stopped = new Promise<void>((resolve) => (stop = resolve));
	const search = {
		federation,
		end: () => {
			named = true;
			stop();
		}
	};
	running = search;
	startQuarterSearch(quarters);
	const everyone = Promise.all(
		quarters.map(async (q) => {
			// The portal clears a realm's quarters for use one by one: ask each as soon as it is.
			const covered = await whenPortalCovers(q.id);
			if (over) return;
			const answer = covered
				? await limited(async () => (over ? 'unanswered' : askQuarter(q, federation)))
				: 'unanswered';
			if (over) return;
			quarterAsked();
			answers.set(q.id, answer);
			if (isHit(answer) && !all) stop();
		})
	);
	await Promise.race([everyone, stopped]);
	over = true;
	if (running === search) running = null;
	endQuarterSearch();

	const hits = quarters.map((q) => answers.get(q.id)).filter((a): a is MembershipHit => !!a && isHit(a));
	const unanswered = [...answers.values()].filter((a) => a === 'unanswered').length;
	// When they named it, `tryQuarter` settles them in. They may also have signed out, or in as someone else.
	if (!all && !named && (await caller()) === who) {
		if (hits.length) {
			await activateMembership(hits[0], capitalId);
		} else {
			if (!unanswered) await rememberNoQuarter(who);
			homeQuarter.set({ status: 'none' });
		}
	}
	return { hits, capitalId, unanswered, named };
}

/** Ask the quarter a person says is theirs. When it knows them it becomes their quarter, and a running search ends. */
export async function tryQuarter(q: QuarterRef): Promise<QuarterAnswer> {
	const { requestQuarterFirst, whenPortalCovers } = await import('$lib/portal-bridge');
	const who = await caller();
	const search = running;
	const federation = search?.federation ?? (await readFederation());
	requestQuarterFirst(q.id);
	if (!(await whenPortalCovers(q.id, TRY_TIMEOUT_MS))) return 'unanswered';
	const answer = await askQuarter(q, federation);
	if (!isHit(answer)) return answer;
	if ((await caller()) !== who) return 'unanswered';
	search?.end();
	await activateMembership(answer, federation.capitalId);
	return 'member';
}
