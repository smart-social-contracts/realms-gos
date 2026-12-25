import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { describe, it } from 'node:test';
import {
	PRIVACY_URL,
	REPORT_URL,
	TERMS_URL,
	environmentBar,
	hideForSession,
	legalLinks,
	marketplaceEnvironment,
	readHiddenForSession,
} from './environment-bar.ts';

function memoryStorage(): Storage {
	const items = new Map<string, string>();
	return {
		get length() {
			return items.size;
		},
		clear: () => items.clear(),
		getItem: (key) => items.get(key) ?? null,
		key: (i) => [...items.keys()][i] ?? null,
		removeItem: (key) => void items.delete(key),
		setItem: (key, value) => void items.set(key, String(value)),
	};
}

describe('the bar of an environment', () => {
	const shown = (host: string, ids?: unknown) => environmentBar(marketplaceEnvironment(host, ids));

	it('is its own and no other, by the marker the sheet writes', () => {
		for (const [env, notice] of [['production', null], ['staging', 'staging'], ['demo', 'demo'], ['test', null], ['local', null]]) {
			// Also at the canister's own address, which names no environment.
			assert.equal(shown('drws5.icp0.io', { gos_environment: env }), notice, String(env));
		}
	});

	it('goes by the address where the marker is missing or was never filled in', () => {
		for (const ids of [undefined, {}, { gos_environment: '' }, { gos_environment: '$env.gos_environment' }]) {
			assert.equal(shown('realmsgos.org', ids), null);
			assert.equal(shown('WWW.REALMSGOS.ORG', ids), null);
			assert.equal(shown('staging.realmsgos.org', ids), 'staging');
			assert.equal(shown('demo.realmsgos.org', ids), 'demo');
			assert.equal(shown('localhost', ids), null);
		}
	});

	it('says so when nothing tells the environment, never passing for production', () => {
		assert.equal(shown('new-env.realmsgos.org'), 'unknown');
		assert.equal(shown('drws5.icp0.io'), 'unknown');
		assert.equal(shown('staging.realmsgos.org', { gos_environment: 'stagging' }), 'unknown');
	});

	it('is right in every sheet', () => {
		const root = new URL('../../../../', import.meta.url);
		const expected: Record<string, string | null> = { production: null, staging: 'staging', demo: 'demo', test: null, local: null };
		const seen = new Set<string>();
		for (const file of readdirSync(root).filter((name) => /^casals.*\.json$/.test(name))) {
			const sheet = JSON.parse(readFileSync(new URL(file, root), 'utf8'));
			const text = JSON.stringify(sheet);
			assert.match(text, /marketplace_backend[^}]*gos_environment[^}]*\$env\.gos_environment/, `${file}: the marketplace's /canister_ids.js`);
			for (const [env, values] of Object.entries<Record<string, string>>(sheet.environments)) {
				assert.equal(environmentBar(values.gos_environment), expected[env], `${file} ${env}`);
				if (values.marketplace_host) {
					assert.equal(marketplaceEnvironment(values.marketplace_host, {}), values.gos_environment, `${file}: address and marker agree`);
				}
				seen.add(env);
			}
		}
		assert.deepEqual([...seen].sort(), Object.keys(expected).sort());
	});
});

describe('demo notice links', () => {
	it('point at the demo portal and the public contact', () => {
		assert.equal(PRIVACY_URL, 'https://demo.gos.earth/privacy');
		assert.equal(TERMS_URL, 'https://demo.gos.earth/terms');
		assert.equal(REPORT_URL, 'mailto:contact@realmsgos.org');
	});
});

describe('footer legal links', () => {
	it("point at production's portal on production", () => {
		assert.deepEqual(legalLinks('production'), { privacy: 'https://gos.earth/privacy', terms: 'https://gos.earth/terms' });
	});

	it("point at the demo's portal everywhere else", () => {
		for (const environment of ['staging', 'demo', 'local', '']) {
			assert.deepEqual(legalLinks(environment), { privacy: PRIVACY_URL, terms: TERMS_URL }, environment);
		}
	});
});

describe('demo notice hidden for the visit', () => {
	it('shows until hidden, stays hidden in that session, and is back in a new one', () => {
		const session = memoryStorage();
		assert.equal(readHiddenForSession(() => session), false);
		hideForSession(() => session);
		assert.equal(readHiddenForSession(() => session), true);
		assert.equal(readHiddenForSession(() => memoryStorage()), false, 'a new tab or visit shows it again');
	});

	it('stays shown when storage is blocked', () => {
		const blocked = () => {
			throw new Error('SecurityError');
		};
		assert.equal(readHiddenForSession(blocked), false);
		assert.doesNotThrow(() => hideForSession(blocked));
	});

	it('is kept in sessionStorage only, and one button hides the whole bar', () => {
		const component = readFileSync(new URL('./components/EnvironmentBar.svelte', import.meta.url), 'utf8');
		assert.match(component, /readHiddenForSession\(\(\) => sessionStorage\)/);
		assert.match(component, /hideForSession\(\(\) => sessionStorage\)/);
		assert.doesNotMatch(component, /localStorage/);
		assert.equal(component.match(/<button\b/g)?.length, 1);
	});
});

describe('the texts of the bar', () => {
	const bar = (name: string) =>
		JSON.parse(readFileSync(new URL(`./i18n/locales/${name}.json`, import.meta.url), 'utf8')).environment_bar;

	it('are a word and a message for each bar', () => {
		const en = bar('en');
		assert.deepEqual(en.staging, { label: 'Staging', message: 'Test environment' });
		assert.equal(en.demo.label, 'Demo');
		assert.match(en.demo.message, /^Simulated data, play money\..*Please don't enter real personal data\.$/);
		assert.match(bar('es').demo.message, /^Datos simulados, dinero de juego\..*no introduzcas datos personales reales\.$/);
		assert.deepEqual([en.privacy, en.terms, en.report, en.hide], ['Privacy', 'Terms', 'Report content', 'Hide']);
	});

	// The marketplace belongs to no city, so its bar names none (user, 19 Dec 2026), and it quotes no currency.
	it('never say València, city, ciudad, Ayuntamiento, EUR or € in any locale', () => {
		for (const name of ['en', 'es', 'de', 'fr', 'it', 'zh-CN']) {
			assert.doesNotMatch(JSON.stringify(bar(name)), /Val[eè]ncia|\bcity\b|ciudad|Ayuntamiento|\bEUR\b|€/i, name);
		}
	});
});
