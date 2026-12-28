import demoNoticeDefaults from './demo_notice_defaults.json';
import { CUSTOM_TOKEN_ID, type SharedTokenOption } from '$lib/setup/sharedTokens';

export type DemoNoticeBodies = Record<string, string>;

/** The host's Legal English notice, shown when the realm stores no English body of its own. */
export const DEFAULT_DEMO_NOTICE_EN: string = demoNoticeDefaults.en;

export const NOTICE_LOCALE_SLOTS = [
	'en',
	'es',
	'de',
	'fr',
	'it',
	'zh-CN',
	'ca-valencia'
] as const;

export function noticeTranslationSlots(
	slots: readonly string[] = NOTICE_LOCALE_SLOTS
): string[] {
	return slots.filter((loc) => loc !== 'en');
}

export function filledNoticeTranslationCount(
	bodies: DemoNoticeBodies | null | undefined
): number {
	const map = bodies && typeof bodies === 'object' ? bodies : {};
	return noticeTranslationSlots().filter((loc) => String(map[loc] || '').trim()).length;
}

export function defaultDisableMonetaryTokens(network?: string | null): boolean {
	const n = (network || '').trim().toLowerCase();
	return n === 'staging' || n === 'demo' || n === 'test';
}

export function defaultDemoNotice(network?: string | null): boolean {
	const n = (network || '').trim().toLowerCase();
	return n === 'staging' || n === 'demo';
}

export function resolveDisableMonetaryTokens(
	explicit: boolean | null | undefined,
	network?: string | null
): boolean {
	if (typeof explicit === 'boolean') return explicit;
	return defaultDisableMonetaryTokens(network);
}

export function resolveDemoNoticeEnabled(
	explicit: boolean | null | undefined,
	network?: string | null
): boolean {
	if (typeof explicit === 'boolean') return explicit;
	return defaultDemoNotice(network);
}

/** Join shows the notice unless skip_terms. II bypass does not skip it. */
export function shouldShowJoinNotice(
	demoNotice: boolean,
	skipTerms: boolean
): boolean {
	return demoNotice && !skipTerms;
}

/** Join shows the Terms & Conditions when there is no demo notice to show in their place. */
export function shouldShowJoinTerms(
	demoNotice: boolean,
	skipTerms: boolean
): boolean {
	return !demoNotice && !skipTerms;
}

/**
 * Whether the founder can choose a catalog token: not one its host marks unavailable, nor real money where the realm
 * disables it. A custom ledger is the founder's own choice and always stays open.
 */
export function isTokenChoiceSelectable(
	token: { monetary: boolean; available: boolean } | undefined,
	monetaryDisabled: boolean
): boolean {
	return !token || (token.available && !(token.monetary && monetaryDisabled));
}

/** The token step continues with a token the founder may still choose, or a custom one that is filled in. */
export function isTokenContinueDisabled(
	busy: boolean,
	choice: string,
	options: SharedTokenOption[],
	monetaryDisabled: boolean,
	custom: string[]
): boolean {
	if (busy || !choice) return true;
	if (choice === CUSTOM_TOKEN_ID) return custom.some((value) => !value.trim());
	return !isTokenChoiceSelectable(options.find((token) => token.id === choice), monetaryDisabled);
}

/** Locale → body: the stored bodies, with English seeded from Legal. Translations are never invented. */
export function resolveDemoNoticeBodies(stored: unknown): DemoNoticeBodies {
	const map: DemoNoticeBodies = {};
	if (stored && typeof stored === 'object' && !Array.isArray(stored)) {
		for (const [loc, body] of Object.entries(stored)) {
			if (typeof body === 'string') map[loc] = body;
		}
	}
	return { ...map, en: map.en?.trim() ? map.en : DEFAULT_DEMO_NOTICE_EN };
}

export function resolveDemoNoticeView(
	bodies: DemoNoticeBodies | null | undefined,
	primaryLanguage: string
): {
	english: string;
	primary: string;
	primaryLanguage: string;
	showPrimary: boolean;
} {
	const map = bodies && typeof bodies === 'object' ? bodies : {};
	const english = String(map.en || '').trim();
	const primary = (primaryLanguage || 'en').trim() || 'en';
	const primaryBody = primary === 'en' ? '' : String(map[primary] || '').trim();
	return {
		english,
		primary: primaryBody,
		primaryLanguage: primary,
		showPrimary: Boolean(primaryBody) && primary !== 'en'
	};
}
