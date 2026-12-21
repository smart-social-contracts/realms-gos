import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { describe, it } from 'node:test';
import {
	PRIVACY_URL,
	REPORT_URL,
	TERMS_URL,
	hideForSession,
	legalLinks,
	readHiddenForSession,
	showsDemoNotice,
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

describe('showsDemoNotice', () => {
	it('is on for staging, its demo alias, test and local', () => {
		for (const host of ['staging.realmsgos.org', 'demo.realmsgos.org', 'test.realmsgos.org', 'localhost']) {
			assert.equal(showsDemoNotice(host), true, host);
		}
	});

	it('is on for a host nobody listed', () => {
		assert.equal(showsDemoNotice('new-env.realmsgos.org'), true);
	});

	it('is off on production only', () => {
		assert.equal(showsDemoNotice('realmsgos.org'), false);
		assert.equal(showsDemoNotice('www.realmsgos.org'), false);
		assert.equal(showsDemoNotice('REALMSGOS.ORG'), false);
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
		for (const host of ['realmsgos.org', 'www.realmsgos.org']) {
			assert.deepEqual(legalLinks(host), { privacy: 'https://gos.earth/privacy', terms: 'https://gos.earth/terms' }, host);
		}
	});

	it("point at the demo's portal everywhere else", () => {
		for (const host of ['staging.realmsgos.org', 'demo.realmsgos.org', 'localhost']) {
			assert.deepEqual(legalLinks(host), { privacy: PRIVACY_URL, terms: TERMS_URL }, host);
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
