/**
 * What the app is doing while it finds the visitor's quarter, so the page can say it instead of showing a bare spinner.
 *
 * No canister keeps a list of who lives in which quarter (docs/project/quarters-design.md), so a browser that does not
 * remember the visitor's quarter asks each one. In a city with many quarters that takes a while.
 */
import { get, writable } from 'svelte/store';

/** A row of quarter_directory. */
export interface QuarterRef {
	id: string;
	index: number;
	name: string;
	is_capital: boolean;
}

export interface QuarterSearch {
	/** The quarters are being asked, one after another. False for the single question to a remembered quarter. */
	looking: boolean;
	asked: number;
	total: number;
	quarters: QuarterRef[];
}

const IDLE: QuarterSearch = { looking: false, asked: 0, total: 0, quarters: [] };

export const quarterSearch = writable<QuarterSearch>(IDLE);

/** The portal has been asked for its session and has not answered yet. */
export const waitingForPortal = writable(false);

export function startQuarterSearch(quarters: QuarterRef[], asked = 0): void {
	quarterSearch.set({ looking: true, asked, total: quarters.length, quarters });
}

export function quarterAsked(): void {
	quarterSearch.update((s) => (s.looking ? { ...s, asked: Math.min(s.asked + 1, s.total) } : s));
}

/** The search is over. The list of quarters stays, for the visitor who wants to name theirs. */
export function endQuarterSearch(): void {
	quarterSearch.update((s) => ({ ...IDLE, quarters: s.quarters }));
}

/** Resolves when the quarters start being asked one after another (which a page anyone may read need not wait for). */
export function whenLooking(): { started: Promise<void>; cancel: () => void } {
	let unsubscribe = () => {};
	const started = new Promise<void>((resolve) => {
		unsubscribe = quarterSearch.subscribe((s) => {
			if (s.looking) resolve();
		});
	});
	return { started, cancel: () => unsubscribe() };
}

const plain = (text: string) =>
	text
		.normalize('NFD')
		.replace(/\p{M}/gu, '')
		.toLowerCase()
		.replace(/[^\p{L}\p{N}-]+/gu, ' ')
		.trim();

/**
 * The quarter a person means by what they typed: its number ("12", "quarter 12", "Q12"), its name whatever the accents
 * and capitals, the beginning or a part of a name that only one quarter has, or its canister id. An empty list when no
 * quarter fits; several when more than one does.
 */
export function quartersNamed(text: string, quarters: QuarterRef[]): QuarterRef[] {
	const typed = text.trim();
	if (!typed) return [];
	const byId = quarters.filter((q) => q.id === typed);
	if (byId.length) return byId;
	// The capital's label in the list is "Name (Capital)".
	const wanted = plain(typed.replace(/\s*\([^)]*\)\s*$/, ''));
	if (!wanted) return [];
	const named = quarters.filter((q) => plain(q.name || '') === wanted);
	if (named.length) return named;
	const number = /^(?:[\p{L}]+\s*)?(\d+)$/u.exec(wanted);
	if (number) return quarters.filter((q) => q.index === Number(number[1]));
	const starts = quarters.filter((q) => plain(q.name || '').startsWith(wanted));
	if (starts.length) return starts;
	return quarters.filter((q) => plain(q.name || '').includes(wanted));
}

export function currentQuarters(): QuarterRef[] {
	return get(quarterSearch).quarters;
}
