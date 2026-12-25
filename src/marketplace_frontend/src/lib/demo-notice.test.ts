import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { describe, it } from 'node:test';
import {
	PRIVACY_URL,
	REPORT_URL,
	TERMS_URL,
	environmentNotice,
	hideForSession,
	legalLinks,
	marketplaceEnvironment,
	readHiddenForSession,
} from './demo-notice.ts';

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

describe('the notice of an environment', () => {
	const shown = (host: string, ids?: unknown) => environmentNotice(marketplaceEnvironment(host, ids));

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
				assert.equal(environmentNotice(values.gos_environment), expected[env], `${file} ${env}`);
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

	it('is kept in sessionStorage only, never in localStorage', () => {
		const component = readFileSync(new URL('./components/DemoNotice.svelte', import.meta.url), 'utf8');
		assert.match(component, /readHiddenForSession\(\(\) => sessionStorage\)/);
		assert.match(component, /hideForSession\(\(\) => sessionStorage\)/);
		assert.doesNotMatch(component, /HiddenForSession\(\(\) => localStorage\)|hideForSession\(\(\) => localStorage\)/);
	});

	it('has one button, and it hides the whole notice: nothing folds it to a line any more', () => {
		const component = readFileSync(new URL('./components/DemoNotice.svelte', import.meta.url), 'utf8');
		assert.equal(component.match(/<button\b/g)?.length, 1);
		assert.match(component, /<button[^>]*on:click=\{hide\}/);
		assert.doesNotMatch(component, /collapse|localStorage/);
	});
});

describe('demo notice copy', () => {
	const locale = (name: string) =>
		JSON.parse(readFileSync(new URL(`./i18n/locales/${name}.json`, import.meta.url), 'utf8')).demo_notice;

	// The marketplace belongs to no city, so its notice names none (user, 19 Dec 2026), and it quotes no currency.
	it('is in English, naming no city and no currency', () => {
		const en = locale('en');
		assert.equal(en.title, 'Demo with simulated data.');
		assert.equal(
			en.body,
			'Nothing here is a real public service, and all prices and tokens are play money with no value. Anything ' +
				"you enter is public and is deleted at the next reset. Please don't enter real personal data."
		);
		assert.deepEqual([en.privacy, en.terms, en.report], ['Privacy', 'Terms', 'Report content']);
		assert.deepEqual([en.hide, en.hide_hint], ['Hide', 'Hide this notice until you close the tab']);
	});

	it('is in Spanish, naming no city and no currency', () => {
		const es = locale('es');
		assert.equal(es.title, 'Demo con datos simulados.');
		assert.equal(
			es.body,
			'Nada de lo que hay aquí es un servicio público real, y todos los precios y tokens son dinero de juego sin ' +
				'valor. Todo lo que introduzcas es público y se borra en el próximo reinicio. Por favor, no introduzcas ' +
				'datos personales reales.'
		);
		assert.deepEqual([es.privacy, es.terms, es.report], ['Privacidad', 'Condiciones', 'Denunciar contenido']);
		assert.deepEqual([es.hide, es.hide_hint], ['Ocultar', 'Ocultar este aviso hasta cerrar la pestaña']);
	});

	it('never says València, city, ciudad, Ayuntamiento, EUR or € in any locale', () => {
		for (const name of ['en', 'es', 'de', 'fr', 'it', 'zh-CN']) {
			const notice = JSON.stringify(locale(name) ?? {});
			assert.doesNotMatch(notice, /Val[eè]ncia|\bcity\b|ciudad|Ayuntamiento|\bEUR\b|€/i, name);
		}
	});
});
