// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { bootI18n } from '$lib/i18n/boot';
import type { JoinText } from '$lib/joinText';

vi.mock('$lib/canisters', () => ({}));

import JoinTerms from './JoinTerms.svelte';

const TEXT: JoinText = {
	text: '# Before you join\n…',
	blocks: [
		{ kind: 'title', text: 'Before you join' },
		{ kind: 'heading', text: 'What stays' },
		{ kind: 'text', runs: [{ text: 'Be kind.', bold: true }, { text: ' <b>Pay</b> your dues.' }] },
		{ kind: 'box', runs: [{ text: 'I accept the ' }, { text: 'Terms of Use', href: 'https://example.org/terms' }] },
		{ kind: 'button', text: 'Go on' }
	]
};

beforeEach(() => bootI18n());
afterEach(() => cleanup());

const box = () => screen.queryByRole('checkbox') as HTMLInputElement | null;

describe('what the join page asks people to accept', () => {
	it('draws the text as written, never as markup, with its links in a new tab', async () => {
		render(JoinTerms, { text: TEXT, retry: () => {} });
		expect(screen.getAllByRole('heading').map((h) => h.textContent)).toEqual(['Before you join', 'What stays']);
		const drawn = screen.getByTestId('join-text');
		expect(drawn.textContent).toContain('Be kind. <b>Pay</b> your dues.');
		expect(drawn.querySelector('b')).toBeNull();
		expect(drawn.textContent).not.toContain('Go on');
		const link = screen.getByRole('link', { name: 'Terms of Use' });
		expect([link.getAttribute('href'), link.getAttribute('target')]).toEqual(['https://example.org/terms', '_blank']);
		expect(screen.getByLabelText('I accept the Terms of Use')).toBe(box());
		await fireEvent.click(box()!);
		expect(box()?.checked).toBe(true);
	});

	it('offers nothing to accept until the text is read', async () => {
		const { rerender } = render(JoinTerms, { text: undefined, retry: () => {} });
		expect(screen.getByRole('status').textContent).toContain('Loading');
		expect(box()).toBeNull();
		await rerender({ text: TEXT });
		expect(box()).not.toBeNull();
	});

	it('says so when the text could not be read, and lets people try again', async () => {
		const retry = vi.fn();
		render(JoinTerms, { text: undefined, failed: true, retry });
		expect(screen.getByRole('alert').textContent).toContain('could not be loaded');
		expect(box()).toBeNull();
		await fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
		expect(retry).toHaveBeenCalledOnce();
	});
});
