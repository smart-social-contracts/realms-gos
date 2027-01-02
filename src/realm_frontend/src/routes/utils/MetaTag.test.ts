// @vitest-environment jsdom
import { cleanup, render } from '@testing-library/svelte';
import { afterEach, expect, it, vi } from 'vitest';
import { page } from '$app/stores';
import MetaTag from './MetaTag.svelte';

vi.mock('$lib/stores/realmInfo', async () => ({ realmName: (await import('svelte/store')).readable('Agora') }));

afterEach(cleanup);

it("a page's link preview names its own site, and no other", () => {
	page.set({ params: {}, url: new URL('https://realm.example/settings?tab=2') });
	render(MetaTag, { path: '/settings', title: 'Settings', description: 'Your language' });
	const tags = [...document.head.querySelectorAll('meta')].map((tag) => [
		tag.getAttribute('property') ?? tag.getAttribute('name'),
		tag.content
	]);
	expect(tags).toContainEqual(['og:url', 'https://realm.example/settings']);
	expect(tags).toContainEqual(['twitter:title', 'Settings']);
	expect(tags.filter(([name, value]) => name !== 'og:url' && /https?:|@/.test(value))).toEqual([]);
});
