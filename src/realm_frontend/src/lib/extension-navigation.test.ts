import { readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import { APP_SECTIONS, appPagePath } from './extension-navigation';

const ORIGIN = 'https://bkyz2-fmaaa-aaaaa-qaaaq-cai.raw.icp0.io';

/** The first segments of the app's pages: folders of src/routes that hold a page, route groups opened. */
function routeSections(dir = 'src/routes'): string[] {
	const sections: string[] = [];
	for (const name of readdirSync(dir)) {
		const path = join(dir, name);
		if (!statSync(path).isDirectory()) {
			if (name === '+page.svelte') sections.push('');
			continue;
		}
		if (name.startsWith('(')) sections.push(...routeSections(path));
		else if (holdsPage(path)) sections.push(name);
	}
	return sections;
}

function holdsPage(dir: string): boolean {
	return readdirSync(dir).some((name) => {
		const path = join(dir, name);
		return name === '+page.svelte' || (statSync(path).isDirectory() && holdsPage(path));
	});
}

describe('where an extension may send the member', () => {
	it('names exactly the sections of the app’s pages', () => {
		expect([...APP_SECTIONS].sort()).toEqual([...new Set(routeSections())].sort());
	});

	it('is any page of the app, with its query and fragment', () => {
		for (const [path, target] of [
			['/', '/'],
			['/dashboard', '/dashboard'],
			['/proposal/42?tab=votes#top', '/proposal/42?tab=votes#top'],
			['/extensions/voting', '/extensions/voting'],
			['/extensions/voting/ballot/7', '/extensions/voting/ballot/7'],
			['/extensions/land_registry/../vault', '/extensions/vault'],
			['/settings/./profile', '/settings/profile'],
			['/messages?to=a%20b', '/messages?to=a%20b']
		]) {
			expect(appPagePath(path, ORIGIN), path).toBe(target);
		}
	});

	it('is never a file of an extension, of the realm or of the app', () => {
		for (const path of [
			'/ext/evil/1.0.0/frontend/dist/pwn.html',
			'/ext/voting/1.0.0/frontend/dist/index.html',
			'/custom/logo.png',
			'/_app/immutable/entry/start.js',
			'/version',
			'/canister_ids.js',
			'/extensions/voting/../../ext/evil/1.0.0/frontend/dist/pwn.html',
			'/dashboard/%2e%2e/ext/evil/pwn.html',
			'/dashboard/%2E%2E/custom/logo.png',
			'/dashboard/.%2e/ext/evil/pwn.html',
			'/%65xt/evil/1.0.0/frontend/dist/pwn.html',
			'/extensions/x%2F..%2F..%2Fext%2Fevil%2Fpwn.html',
			'/EXT/evil/pwn.html',
			'/unknown'
		]) {
			expect(appPagePath(path, ORIGIN), path).toBeNull();
		}
	});

	it('never leaves the realm', () => {
		for (const path of [
			'https://evil.example/',
			'//evil.example/dashboard',
			'/\\evil.example/dashboard',
			'\\\\evil.example',
			'javascript:alert(1)',
			'dashboard',
			'',
			'/%E0%A4%A'
		]) {
			expect(appPagePath(path, ORIGIN), path).toBeNull();
		}
	});
});
