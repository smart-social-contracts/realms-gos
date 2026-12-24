/**
 * Links to elsewhere, in whatever the realm page shows: what members write, what extensions draw (also with {@html}),
 * what codices and manifests name. A link to another site is followed only when it is https (or mailto), and in a new
 * tab with no hold on this page: never in the realm's own window, where the portal hands its session to the realm.
 */
import { isEmbeddedInPortal, portalOpenExternal } from '$lib/portal-bridge';

/** `href` when it is an absolute https address, else null: for a link a manifest, a codex or a member names. */
export function httpsOnly(href: unknown): string | null {
	if (typeof href !== 'string') return null;
	try {
		const url = new URL(href.trim());
		return url.protocol === 'https:' ? url.href : null;
	} catch {
		return null;
	}
}

/**
 * What a click on a link to `href` does, from a page at `origin`: `app` (the page's own: the app goes there),
 * `mail` (the browser hands it to the mail program), `tab` (opened in a new tab) or `refused` (not followed).
 */
export function outsideLinkAction(href: string, origin: string): 'app' | 'mail' | 'tab' | 'refused' {
	let url: URL;
	try {
		url = new URL(href, origin);
	} catch {
		return 'refused';
	}
	if (url.origin === origin) return 'app';
	if (url.protocol === 'mailto:') return 'mail';
	return url.protocol === 'https:' ? 'tab' : 'refused';
}

/** Opens `url` in a new tab: through the portal when the page is in its frame, else from here with no opener. */
function openInNewTab(url: string) {
	if (isEmbeddedInPortal() && portalOpenExternal(url)) return;
	window.open(url, '_blank', 'noopener,noreferrer');
}

/** Applies `outsideLinkAction` to every click on a link in the page, before anything else sees it. */
export function guardOutsideLinks(): () => void {
	const onClick = (event: MouseEvent) => {
		const link = (event.target as Element | null)?.closest?.('a[href]') as HTMLAnchorElement | null;
		if (!link) return;
		const action = outsideLinkAction(link.getAttribute('href') ?? '', window.location.origin);
		if (action === 'app' || action === 'mail') return;
		event.preventDefault();
		event.stopPropagation();
		if (action === 'tab') openInNewTab(new URL(link.href).href);
	};
	window.addEventListener('click', onClick, true);
	return () => window.removeEventListener('click', onClick, true);
}
