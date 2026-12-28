// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { bootI18n } from '$lib/i18n/boot';
import JoinTerms from './JoinTerms.svelte';

const globals = globalThis as { __CANISTER_IDS?: { portal_url?: string } };

beforeEach(() => bootI18n());
afterEach(() => {
	cleanup();
	delete globals.__CANISTER_IDS;
});

const box = () => screen.queryByRole('checkbox') as HTMLInputElement | null;

describe('the terms step of the join page', () => {
	it("shows the realm's own terms as written, never as markup, and asks to accept them", async () => {
		render(JoinTerms, { name: 'Agora', terms: 'Be kind.\n\n<b>Pay</b> your dues.' });
		expect(screen.getByRole('heading').textContent).toBe('Terms of Agora');
		const text = screen.getByTestId('join-realm-terms');
		expect(text.textContent).toBe('Be kind.\n\n<b>Pay</b> your dues.');
		expect(text.querySelector('b')).toBeNull();
		expect(document.body.textContent).toContain('it can be impossible to delete');
		expect(screen.getByLabelText('I accept the terms of Agora')).toBe(box());
		expect(box()?.id).toBe('join-terms-agree');
		await fireEvent.click(box()!);
		expect(box()?.checked).toBe(true);
	});

	it('says so when the realm has written none, and asks nobody to accept any', () => {
		render(JoinTerms, { name: 'Agora', terms: '' });
		expect(screen.queryByTestId('join-realm-terms')).toBeNull();
		expect(document.body.textContent).toContain('Agora has not published terms of its own.');
		expect(screen.getByLabelText('I have read this')).toBe(box());
	});

	it('offers nothing to accept until the terms are read', async () => {
		const { rerender } = render(JoinTerms, { name: 'Agora', terms: null });
		expect(screen.getByRole('status').textContent).toContain('Loading the terms');
		expect(box()).toBeNull();
		await rerender({ terms: 'Be kind.' });
		expect(box()).not.toBeNull();
	});

	it("links the platform's own terms and privacy policy when the realm was deployed by a portal", () => {
		render(JoinTerms, { name: 'Agora', terms: '' });
		expect(screen.queryAllByRole('link')).toEqual([]);
		cleanup();
		globals.__CANISTER_IDS = { portal_url: 'https://portal.example.org/r/agora' };
		render(JoinTerms, { name: 'Agora', terms: '' });
		expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([
			'https://portal.example.org/terms',
			'https://portal.example.org/privacy'
		]);
		expect(document.body.textContent).toContain('The platform Agora runs on has its own:');
		for (const portal_url of [`${window.location.origin}/`, 'javascript:alert(1)']) {
			cleanup();
			globals.__CANISTER_IDS = { portal_url };
			render(JoinTerms, { name: 'Agora', terms: '' });
			expect(screen.queryAllByRole('link'), portal_url).toEqual([]);
		}
	});
});
