/**
 * Where an extension may send the member: a page of this app, never a file the realm serves. An extension's own files
 * (`/ext/…`), the realm's (`/custom/…`) and the app's (`/_app/…`, `/version`, …) are not pages to go to: loaded in the
 * realm's window, a file of the realm's origin would run with the member's session.
 */

/** The first segment of every page of the app, as in src/routes (route groups left out; a test keeps them in step). */
export const APP_SECTIONS: ReadonlySet<string> = new Set([
	'',
	'dashboard',
	'delegations',
	'extensions',
	'identities',
	'join',
	'messages',
	'organization',
	'pay',
	'proposal',
	'settings',
	'setup',
	'welcome'
]);

/** The first segment of `path` once `.` and `..` are resolved as the browser resolves them, or null if it leaves `origin`. */
function sectionOf(path: string, origin: string): string | null {
	const url = new URL(path, origin);
	return url.origin === origin ? url.pathname.split('/')[1] : null;
}

/**
 * The address to go to for an extension's `navigate(path)`, or null when it is not a page of the app. `path` is read as
 * the browser will request it: resolved against `origin`, `.` and `..` resolved (percent-encoded ones too); and as a
 * server that decodes it would read it: percent-decoded and resolved again. Both readings must name a page of the app.
 */
export function appPagePath(path: string, origin: string): string | null {
	if (typeof path !== 'string' || !path.startsWith('/') || path.startsWith('//') || path.includes('\\')) return null;
	try {
		const url = new URL(path, origin);
		if (url.origin !== origin || !APP_SECTIONS.has(url.pathname.split('/')[1])) return null;
		const decoded = sectionOf(decodeURIComponent(url.pathname), origin);
		if (decoded === null || !APP_SECTIONS.has(decoded)) return null;
		return url.pathname + url.search + url.hash;
	} catch {
		return null;
	}
}
