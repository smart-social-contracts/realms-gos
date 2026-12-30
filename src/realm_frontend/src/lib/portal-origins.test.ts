import { readFileSync } from 'node:fs';
import { afterEach, describe, expect, it } from 'vitest';
import { DEFAULT_PORTAL_ORIGINS, isPortalOrigin, isRealmPortal, portalOriginList } from './portal-origins.js';

describe('the portals that may embed this realm', () => {
	const ours = portalOriginList(undefined);

	it('are ours by default: production, staging, demo and local work', () => {
		expect(ours).toEqual(DEFAULT_PORTAL_ORIGINS);
		for (const origin of [
			'https://gos.earth',
			'https://staging.gos.earth',
			'https://demo.gos.earth',
			'https://realmsgos.org',
			'http://localhost:5173',
			'http://u6s2n-gx777-77774-qaaba-cai.localhost:8000',
			'http://127.0.0.1:8000'
		]) {
			expect(isPortalOrigin(origin, ours), origin).toBe(true);
		}
	});

	it('are no other origin', () => {
		for (const origin of [
			'null',
			'',
			'https://evil.example',
			'https://gos.earth.evil.example',
			'https://evilgos.earth',
			'http://gos.earth',
			'https://gos.earth:8443',
			'https://bkyz2-fmaaa-aaaaa-qaaaq-cai.icp0.io',
			'https://bkyz2-fmaaa-aaaaa-qaaaq-cai.raw.icp0.io',
			'https://localhost:5173',
			'http://127.0.0.2:8000',
			'https://gos.earth/r/syntropia'
		]) {
			expect(isPortalOrigin(origin, ours), origin).toBe(false);
		}
	});

	it('can be named at build time, replacing ours', () => {
		const theirs = portalOriginList('https://portal.example.org, https://*.portal.example.org http://localhost:3000');
		expect(theirs).toEqual(['https://portal.example.org', 'https://*.portal.example.org', 'http://localhost:3000']);
		expect(isPortalOrigin('https://portal.example.org', theirs)).toBe(true);
		expect(isPortalOrigin('https://eu.portal.example.org', theirs)).toBe(true);
		expect(isPortalOrigin('http://localhost:3000', theirs)).toBe(true);
		expect(isPortalOrigin('http://localhost:3001', theirs)).toBe(false);
		expect(isPortalOrigin('https://gos.earth', theirs)).toBe(false);
	});

	it('refuses a build setting that is not an origin', () => {
		expect(() => portalOriginList('gos.earth')).toThrow(/not scheme:\/\/host/);
		expect(() => portalOriginList('https://gos.earth/r')).toThrow();
		expect(() => portalOriginList('*')).toThrow();
	});

	it('are the frame-ancestors of the page as committed', () => {
		const policy = readFileSync('static/.ic-assets.json5', 'utf8').match(/"Content-Security-Policy": "([^"]+)"/)![1];
		const ancestors = policy.match(/frame-ancestors ([^;]+);/)![1].split(' ');
		expect(ancestors).toEqual(["'self'", ...DEFAULT_PORTAL_ORIGINS]);
	});
});

describe('the frame-ancestors a build writes', () => {
	it('are the portals it was built for', async () => {
		const { withFrameAncestors } = await import('../../scripts/write-portal-origins.js');
		const assets = readFileSync('static/.ic-assets.json5', 'utf8');
		const written = withFrameAncestors(assets, portalOriginList('https://portal.example.org'));
		expect(written).toContain("frame-ancestors 'self' https://portal.example.org;");
		expect(written.replace("frame-ancestors 'self' https://portal.example.org;", '')).toEqual(
			assets.replace(/frame-ancestors [^;]+;/, '')
		);
		expect(withFrameAncestors(assets, portalOriginList(undefined))).toEqual(assets);
	});
});

describe('the portals the page takes its channel from', () => {
	afterEach(() => {
		delete (globalThis as any).location;
	});

	const servedFrom = (hostname: string) => {
		(globalThis as any).location = { hostname };
	};

	it('include the local ones only while the realm page is served from a local host', () => {
		servedFrom('bkyz2-fmaaa-aaaaa-qaaaq-cai.raw.icp0.io');
		expect(isRealmPortal('https://staging.gos.earth')).toBe(true);
		for (const origin of ['http://localhost:8000', 'http://u6s2n-gx777-77774-qaaba-cai.localhost:8000', 'http://127.0.0.1:8000']) {
			expect(isRealmPortal(origin), origin).toBe(false);
		}
		for (const hostname of ['bkyz2-fmaaa-aaaaa-qaaaq-cai.localhost', 'localhost', '127.0.0.1']) {
			servedFrom(hostname);
			expect(isRealmPortal('http://127.0.0.1:8000'), hostname).toBe(true);
			expect(isRealmPortal('http://u6s2n-gx777-77774-qaaba-cai.localhost:8000'), hostname).toBe(true);
		}
	});
});
