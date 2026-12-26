import { afterEach, describe, expect, it, vi } from 'vitest';
import {
	LISTING_PAGES_MAX,
	compareCodePoints,
	getFileRegistryCanisterIds,
	listAllPages
} from './file-registry-client';

// The module imports the extension loader only to build URLs; this unit does not use it.
vi.mock('$lib/extension-loader', () => ({ fileRegistryBaseUrlFor: vi.fn() }));

describe('getFileRegistryCanisterIds', () => {
	afterEach(() => {
		vi.unstubAllEnvs();
		delete (globalThis as { __CANISTER_IDS?: unknown }).__CANISTER_IDS;
	});

	it('takes the build-time id before the realm canister_ids.js', () => {
		vi.stubEnv('CANISTER_ID_FILE_REGISTRY', 'built-in-id');
		(globalThis as { __CANISTER_IDS?: unknown }).__CANISTER_IDS = { file_registry: 'runtime-id' };
		expect(getFileRegistryCanisterIds()).toEqual(['built-in-id']);
	});

	it('falls back to the file_registry of the realm canister_ids.js', () => {
		vi.stubEnv('CANISTER_ID_FILE_REGISTRY', '');
		(globalThis as { __CANISTER_IDS?: unknown }).__CANISTER_IDS = { file_registry: 'runtime-id' };
		expect(getFileRegistryCanisterIds()).toEqual(['runtime-id']);
	});

	it('is empty when neither names a registry', () => {
		vi.stubEnv('CANISTER_ID_FILE_REGISTRY', '');
		(globalThis as { __CANISTER_IDS?: unknown }).__CANISTER_IDS = {};
		expect(getFileRegistryCanisterIds()).toEqual([]);
	});
});

/** A registry's listing served a page at a time: ``pages`` maps the ``after`` asked for to the page and its header. */
function served(pages: Record<string, { items: { ext_id: string }[]; next?: string }>) {
	const asked: string[] = [];
	vi.stubGlobal(
		'fetch',
		vi.fn(async (url: string) => {
			const after = new URL(url).searchParams.get('after') ?? '';
			asked.push(after);
			const page = pages[after];
			if (!page) return new Response('no such page', { status: 404 });
			const headers: Record<string, string> = {};
			if (page.next !== undefined) headers['X-Next-After'] = encodeURIComponent(page.next);
			return new Response(JSON.stringify(page.items), { status: 200, headers });
		})
	);
	return asked;
}

const ids = (items: { ext_id: string }[]) => items.map((i) => i.ext_id);

describe('listAllPages', () => {
	afterEach(() => vi.unstubAllGlobals());

	it('reads a registry that lists in one page, as today\'s does: no X-Next-After', async () => {
		const asked = served({ '': { items: [{ ext_id: 'a' }, { ext_id: 'b' }] } });
		expect(ids(await listAllPages('https://reg', '/api/extensions'))).toEqual(['a', 'b']);
		expect(asked).toEqual(['']);
	});

	it('follows X-Next-After to the last page, an id that needs percent-encoding among them', async () => {
		const asked = served({
			'': { items: [{ ext_id: 'a' }, { ext_id: 'b c' }], next: 'b c' },
			'b c': { items: [{ ext_id: 'b/d' }], next: 'b/d' },
			'b/d': { items: [{ ext_id: 'z' }] }
		});
		expect(ids(await listAllPages('https://reg', '/api/extensions'))).toEqual(['a', 'b c', 'b/d', 'z']);
		expect(asked).toEqual(['', 'b c', 'b/d']);
	});

	it('ends with an error when the next page does not move past the one before', async () => {
		served({ '': { items: [{ ext_id: 'a' }], next: 'a' }, a: { items: [{ ext_id: 'b' }], next: 'a' } });
		await expect(listAllPages('https://reg', '/api/extensions')).rejects.toThrow(/does not move past "a"/);
	});

	it('stops at the cap and says so: a listing that never ends holds up no page', async () => {
		vi.stubGlobal(
			'fetch',
			vi.fn(async (url: string) => {
				const after = Number(new URL(url).searchParams.get('after') ?? '0');
				const next = String(after + 1).padStart(6, '0');
				return new Response(JSON.stringify([{ ext_id: next }]), { headers: { 'X-Next-After': next } });
			})
		);
		await expect(listAllPages('https://reg', '/api/extensions')).rejects.toThrow(
			new RegExp(`runs past ${LISTING_PAGES_MAX} pages`)
		);
		expect(fetch).toHaveBeenCalledTimes(LISTING_PAGES_MAX);
	});

	it('orders ids by code point, as the registry sorts them: U+FF5E before U+1F600, which UTF-16 orders the other way', async () => {
		const tilde = '\uff5e';
		const smile = '\u{1f600}';
		expect(smile < tilde).toBe(true); // UTF-16 units: the surrogate pair 0xD83D 0xDE00 comes first
		expect(compareCodePoints(tilde, smile)).toBeLessThan(0);
		expect(compareCodePoints('ab', 'a')).toBeGreaterThan(0);
		expect(compareCodePoints(smile, smile)).toBe(0);
		const pages = {
			'': { items: [{ ext_id: 'a' }], next: 'a' },
			a: { items: [{ ext_id: tilde }], next: tilde },
			[tilde]: { items: [{ ext_id: smile }] }
		};
		served(pages);
		expect(ids(await listAllPages('https://reg', '/api/extensions'))).toEqual(['a', tilde, smile]);
		const asked = served(pages);
		expect(ids(await listAllPages('https://reg', '/api/extensions', smile))).toEqual(['a', tilde, smile]);
		expect(asked).toEqual(['', 'a', tilde]); // until U+1F600 stops no earlier than its page
	});

	it('with until, reads no page past the one that passes that id', async () => {
		const asked = served({
			'': { items: [{ ext_id: 'a' }, { ext_id: 'c' }], next: 'c' },
			c: { items: [{ ext_id: 'e' }], next: 'e' },
			e: { items: [{ ext_id: 'g' }] }
		});
		expect(ids(await listAllPages('https://reg', '/api/extensions', 'd'))).toEqual(['a', 'c', 'e']);
		expect(asked).toEqual(['', 'c']);
	});
});

