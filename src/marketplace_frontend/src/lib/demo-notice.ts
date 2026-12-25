import { CONTACT_MAILTO } from './contact.ts';

// The legal pages live on the portal; the marketplace has none of its own. Both texts cover gos.earth and
// realmsgos.org, so each marketplace links its own environment's portal.
export const PRIVACY_URL = 'https://demo.gos.earth/privacy';
export const TERMS_URL = 'https://demo.gos.earth/terms';
export const PRODUCTION_PRIVACY_URL = 'https://gos.earth/privacy';
export const PRODUCTION_TERMS_URL = 'https://gos.earth/terms';
export const REPORT_URL = CONTACT_MAILTO;

/** Where `/canister_ids.js` does not say (a deploy older than the marker), the site's address does. */
const ENVIRONMENT_BY_HOST: Record<string, string> = {
	'realmsgos.org': 'production',
	'www.realmsgos.org': 'production',
	'staging.realmsgos.org': 'staging',
	'demo.realmsgos.org': 'demo',
	'test.realmsgos.org': 'test',
};

/**
 * The environment this marketplace serves. One bundle serves them all: the conductor writes `gos_environment` into
 * `/canister_ids.js` from the environment's sheet (casals*.json). '' when nothing tells.
 */
export function marketplaceEnvironment(
	hostname: string,
	ids: unknown = (globalThis as { __CANISTER_IDS?: unknown }).__CANISTER_IDS
): string {
	const marker = ids && typeof ids === 'object' ? (ids as Record<string, unknown>).gos_environment : undefined;
	// A placeholder the conductor could not fill (`$env.…`) is no answer.
	if (typeof marker === 'string' && marker.trim() && !marker.includes('$')) return marker.trim().toLowerCase();
	const host = hostname.toLowerCase();
	if (host === 'localhost' || host === '127.0.0.1' || host.endsWith('.localhost')) return 'local';
	return ENVIRONMENT_BY_HOST[host] ?? '';
}

export type Notice = 'demo' | 'staging' | 'unknown' | null;

/**
 * The notice of an environment: the demo's on the demo, staging's on staging, none on production, local and test. An
 * environment nobody can tell gets a notice that says so, so a staging or demo site never passes for production.
 */
export function environmentNotice(environment: string): Notice {
	if (environment === 'demo' || environment === 'staging') return environment;
	return ['production', 'local', 'test'].includes(environment) ? null : 'unknown';
}

/** The footer's legal links, in every environment: production's own pages there, the demo's everywhere else. */
export function legalLinks(environment: string): { privacy: string; terms: string } {
	return environment === 'production'
		? { privacy: PRODUCTION_PRIVACY_URL, terms: PRODUCTION_TERMS_URL }
		: { privacy: PRIVACY_URL, terms: TERMS_URL };
}

// Hidden is kept only until the tab is closed (sessionStorage): the notice is back on the next visit, so it never
// disappears for good.
const HIDDEN_KEY = 'marketplaceDemoNoticeHidden';

/**
 * Give it `sessionStorage`, never `localStorage`: hiding lasts for the visit only. `storage` is a getter because
 * reading `sessionStorage` itself throws where site data is blocked.
 */
export function readHiddenForSession(storage: () => Pick<Storage, 'getItem'>): boolean {
	try {
		return storage().getItem(HIDDEN_KEY) === '1';
	} catch {
		return false;
	}
}

export function hideForSession(storage: () => Pick<Storage, 'setItem'>): void {
	try {
		storage().setItem(HIDDEN_KEY, '1');
	} catch {
		/* hidden for this page only */
	}
}
