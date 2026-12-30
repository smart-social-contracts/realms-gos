import { isRealmPortal } from '$lib/portal-origins.js';

/**
 * Whether this page sits inside a frame of a site that is neither this realm nor the portal. A page where a member
 * decides must not be shown there: the site around it could cover the buttons or click them.
 */
export function framedByStranger(): boolean {
	if (typeof window === 'undefined' || window.self === window.top) return false;
	const ancestors = window.location.ancestorOrigins;
	let parent = ancestors?.length ? ancestors[0] : '';
	if (!parent && document.referrer) {
		try {
			parent = new URL(document.referrer).origin;
		} catch {
			parent = '';
		}
	}
	return !parent || !(parent === window.location.origin || isRealmPortal(parent));
}
