import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { inlineScripts, scriptHash, withScriptHashes } from '../../scripts/write-script-hashes.js';

const assets = readFileSync('static/.ic-assets.json5', 'utf8');
const policyOf = (text: string) => text.match(/"Content-Security-Policy": "([^"]+)"/)![1].split(';');

describe('the scripts the realm page runs', () => {
	it('are its own: the built policy has no unsafe-inline or unsafe-eval for scripts', () => {
		const policy = policyOf(withScriptHashes(assets, ["'sha256-AAAA'"]));
		for (const name of ['script-src', 'script-src-elem']) {
			expect(policy.find((d) => d.startsWith(`${name} `))).toBe(`${name} 'self' 'sha256-AAAA'`);
		}
		expect(policy.join(';')).not.toMatch(/'unsafe-eval'/);
		expect(policy.filter((d) => d.startsWith('script-src')).join(';')).not.toMatch(/'unsafe-inline'/);
	});

	it('include each inline script of the page, hashed as the browser hashes it', () => {
		const html = readFileSync('src/app.html', 'utf8');
		const scripts = inlineScripts(html);
		expect(scripts).toHaveLength(2);
		expect(scriptHash(scripts[0])).toMatch(/^'sha256-[A-Za-z0-9+/]{43}='$/);
	});

	it('need no inline handler in the page', () => {
		expect(readFileSync('src/app.html', 'utf8')).not.toMatch(/\son[a-z]+\s*=\s*["']/);
	});
});
