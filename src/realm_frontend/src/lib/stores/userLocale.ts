import { writable } from 'svelte/store';
import { applyResolvedLocale } from '$lib/i18n';
import { read, must } from '$lib/realm';

/** Personal locale override from user private_data. Empty = use realm primary. */
export const userLocale = writable('');

export function localeFromPrivateData(privateData: unknown): string {
	if (!privateData || typeof privateData !== 'object' || Array.isArray(privateData)) {
		return '';
	}
	const value = (privateData as { locale?: unknown }).locale;
	return typeof value === 'string' ? value.trim() : '';
}

/** Private data as plain JSON, or {} when it is ciphertext (``enc:v=2:...``) or no JSON object. */
export function plainPrivateData(raw: unknown): Record<string, unknown> {
	if (typeof raw !== 'string' || !raw) return {};
	try {
		const parsed = JSON.parse(raw);
		return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
	} catch {
		return {};
	}
}

/**
 * The member's own language: their profile's ``language``, else a ``locale`` an older version kept in their plain
 * private data, else '' (the realm's primary language).
 */
export function memberLocale(user: { language?: unknown } | null | undefined, rawPrivateData: unknown): string {
	const language = typeof user?.language === 'string' ? user.language.trim() : '';
	return language || localeFromPrivateData(plainPrivateData(rawPrivateData));
}

type Run = (operation: string, args: Record<string, unknown>) => Promise<{ ok: boolean; error?: string }>;

/**
 * Save the member's language with ``profile_update``; their private data is neither read nor written for it. A
 * language is a BCP 47 tag, so the choice of the realm's primary language is saved as that tag. Returns it.
 */
export async function saveMemberLanguage(run: Run, locale: string, primaryLanguage: string): Promise<string> {
	const language = locale || primaryLanguage;
	const response = await run('profile_update', { language });
	if (!response.ok) throw new Error(response.error || 'Could not save language preference.');
	return language;
}

export function applyStoredUserLocale(
	locale: string,
	languages: readonly string[] = ['en'],
	primaryLanguage = 'en'
): void {
	userLocale.set(locale);
	applyResolvedLocale({
		userLocale: locale,
		languages,
		primaryLanguage
	});
}

/** ``_actor`` is ignored: the locale comes from ``read('me')`` on the realm backend. */
export async function refreshUserLocale(_actor?: unknown): Promise<void> {
	try {
		const me = await must(read('me'));
		const locale = memberLocale(me.user, me.private_data);
		userLocale.set(locale);
		const { get } = await import('svelte/store');
		const { realmInfo } = await import('$lib/stores/realmInfo');
		const realm = get(realmInfo);
		applyResolvedLocale({
			userLocale: locale,
			languages: realm.languages,
			primaryLanguage: realm.primaryLanguage
		});
	} catch {
		// Anonymous or unjoined callers have no personal locale.
	}
}
