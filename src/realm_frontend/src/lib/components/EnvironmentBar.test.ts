// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const { network, name } = vi.hoisted(() => ({ network: { set: (_: string) => {} }, name: {} }));
vi.mock('$lib/stores/realmInfo', async () => {
	const { writable } = await import('svelte/store');
	Object.assign(network, writable('demo'));
	Object.assign(name, writable('València'));
	return { realmNetwork: network, realmName: name };
});

const portal = vi.hoisted(() => ({ embedded: false }));
vi.mock('$lib/portal-bridge.ts', () => ({ isEmbeddedInPortal: () => portal.embedded }));

import { bootI18n } from '$lib/i18n/boot';
import EnvironmentBar from './EnvironmentBar.svelte';

beforeEach(() => {
	bootI18n();
	localStorage.clear();
	sessionStorage.clear();
	network.set('demo');
	portal.embedded = false;
});
afterEach(() => {
	cleanup();
	delete (globalThis as { __CANISTER_IDS?: unknown }).__CANISTER_IDS;
});

const bar = () => screen.queryByTestId('environment-bar');
const banner = () => (bar()?.dataset.bar === 'demo' ? bar() : null);
const staging = () => (bar()?.dataset.bar === 'staging' ? bar() : null);

describe('the bar at the top of a realm', () => {
	it('says the data is simulated, names the realm and links privacy, terms and reporting', () => {
		render(EnvironmentBar);
		const text = banner()?.textContent ?? '';
		expect(text).toMatch(/Demo\s+·\s+CAUTION:\s+Simulated data, play money\./);
		expect(text).toContain('València here is not a service of any real city or public body.');
		expect(text).toContain("Please don't enter real personal data.");
		const href = (name: string) => screen.getByRole('link', { name }).getAttribute('href');
		expect(href('Privacy')).toBe('https://demo.gos.earth/privacy');
		expect(href('Terms')).toBe('https://demo.gos.earth/terms');
		expect(href('Report content')).toBe('mailto:contact@realmsgos.org');
	});

	it('is not shown on a realm that is not on the demo', () => {
		for (const other of ['ic', 'production', 'local', 'test', '']) {
			network.set(other);
			render(EnvironmentBar);
			expect(bar(), other).toBeNull();
			cleanup();
		}
	});

	it("gives way on staging to staging's own one-line bar, which hides the same way", async () => {
		// A staging realm records its network as `ic`: only the marker of its sheet tells it from production.
		(globalThis as { __CANISTER_IDS?: unknown }).__CANISTER_IDS = { gos_environment: 'staging' };
		network.set('ic');
		render(EnvironmentBar);
		expect(banner()).toBeNull();
		expect(staging()?.textContent).toMatch(/Staging\s+·\s+CAUTION:\s+Test environment/);
		await fireEvent.click(screen.getByRole('button', { name: 'Hide', exact: true }));
		expect(staging()).toBeNull();
	});

	it('leaves the notice to the portal when the realm is embedded in it', () => {
		portal.embedded = true;
		render(EnvironmentBar);
		expect(banner()).toBeNull();
	});

	it('has one button, Hide, and nothing folds it to a line any more', () => {
		render(EnvironmentBar);
		const buttons = screen.getAllByRole('button');
		expect(buttons).toHaveLength(1);
		expect(screen.getByRole('button', { name: 'Hide', exact: true }).getAttribute('title')).toBe(
			'Hide this notice until you close the tab'
		);
		expect(banner()?.textContent).toContain('play money');
	});

	it('is in Spanish for a Spanish visitor, its button too', async () => {
		const { addMessages, locale } = await import('svelte-i18n');
		const es = await import('$lib/i18n/locales/es.json');
		addMessages('es', es.default);
		locale.set('es');
		try {
			render(EnvironmentBar);
			expect(screen.getByRole('button', { name: 'Ocultar', exact: true })).toBeTruthy();
		} finally {
			locale.set('en');
		}
	});

	it('Hide removes all of it, and it stays hidden on the next page of the same visit', async () => {
		render(EnvironmentBar);
		await fireEvent.click(screen.getByRole('button', { name: 'Hide', exact: true }));
		expect(banner()).toBeNull();
		expect(sessionStorage.getItem('environment_bar_hidden')).toBe('1');
		cleanup();
		render(EnvironmentBar);
		expect(banner()).toBeNull();
	});

	it('is back on the next visit: hiding is never kept for good', async () => {
		render(EnvironmentBar);
		await fireEvent.click(screen.getByRole('button', { name: 'Hide', exact: true }));
		expect(localStorage.getItem('environment_bar_hidden')).toBeNull();
		cleanup();
		sessionStorage.clear(); // a new tab or a new visit
		render(EnvironmentBar);
		expect(banner()?.textContent).toContain('Simulated data, play money.');
	});
});
