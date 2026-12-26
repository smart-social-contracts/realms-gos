// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const portal = vi.hoisted(() => ({ embedded: false, open: vi.fn(() => true) }));
vi.mock('$lib/portal-bridge', () => ({
	isEmbeddedInPortal: () => portal.embedded,
	portalOpenExternal: portal.open
}));

import { guardOutsideLinks, httpsOnly, outsideLinkAction } from './outside-links';

const ORIGIN = 'https://bkyz2-fmaaa-aaaaa-qaaaq-cai.raw.icp0.io';

describe('a link to elsewhere', () => {
	it('is followed only when it is https, or an email address', () => {
		expect(outsideLinkAction('/dashboard', ORIGIN)).toBe('app');
		expect(outsideLinkAction(`${ORIGIN}/proposal/3`, ORIGIN)).toBe('app');
		expect(outsideLinkAction('https://github.com/x', ORIGIN)).toBe('tab');
		expect(outsideLinkAction('mailto:contact@example.org', ORIGIN)).toBe('mail');
		for (const href of ['javascript:alert(1)', 'data:text/html,x', 'http://evil.example', 'blob:x', 'vbscript:x', 'file:///etc']) {
			expect(outsideLinkAction(href, ORIGIN), href).toBe('refused');
		}
	});

	it('may be http only between two pages of this machine, as in local work', () => {
		const local = 'http://bkyz2-fmaaa-aaaaa-qaaaq-cai.localhost:8000';
		expect(outsideLinkAction('http://u6s2n-gx777-77774-qaaba-cai.localhost:8000/r/x', local)).toBe('tab');
		expect(outsideLinkAction('http://127.0.0.1:8000/', local)).toBe('tab');
		expect(outsideLinkAction('http://evil.example/', local)).toBe('refused');
		// A deployed page opens no http link, not even to this machine.
		expect(outsideLinkAction('http://localhost:8000/', ORIGIN)).toBe('refused');
		expect(outsideLinkAction('http://127.0.0.1:8000/', ORIGIN)).toBe('refused');
	});

	it('named by a manifest or a codex is kept only as an https address', () => {
		expect(httpsOnly('https://github.com/a/b')).toBe('https://github.com/a/b');
		expect(httpsOnly(' https://github.com/a/b ')).toBe('https://github.com/a/b');
		for (const href of ['javascript:alert(1)', 'http://x.org', '/relative', '', undefined, 3]) {
			expect(httpsOnly(href), String(href)).toBeNull();
		}
	});
});

describe('a click on a link in the realm page', () => {
	let unguard = () => {};
	let opened: ReturnType<typeof vi.fn>;

	beforeEach(() => {
		portal.embedded = false;
		portal.open.mockClear();
		opened = vi.fn();
		vi.stubGlobal('open', opened);
		unguard = guardOutsideLinks();
	});
	afterEach(() => {
		unguard();
		vi.unstubAllGlobals();
		document.body.innerHTML = '';
	});

	/** Clicks a link to `href`, as an extension or a member's text would draw it; whether the page went there. */
	function click(href: string, target = '') {
		document.body.innerHTML = `<p><a href="${href}" ${target}><span>go</span></a></p>`;
		const event = new MouseEvent('click', { bubbles: true, cancelable: true });
		document.querySelector('span')!.dispatchEvent(event);
		return !event.defaultPrevented;
	}

	it('to another site opens it in a new tab, never in the realm’s window', () => {
		expect(click('https://evil.example/login')).toBe(false);
		expect(opened).toHaveBeenCalledWith('https://evil.example/login', '_blank', 'noopener,noreferrer');
		expect(click('https://docs.example/x', 'target="_self"')).toBe(false);
		expect(opened).toHaveBeenCalledTimes(2);
	});

	it('inside the portal goes through the portal, which opens it from its own window', () => {
		portal.embedded = true;
		expect(click('https://evil.example/login')).toBe(false);
		expect(portal.open).toHaveBeenCalledWith('https://evil.example/login');
		expect(opened).not.toHaveBeenCalled();
	});

	it('to anything but https is not followed', () => {
		for (const href of ['javascript:alert(1)', 'http://evil.example', 'data:text/html,x']) {
			expect(click(href), href).toBe(false);
		}
		expect(opened).not.toHaveBeenCalled();
	});

	it('drawn in an extension’s shadow root is caught too', () => {
		const host = document.createElement('div');
		document.body.append(host);
		const root = host.attachShadow({ mode: 'open' });
		root.innerHTML = '<a href="javascript:alert(1)"><b>go</b></a><a href="https://docs.example/"><i>docs</i></a>';
		const clickOn = (selector: string) => {
			const event = new MouseEvent('click', { bubbles: true, cancelable: true, composed: true });
			root.querySelector(selector)!.dispatchEvent(event);
			return !event.defaultPrevented;
		};
		expect(clickOn('b')).toBe(false);
		expect(opened).not.toHaveBeenCalled();
		expect(clickOn('i')).toBe(false);
		expect(opened).toHaveBeenCalledWith('https://docs.example/', '_blank', 'noopener,noreferrer');
	});

	it('drawn in SVG, with href or xlink:href, is caught too', () => {
		document.body.innerHTML = '<svg><a id="old"><text>old</text></a><a id="new" href="https://evil.example/x"><text>new</text></a></svg>';
		document.getElementById('old')!.setAttributeNS('http://www.w3.org/1999/xlink', 'xlink:href', 'javascript:alert(1)');
		for (const id of ['old', 'new']) {
			const event = new MouseEvent('click', { bubbles: true, cancelable: true });
			document.querySelector(`#${id} text`)!.dispatchEvent(event);
			expect(event.defaultPrevented, id).toBe(true);
		}
		expect(opened).toHaveBeenCalledTimes(1);
		expect(opened).toHaveBeenCalledWith('https://evil.example/x', '_blank', 'noopener,noreferrer');
	});

	it('to a page of the realm, or an email address, is left to the page as before', () => {
		expect(click('/proposal/3')).toBe(true);
		expect(click('mailto:contact@example.org')).toBe(true);
		expect(opened).not.toHaveBeenCalled();
	});
});
