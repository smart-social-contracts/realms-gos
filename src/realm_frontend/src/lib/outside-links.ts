/**
 * Links to elsewhere, in whatever the realm page shows: what members write, what extensions draw (also with {@html},
 * in a shadow root or in SVG), what codices and manifests name. A link to another site is followed only when it is
 * https (or mailto; or http between two pages of this machine, as in local work), and in a new tab with no hold on this
 * page: never in the realm's own window, where the portal hands its session to the realm.
 */
import { isEmbeddedInPortal, portalOpenExternal } from '$lib/portal-bridge';
import { isLocalHost } from '$lib/portal-origins.js';

const XLINK = 'http://www.w3.org/1999/xlink';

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
	if (url.protocol === 'https:') return 'tab';
	// Local work serves every page over http on this machine: a local page may open another local one.
	const local = url.protocol === 'http:' && isLocalHost(url.hostname) && isLocalHost(new URL(origin).hostname);
	return local ? 'tab' : 'refused';
}

/**
 * The address of the link a click landed on, wherever it is drawn: in the page or in a shadow root inside it, an HTML
 * <a> or <area>, or an SVG <a> (href or xlink:href). Null when the click is on no link.
 */
function clickedHref(event: MouseEvent): string | null {
	for (const node of event.composedPath()) {
		if (!(node instanceof Element) || (node.localName !== 'a' && node.localName !== 'area')) continue;
		const href = node.getAttribute('href') ?? node.getAttributeNS(XLINK, 'href');
		if (href !== null) return href;
	}
	return null;
}

/** Opens `url` in a new tab: through the portal when the page is in its frame, else from here with no opener. */
function openInNewTab(url: string) {
	if (isEmbeddedInPortal() && portalOpenExternal(url)) return;
	window.open(url, '_blank', 'noopener,noreferrer');
}

/** Applies `outsideLinkAction` to every click on a link in the page, before anything else sees it. */
export function guardOutsideLinks(): () => void {
	const onClick = (event: MouseEvent) => {
		const href = clickedHref(event);
		if (href === null) return;
		const action = outsideLinkAction(href, window.location.origin);
		if (action === 'app' || action === 'mail') return;
		event.preventDefault();
		event.stopPropagation();
		if (action === 'tab') openInNewTab(new URL(href, document.baseURI).href);
	};
	window.addEventListener('click', onClick, true);
	return () => window.removeEventListener('click', onClick, true);
}
