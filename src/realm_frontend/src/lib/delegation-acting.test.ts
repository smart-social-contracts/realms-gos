import { readdirSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import en from './i18n/locales/en.json';

const srcDir = join(dirname(fileURLToPath(import.meta.url)), '..');

function sources(dir: string): string[] {
	return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
		const path = join(dir, entry.name);
		if (entry.isDirectory()) return sources(path);
		return /\.(svelte|ts|js)$/.test(entry.name) && !/\.test\.[tj]s$/.test(entry.name) ? [path] : [];
	});
}

/**
 * A call made under power of attorney names the grantor (on_behalf_of). Until the page's calls do, no page offers to
 * act for a grantor or says it does: what the delegate did there would be their own act, not the grantor's.
 */
describe('acting for a grantor', () => {
	it('no page offers to switch to a grantor, or shows a banner that it acts for one', () => {
		const offering = sources(srcDir).filter((path) =>
			/actingOnBehalfOf|setActingOnBehalfOf|withDelegationArgs|DelegationSwitcher|DelegationBanner/.test(
				readFileSync(path, 'utf8')
			)
		);
		expect(offering).toEqual([]);
	});

	it('the realm says nowhere that the member acts on behalf of someone', () => {
		const delegation = en.delegation as Record<string, any>;
		expect(delegation.acting_on_behalf).toBeUndefined();
		expect(delegation.page.act_as).toBeUndefined();
	});
});
