// A sandboxed extension's frame, in Chromium and Firefox: it runs its own site's script and style, loads and fetches
// nothing from another site, and can neither navigate itself away nor send a form. Each refusal has its control: the
// same page with no policy reaches the other site, so the test would see what got through.
//
// Two local servers stand for the realm (http://localhost:<port>) and another site (http://127.0.0.1:<port>). The
// realm's page carries its own policy, static/.ic-assets.json5 (without upgrade-insecure-requests, which only moves
// http to https), and the extension's files the header the realm serves them with, core/frontend.py EXT_POLICY.
import { expect, test } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { createServer, type IncomingMessage, type Server, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import { fileURLToPath } from 'node:url';

const HERE = fileURLToPath(new URL('.', import.meta.url));
const assets = readFileSync(`${HERE}../../static/.ic-assets.json5`, 'utf8');
const REALM_POLICY = assets.match(/"Content-Security-Policy": "([^"]+)"/)![1].replace('upgrade-insecure-requests;', '');
const backend = readFileSync(`${HERE}../../../realm_backend/core/frontend.py`, 'utf8');
const EXT_POLICY = [...backend.match(/EXT_POLICY = \(([\s\S]*?)\)\n/)![1].matchAll(/"([^"]*)"/g)].map((m) => m[1]).join('');

let realm: Server;
let other: Server;
let REALM = '';
let OTHER = '';
/** The paths the other site was asked for. */
let reached: string[] = [];

const listen = (server: Server) =>
	new Promise<string>((resolve) => server.listen(0, '127.0.0.1', () => resolve(String((server.address() as AddressInfo).port))));

/** The frame's pages: `/ext/...` with the realm's header, `/plain/...` the same with none (the controls). */
function framePage(name: string): string {
	const scripts: Record<string, string> = {
		own: '<link rel="stylesheet" href="own.css"><script src="own.js"></script>',
		loads: `<script src="${OTHER}/script.js"></script><script src="loads.js"></script>`,
		away: '<script src="away.js"></script>',
		form: '<script src="form.js"></script>',
		reload: '<script src="reload.js"></script>',
	};
	return `<!doctype html><html><body>${scripts[name]}</body></html>`;
}

function frameScript(name: string): string {
	return {
		'own.js': "parent.postMessage({ own: getComputedStyle(document.body).color }, '*');",
		'loads.js': `fetch('${OTHER}/fetch').catch(() => {}); new Image().src = '${OTHER}/image.png'; parent.postMessage('tried', '*');`,
		'away.js': `location.href = '${OTHER}/landing?read=secret';`,
		// Once loaded, as an extension that reloads itself does.
		'reload.js': "addEventListener('load', () => setTimeout(() => { if (!location.search) location.replace(location.pathname + '?again=1'); }, 50));",
		'form.js': `const f = document.createElement('form'); f.method = 'post'; f.action = '${OTHER}/form';
			const i = document.createElement('input'); i.name = 'read'; i.value = 'secret'; f.append(i); document.body.append(f); f.submit();`,
	}[name]!;
}

function serveRealm(req: IncomingMessage, res: ServerResponse) {
	const url = new URL(req.url!, REALM);
	const send = (type: string, body: string, policy?: string) => {
		res.writeHead(200, { 'Content-Type': type, ...(policy ? { 'Content-Security-Policy': policy } : {}) });
		res.end(body);
	};
	const m = url.pathname.match(/^\/(ext|plain)\/board\/1\.0\.0\/frontend\/dist\/(\w+)\.(html|js|css)$/);
	if (m) {
		const policy = m[1] === 'ext' ? EXT_POLICY : undefined;
		if (m[3] === 'html') return send('text/html', framePage(m[2]), policy);
		if (m[3] === 'css') return send('text/css', 'body { color: rgb(1, 2, 3); }', policy);
		return send('application/javascript', frameScript(`${m[2]}.js`), policy);
	}
	// An in-page extension's module and a library it loads, served with the extension header.
	if (url.pathname === '/ext/mod/1.0.0/frontend/dist/index.js') return send('application/javascript', 'export const loaded = "module";', EXT_POLICY);
	if (url.pathname === '/ext/mod/1.0.0/frontend/dist/lib.js') return send('application/javascript', 'self.LIB = "worker";', EXT_POLICY);
	if (url.pathname === '/realm.js') {
		return send('application/javascript', `window.got = []; addEventListener('message', (e) => window.got.push(e.data));
			// A frame made as lib/extension-loader.ts makes it, and the loads it fires.
			window.loadsOf = async (page) => {
				const frame = document.createElement('iframe');
				frame.setAttribute('sandbox', 'allow-scripts allow-modals');
				frame.src = '/ext/board/1.0.0/frontend/dist/' + page + '.html';
				let loads = 0;
				frame.addEventListener('load', () => (loads += 1));
				document.body.appendChild(frame);
				await new Promise((resolve) => setTimeout(resolve, 1500));
				return loads;
			};
			window.inPage = async () => {
				const { loaded } = await import('/ext/mod/1.0.0/frontend/dist/index.js');
				const code = "importScripts('${REALM}/ext/mod/1.0.0/frontend/dist/lib.js'); postMessage(self.LIB);";
				const worker = new Worker(URL.createObjectURL(new Blob([code], { type: 'text/javascript' })));
				const fromWorker = await new Promise((resolve) => (worker.onmessage = (e) => resolve(e.data)));
				return [loaded, fromWorker];
			};`);
	}
	if (url.pathname === '/realm.html') {
		// The realm page, with its policy, framing the extension as the realm does; ?plain=1 is the control.
		const plain = url.searchParams.get('plain') === '1';
		const frame = `/${plain ? 'plain' : 'ext'}/board/1.0.0/frontend/dist/${url.searchParams.get('frame') ?? 'own'}.html`;
		const sandbox = plain ? 'allow-scripts allow-modals allow-forms' : 'allow-scripts allow-modals';
		return send('text/html', `<!doctype html><script src="/realm.js"></script><iframe sandbox="${sandbox}" src="${frame}"></iframe>`,
			plain ? undefined : REALM_POLICY);
	}
	res.writeHead(404).end();
}

test.beforeAll(async () => {
	other = createServer((req, res) => {
		reached.push(new URL(req.url!, 'http://x').pathname);
		res.writeHead(200, { 'Content-Type': req.url?.endsWith('.js') ? 'application/javascript' : 'text/html' });
		res.end(req.url?.endsWith('.js') ? "parent.postMessage('other site ran', '*');" : 'other site');
	});
	OTHER = `http://127.0.0.1:${await listen(other)}`;
	realm = createServer(serveRealm);
	const port = await listen(realm);
	REALM = `http://localhost:${port}`;
});

test.afterAll(() => {
	realm?.close();
	other?.close();
});

test.beforeEach(() => {
	reached = [];
});

const settle = (ms = 1500) => new Promise((resolve) => setTimeout(resolve, ms));

test("a sandboxed frame runs its own site's script and style, in its opaque origin", async ({ page }) => {
	await page.goto(`${REALM}/realm.html?frame=own`);
	await expect.poll(() => page.evaluate(() => (window as any).got)).toContainEqual({ own: 'rgb(1, 2, 3)' });
});

test('it loads no script and no image from another site, and fetches nothing', async ({ page }) => {
	await page.goto(`${REALM}/realm.html?frame=loads`);
	await expect.poll(() => page.evaluate(() => (window as any).got)).toContain('tried');
	await settle();
	expect(reached).toEqual([]);
	expect(await page.evaluate(() => (window as any).got)).not.toContain('other site ran');
	await page.goto(`${REALM}/realm.html?frame=loads&plain=1`); // the control
	await expect.poll(() => [...reached].sort()).toEqual(['/fetch', '/image.png', '/script.js']);
});

test('a frame that navigates itself to another site is refused', async ({ page }) => {
	await page.goto(`${REALM}/realm.html?frame=away`);
	await settle();
	expect(reached).toEqual([]);
	await page.goto(`${REALM}/realm.html?frame=away&plain=1`); // the control
	await expect.poll(() => reached).toContain('/landing');
});

test('a frame that sends its data by form is refused', async ({ page }) => {
	await page.goto(`${REALM}/realm.html?frame=form`);
	await settle();
	expect(reached).toEqual([]);
	await page.goto(`${REALM}/realm.html?frame=form&plain=1`); // the control
	await expect.poll(() => reached).toContain('/form');
});

test("an in-page extension's module, and a worker it starts from a blob: URL, load under the realm page's policy", async ({ page }) => {
	await page.goto(`${REALM}/realm.html?frame=own`);
	expect(await page.evaluate(() => (window as any).inPage())).toEqual(['module', 'worker']);
});

test('a frame made as the loader makes it loads once; one that reloads its page loads again', async ({ page }) => {
	await page.goto(`${REALM}/realm.html?frame=own`);
	expect(await page.evaluate(() => (window as any).loadsOf('own'))).toBe(1);
	expect(await page.evaluate(() => (window as any).loadsOf('reload'))).toBe(2);
});
