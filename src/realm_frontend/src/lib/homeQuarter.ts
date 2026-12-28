/**
 * Which quarter is the visitor's, as far as this browser knows, and where it keeps the answer.
 *
 * No canister holds a list of who lives where (docs/project/quarters-design.md). The browser remembers, and when it does
 * not, the sign-in step (/join) asks the visitor. No other page asks the quarters one after another.
 *
 * The answer is kept per person, on the device or (when they untick "save") until they sign out or close the tab. The
 * device keeps it across sign-outs. A person is written down as a short hash of their principal.
 */
import { writable } from 'svelte/store';
import { isRealmQuarter } from '$lib/realmQuarters';

export type HomeQuarterStatus =
	/** Nobody is signed in, or the quarter this browser remembers is being asked. */
	| 'checking'
	/** The visitor's quarter recognized them. */
	| 'known'
	/** Signed in, and this browser cannot tell which quarter is theirs: the sign-in step asks. */
	| 'needed'
	/** Every quarter was asked, or the realm has only one: they are a member of none. */
	| 'none';

export interface HomeQuarter {
	status: HomeQuarterStatus;
	/** Why the remembered quarter does not do (`needed` only): it no longer knows them, or it did not answer. */
	problem?: { quarter: string; why: 'left' | 'silent' };
}

export const homeQuarter = writable<HomeQuarter>({ status: 'checking' });

/** The "save my quarter on this device" box of the sign-in step. */
export const saveOnDevice = writable(true);

/** In localStorage the people who used this browser, last one first; in sessionStorage this tab's visitor. */
const KEY = 'home_quarter';
const MAX_PEOPLE = 10;

/** [person, quarter id]; `quarter` is '' for someone every quarter said no to. */
type Entry = [person: string, quarter: string];

/** Also kept here: storage can be blocked inside the portal's frame. */
let current: Entry | null = null;

const device = () => localStorage;
const tab = () => sessionStorage;

/** The stored JSON; null when there is none, it is not JSON, or storage is blocked. */
function read(storage: () => Storage): unknown {
	try {
		return JSON.parse(storage().getItem(KEY) ?? 'null');
	} catch {
		return null;
	}
}

function write(storage: () => Storage, value: unknown): void {
	try {
		if (value === null) storage().removeItem(KEY);
		else storage().setItem(KEY, JSON.stringify(value));
	} catch {
		// full or blocked: `current` has it
	}
}

const isEntry = (e: unknown): e is Entry =>
	Array.isArray(e) && e.length === 2 && e.every((part) => typeof part === 'string');

function tabEntry(): Entry | null {
	const entry = read(tab);
	return isEntry(entry) ? entry : null;
}

function deviceEntries(): Entry[] {
	const entries = read(device);
	return Array.isArray(entries) ? entries.filter(isEntry) : [];
}

/**
 * The quarter a browser kept before 0.8.3: one bare canister id, for whoever signed in last. It is tried once, for the
 * first person who signs in after the upgrade (recognizeVisitor): it becomes theirs when that quarter knows them, and
 * goes either way. '' when there is none.
 */
export function earlierQuarter(): string {
	try {
		const value = device().getItem(KEY) ?? '';
		return /^[a-z2-7]{5}(-[a-z2-7]{1,5})+$/.test(value) ? value : '';
	} catch {
		return '';
	}
}

export function dropEarlierQuarter(): void {
	if (earlierQuarter()) write(device, null);
}

/** The SHA-256 of a text in UTF-8, in hex; '' where the browser has no Web Crypto (a page that is not served securely). */
export async function sha256Hex(text: string): Promise<string> {
	if (!globalThis.crypto?.subtle) return '';
	const hash = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text)));
	return [...hash].map((byte) => byte.toString(16).padStart(2, '0')).join('');
}

/** '' where there is no Web Crypto: then nothing is saved on the device. */
const tagOf = async (principal: string): Promise<string> => (await sha256Hex(principal)).slice(0, 16);

/** The quarter this browser remembers for this person: its id, '' when they are a member of none, null when it does not know. */
export async function rememberedQuarter(principal: string): Promise<string | null> {
	const person = await tagOf(principal);
	const known = [current, tabEntry(), ...deviceEntries()].find((entry) => entry?.[0] === person);
	return known ? known[1] : null;
}

/**
 * The quarter to have ready before it is known who is visiting: the last one used here. The portal verifies it first;
 * it is asked about a visitor only when it is the one remembered for them.
 */
export function likelyQuarter(): string {
	return (current ?? tabEntry() ?? deviceEntries()[0])?.[1] ?? earlierQuarter();
}

/** Put `quarter` (null for nothing) in place of what was remembered for this person, on the device or for this tab. */
async function keep(principal: string, quarter: string | null, onDevice?: boolean): Promise<void> {
	const person = await tagOf(principal);
	const entry: Entry | null = quarter === null ? null : [person, quarter];
	const entries = deviceEntries();
	const others = entries.filter((e) => e[0] !== person);
	const saved = !!entry && !!person && (onDevice ?? others.length < entries.length);
	current = entry;
	write(tab, saved ? null : entry);
	write(device, [...(saved ? [entry] : []), ...others].slice(0, MAX_PEOPLE));
}

/**
 * Remember this person's quarter, on the device or only for this tab; by default where it was remembered already. Only
 * the capital or a quarter the realm's directory lists is remembered.
 */
export async function rememberQuarter(principal: string, quarter: string, onDevice?: boolean): Promise<void> {
	if (!(await isRealmQuarter(quarter))) {
		console.warn(`${quarter || '(none)'} is not a quarter of this realm: not remembered`);
		return;
	}
	await keep(principal, quarter, onDevice);
}

/** Every quarter said it does not know them. Kept for this tab, so that its pages open without asking again. */
export const rememberNoQuarter = (principal: string) => keep(principal, '', false);

/** Their quarter no longer knows them. */
export const forgetQuarter = (principal: string) => keep(principal, null, false);

/** Signing out: what was only for this tab goes, what the person saved on the device stays. */
export function signedOut(): void {
	current = null;
	write(tab, null);
	homeQuarter.set({ status: 'checking' });
	saveOnDevice.set(true);
}

/** Pages anyone may read, and the two that only send the visitor on. */
export function isPublicPage(pathname: string): boolean {
	return ['/', '/dashboard'].includes(pathname) || /^\/extensions\/public_dashboard(\/|$)/.test(pathname);
}

/** The sign-in step, and the page to come back to (`next`, an in-realm path). */
export function signInStepHref(next = '', { all = false } = {}): string {
	const params = new URLSearchParams();
	if (next) params.set('next', next);
	if (all) params.set('quarters', 'all');
	const query = params.toString();
	return `/join${query ? `?${query}` : ''}`;
}

/** The page `next` names, when it is a page of this realm other than the sign-in step. */
export function pageToReturnTo(search: string): string {
	const next = new URLSearchParams(search).get('next') || '';
	const inRealm = /^\/(?![/\\])/.test(next) && new URL(next, 'https://realm.invalid').host === 'realm.invalid';
	return inRealm && !/^\/join([/?#]|$)/.test(next) ? next : '';
}
