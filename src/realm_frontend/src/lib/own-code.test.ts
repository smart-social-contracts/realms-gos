import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const policy = readFileSync('static/.ic-assets.json5', 'utf8').match(/"Content-Security-Policy": "([^"]+)"/)![1];
const directives = new Map(
	policy
		.split(';')
		.filter(Boolean)
		.map((directive) => {
			const [name, ...sources] = directive.trim().split(/\s+/);
			return [name, sources];
		}),
);

/** A page that runs another site's code gives that site the signed-in user's account. */
describe('the website runs its own code only', () => {
	for (const name of ['default-src', 'script-src', 'script-src-elem', 'style-src', 'style-src-elem', 'font-src', 'worker-src', 'frame-src']) {
		it(`${name} names no other site`, () => {
			const sources = directives.get(name)!;
			expect(sources).toContain("'self'");
			expect(sources.filter((source) => !/^('self'|'unsafe-eval'|'unsafe-inline'|data:|blob:)$/.test(source))).toEqual([]);
		});
	}
});

describe('the website frames its own pages only', () => {
	it("frame-src is 'self': a sandboxed extension's frame cannot navigate itself to another site", () => {
		expect(directives.get('frame-src')).toEqual(["'self'"]);
	});
});
