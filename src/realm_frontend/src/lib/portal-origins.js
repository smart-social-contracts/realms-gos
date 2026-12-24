/**
 * The portals that may embed this realm and hand it a member's session. One list for the bridge
 * (portal-bridge.ts), the check of who frames a page (utils/framedByStranger.ts) and the page's frame-ancestors,
 * which scripts/write-portal-origins.js writes into dist/.ic-assets.json5 after each build.
 *
 * An entry is a CSP host source, `scheme://host[:port]`: the host may start with `*.` for any subdomain, and the
 * port may be `*` for any port. Our hosts are only the default: a build for another platform names its own
 * portals in VITE_PORTAL_ORIGINS (separated by commas or spaces), in the environment or in the repo's .env.
 * The portal this realm was deployed for (`portal_url` in /canister_ids.js) always counts.
 */

export const DEFAULT_PORTAL_ORIGINS = [
	'https://gos.earth',
	'https://*.gos.earth',
	'https://realmsgos.org',
	'http://localhost:*',
	'http://*.localhost:*',
	'http://127.0.0.1:*'
];

const HOST_SOURCE = /^(https?):\/\/(\*\.)?([a-z0-9.-]+)(?::(\d+|\*))?$/;

/**
 * @param {string | undefined} configured  VITE_PORTAL_ORIGINS, if the build has one
 * @returns {string[]}
 */
export function portalOriginList(configured) {
	const entries = String(configured || '')
		.split(/[\s,]+/)
		.filter(Boolean);
	for (const entry of entries) {
		if (!HOST_SOURCE.test(entry)) throw new Error(`VITE_PORTAL_ORIGINS: "${entry}" is not scheme://host[:port]`);
	}
	return entries.length ? entries : DEFAULT_PORTAL_ORIGINS;
}

/**
 * Whether `origin` (as a MessageEvent or a frame reports it) is one of the portals in `list`.
 * @param {string} origin
 * @param {string[]} list
 */
export function isPortalOrigin(origin, list) {
	let url;
	try {
		url = new URL(origin);
	} catch {
		return false;
	}
	if (url.origin !== origin) return false;
	return list.some((entry) => matchesHostSource(url, entry));
}

function matchesHostSource(url, entry) {
	const [, scheme, anySubdomain, host, port] = HOST_SOURCE.exec(entry) || [];
	if (!scheme || url.protocol !== `${scheme}:`) return false;
	const hostMatches = anySubdomain ? url.hostname.endsWith(`.${host}`) : url.hostname === host;
	const portMatches = port === '*' || url.port === (port ?? '');
	return hostMatches && portMatches;
}

const BUILT_FOR = portalOriginList(import.meta.env ? import.meta.env.VITE_PORTAL_ORIGINS : undefined);

/**
 * Whether `origin` is a portal this realm takes a session from: one this build names, or the one the realm was
 * deployed for.
 * @param {string} origin
 */
export function isRealmPortal(origin) {
	if (isPortalOrigin(origin, BUILT_FOR)) return true;
	const deployedFor = globalThis.__CANISTER_IDS?.portal_url;
	try {
		return Boolean(deployedFor) && new URL(deployedFor).origin === origin;
	} catch {
		return false;
	}
}
