import { read, must } from '$lib/realm';
import { httpsOnly } from '$lib/outside-links';
import {
	getExtensionManifest as getPublishedManifest,
	getFileRegistryCanisterIds
} from '$lib/file-registry-client';

export interface ExtensionManifestInfo {
	name: string;
	version?: string;
	description?: string;
	author?: string;
	doc_url?: string | null;
	repository?: string;
	categories?: string[];
	profiles?: string[];
	runtime?: string;
	sdk_version?: string;
	capabilities?: string[];
	entry_access?: { functions?: Record<string, string> };
	/** The realm operations the installed extension may call. */
	operations?: string[];
	/** The package digest of the install, from the realm's row (none for one installed before the realm kept it). */
	digest?: string;
	[key: string]: unknown;
}

/** An installed extension as the realm's extension_list gives it. */
type InstalledExtension = Record<string, any>;

let cache: Record<string, InstalledExtension> | null = null;
let loadPromise: Promise<Record<string, InstalledExtension>> | null = null;
const published = new Map<string, Promise<ExtensionManifestInfo>>();

export const MANIFEST_FETCH_RETRY_DELAYS_MS = [1000, 3000] as const;

const LEGACY_REALMS_EXTENSIONS_PREFIX =
	'https://github.com/smart-social-contracts/realms-gos/tree/main/extensions/';
const EXTENSIONS_REPO_PREFIX =
	'https://github.com/smart-social-contracts/realms-extensions/tree/main/extensions/';

function sleep(ms: number): Promise<void> {
	return new Promise((resolve) => setTimeout(resolve, ms));
}

export function extensionRepoUrl(extensionId: string): string {
	return `${EXTENSIONS_REPO_PREFIX}${extensionId}`;
}

/** Where the extension's code and documentation are: an https address only, whatever the manifest names. */
export function resolveExtensionRepoUrl(
	manifest: ExtensionManifestInfo | null,
	extensionId?: string,
): string | null {
	return httpsOnly(namedRepoUrl(manifest, extensionId));
}

function namedRepoUrl(
	manifest: ExtensionManifestInfo | null,
	extensionId?: string,
): string | null {
	if (!manifest) {
		return extensionId ? extensionRepoUrl(extensionId) : null;
	}

	const doc = typeof manifest.doc_url === 'string' ? manifest.doc_url.trim() : '';
	if (doc) {
		if (doc.startsWith(LEGACY_REALMS_EXTENSIONS_PREFIX)) {
			return doc.replace(LEGACY_REALMS_EXTENSIONS_PREFIX, EXTENSIONS_REPO_PREFIX);
		}
		const legacyBareMatch = doc.match(
			/^https:\/\/github\.com\/smart-social-contracts\/extensions\/([^/]+)$/,
		);
		if (legacyBareMatch) {
			return extensionRepoUrl(legacyBareMatch[1]);
		}
		return doc;
	}

	const repo = typeof manifest.repository === 'string' ? manifest.repository.trim() : '';
	if (repo) return repo;

	return extensionId ? extensionRepoUrl(extensionId) : null;
}

export function parseExtensionIdFromPath(pathname: string): string | null {
	const match = pathname.match(/\/extensions\/([^/]+)/);
	return match?.[1] ?? null;
}

async function fetchInstalledExtensionsOnce(): Promise<Record<string, InstalledExtension>> {
	const rows: InstalledExtension[] = [];
	let from: number | null = 1;
	while (from) {
		const page = await must(read('extension_list', { from, count: 100 }));
		rows.push(...page.extensions);
		from = page.next;
	}
	return Object.fromEntries(rows.map((e) => [e.id, e]));
}

/**
 * What the page takes from the realm's row only: how the extension opens, what it may ask of the page, and who may
 * call its entry points. The manifest the registry serves now can be uploaded again by its publisher; the row holds
 * the manifest the realm installed (api/extensions.py HOST).
 */
const FROM_THE_ROW = ['runtime', 'capabilities', 'entry_access'] as const;

/**
 * An installed extension: its row in the realm (version, menu settings, access, the installed manifest's ``runtime``,
 * ``capabilities`` and ``entry_access``) over the manifest.json it was published with, for what the row does not
 * return (author, repository, doc_url…). Of the published manifest, the keys FROM_THE_ROW are never taken.
 */
export function installedManifest(
	row: InstalledExtension,
	published: Record<string, unknown> | null | undefined
): ExtensionManifestInfo {
	const extras = Object.fromEntries(
		Object.entries(published ?? {}).filter(([key]) => !(FROM_THE_ROW as readonly string[]).includes(key))
	);
	return {
		name: row.id,
		...extras,
		...row.manifest,
		...row.sidebar,
		id: row.id,
		version: row.version,
		digest: row.digest,
		operations: row.operations ?? [],
		profiles: row.access?.profiles ?? []
	};
}

/**
 * The installed extension with the manifest it was published with, from this build's file registry, when it has one
 * (``installedManifest``). Only the extension asked for is fetched: the registry takes over a second for a file that
 * is not cached, and a page must not wait for the slowest of all the others.
 */
async function withPublishedManifest(e: InstalledExtension): Promise<ExtensionManifestInfo> {
	const [registry] = getFileRegistryCanisterIds();
	const manifest = registry ? await getPublishedManifest(registry, e.id, e.version) : null;
	return installedManifest(e, manifest);
}

/** Every installed extension, by id; empty when the realm cannot be read. */
export async function fetchInstalledExtensions(): Promise<Record<string, InstalledExtension>> {
	if (cache) return cache;
	if (loadPromise) return loadPromise;

	loadPromise = (async () => {
		const maxAttempts = 1 + MANIFEST_FETCH_RETRY_DELAYS_MS.length;
		let lastError: unknown;

		for (let attempt = 0; attempt < maxAttempts; attempt++) {
			try {
				const extensions = await fetchInstalledExtensionsOnce();
				cache = extensions;
				return cache;
			} catch (e) {
				lastError = e;
				console.warn(
					`[extension-manifest] failed to load manifests (attempt ${attempt + 1}/${maxAttempts}):`,
					e,
				);
				if (attempt < MANIFEST_FETCH_RETRY_DELAYS_MS.length) {
					await sleep(MANIFEST_FETCH_RETRY_DELAYS_MS[attempt]);
				}
			}
		}

		loadPromise = null;
		cache = null;
		console.warn('[extension-manifest] exhausted manifest fetch retries:', lastError);
		return {};
	})();

	return loadPromise;
}

export async function getExtensionManifest(
	extId: string,
): Promise<ExtensionManifestInfo | null> {
	const extension = (await fetchInstalledExtensions())[extId];
	if (!extension) return null;
	if (!published.has(extId)) published.set(extId, withPublishedManifest(extension));
	return published.get(extId)!;
}

export async function getExtensionManifestWithRetry(
	extId: string,
): Promise<ExtensionManifestInfo | null> {
	const attempts = 1 + MANIFEST_FETCH_RETRY_DELAYS_MS.length;

	for (let attempt = 0; attempt < attempts; attempt++) {
		if (attempt > 0) {
			clearExtensionManifestCache();
			await sleep(MANIFEST_FETCH_RETRY_DELAYS_MS[attempt - 1]);
		}

		const manifest = await getExtensionManifest(extId);
		if (manifest) return manifest;
	}

	return null;
}

/**
 * Installed version of an extension from the shared manifest cache, so a
 * navigation does not wait on its own extension_list round trip.
 * A miss (e.g. installed during this session) refetches once; `fresh`
 * bypasses the cache entirely (e.g. retrying after a stale bundle failed).
 */
export async function getInstalledExtensionVersion(
	extId: string,
	{ fresh = false }: { fresh?: boolean } = {},
): Promise<string | undefined> {
	if (fresh) clearExtensionManifestCache();
	const version = (await fetchInstalledExtensions())[extId]?.version;
	if (version || fresh) return version;
	clearExtensionManifestCache();
	return (await fetchInstalledExtensions())[extId]?.version;
}

export function clearExtensionManifestCache(): void {
	cache = null;
	loadPromise = null;
	published.clear();
}
