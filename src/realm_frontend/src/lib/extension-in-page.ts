/**
 * Which extensions run inside the realm page, with the page's own rights: only those the release vouches for. The
 * build embeds its list (scripts/in-page-extensions.ts): an id, a version and a package digest for each. An installed
 * extension runs inside the page only when its row in the realm (extension_list) has an id, a version and a digest
 * the list names. The digest covers every file of the package the realm installed, its frontend included, and the
 * realm stores those same bytes under /ext/. The realm's trust pins do not count here: a vote may pin any package,
 * and how the software runs is the release's to say. Any other extension runs sandboxed, or does not open.
 *
 * Locally, and only on a page served from a local host, the list `realms local` writes into the realm's local file
 * registry (release/<version>/packages.lock.json: what the developer published there) counts too.
 */
import { must, read } from '$lib/realm';
import { getFileRegistryCanisterIds, getReleaseListText } from '$lib/file-registry-client';
import { listedExtensions, type InPageEntry } from '$lib/in-page-list';
import { isLocalHost } from '$lib/portal-origins.js';
import { bareVersion } from '$lib/setup/releaseList';

declare const __IN_PAGE_EXTENSIONS__: InPageEntry[];

/** The list this build embeds. */
export const BUILT_IN: readonly InPageEntry[] =
	typeof __IN_PAGE_EXTENSIONS__ === 'undefined' ? [] : __IN_PAGE_EXTENSIONS__;

/** `vouched`, or why an extension does not run inside the page. */
export type InPageVerdict = 'vouched' | 'not_in_release' | 'no_checksum';

/** Whether the installed extension `row` is one of `vouched`: its id, version and digest. */
export function inPageVerdict(
	row: { id: string; version?: string; digest?: unknown },
	vouched: readonly InPageEntry[]
): InPageVerdict {
	if (typeof row.digest !== 'string' || !row.digest) return 'no_checksum';
	const listed = vouched.some((e) => e.id === row.id && e.version === row.version && e.digest === row.digest);
	return listed ? 'vouched' : 'not_in_release';
}

let local: Promise<InPageEntry[]> | null = null;

/** The extensions of the list in the realm's local file registry, on a page served from a local host; else none. */
export function localRegistryList(): Promise<InPageEntry[]> {
	if (typeof window === 'undefined' || !isLocalHost(window.location.hostname)) return Promise.resolve([]);
	local ??= (async () => {
		try {
			const version = bareVersion(String((await must(read('status'))).version || ''));
			const [registry] = getFileRegistryCanisterIds();
			const text = version && registry ? await getReleaseListText(registry, version) : null;
			return text ? listedExtensions(text, version) : [];
		} catch (e) {
			console.warn('[extension-in-page] the local registry has no list this page can read:', e);
			return [];
		}
	})();
	return local;
}

/** Everything this page lets run inside itself. */
export async function vouchedExtensions(): Promise<InPageEntry[]> {
	return [...BUILT_IN, ...(await localRegistryList())];
}
