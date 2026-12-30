/** Puts the page under test in the portal's frame, the way the portal embeds a realm, for the bridge's tests. */

export const PORTAL_ORIGIN = 'https://staging.gos.earth';

/** Makes `window.parent` another window, as when this page is the realm frame of a portal. */
export function frameInPortal(): Window {
	const frame = document.createElement('iframe');
	document.body.appendChild(frame);
	const portal = frame.contentWindow!;
	Object.defineProperty(window, 'parent', { value: portal, configurable: true });
	return portal;
}

/** The portal's `bridge:init` with `port`: by default from the window that embeds this page, at a portal's origin. */
export function sendBridgeInit(
	port: MessagePort | undefined,
	{ origin = PORTAL_ORIGIN, source = window.parent as Window | null } = {}
) {
	window.dispatchEvent(
		new MessageEvent('message', {
			data: { type: 'bridge:init', version: '1' },
			origin,
			source,
			ports: port ? [port] : []
		})
	);
}
