/**
 * Lightweight HTTP client for talking to a `file_registry` canister from
 * the realm_frontend.
 *
 * Why HTTP and not candid? The file_registry canister exposes both:
 *   - candid query methods: list_extensions / list_codices / latest_version /
 *     get_extension_manifest (see src/file_registry/main.py)
 *   - HTTP routes: GET /api/extensions, GET /api/codices, GET /{namespace}/{path}
 *     (handled by `_handle_http` in the same file)
 *
 * The HTTP route is preferred here because:
 *   1. It works for any registry the realm is linked to without the
 *      realm_frontend having to bake every registry's candid actor into
 *      its bundle (the realm_frontend only ships the realm_backend actor).
 *   2. It re-uses the same URL scheme as `extension-loader.ts` —
 *      one helper (`fileRegistryBaseUrlFor`) covers both runtime bundle
 *      loading and registry browsing.
 *   3. The registry already adds permissive CORS headers in
 *      `_http_response`, so the browser can read the response directly.
 */
import { fileRegistryBaseUrlFor } from '$lib/extension-loader';

export interface RegistryExtension {
  ext_id: string;
  versions: string[];
  latest: string;
  manifest: Record<string, unknown> | null;
}

export interface RegistryCodex {
  codex_id: string;
  versions: string[];
  latest: string;
}

async function fetchJson<T>(url: string): Promise<T> {
  const resp = await fetch(url, { headers: { Accept: 'application/json' } });
  if (!resp.ok) {
    throw new Error(`HTTP ${resp.status} from ${url}: ${await resp.text().catch(() => '')}`);
  }
  return (await resp.json()) as T;
}

/** At most this many pages of one listing: a registry whose listing never ends cannot hold up the page that reads it. */
export const LISTING_PAGES_MAX = 200;

/**
 * ``a`` against ``b`` by code point, negative, 0 or positive, as the registry (Python) sorts its ids. JavaScript's own
 * ``<`` compares UTF-16 units, and orders a character past U+FFFF (a surrogate pair) before one from U+E000 to U+FFFF.
 */
export function compareCodePoints(a: string, b: string): number {
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    const x = a.codePointAt(i)!;
    const y = b.codePointAt(j)!;
    if (x !== y) return x - y;
    i += x > 0xffff ? 2 : 1;
    j += y > 0xffff ? 2 : 1;
  }
  return (i < a.length ? 1 : 0) - (j < b.length ? 1 : 0); // the one with code points left sorts after
}

/**
 * Every entry of the file registry's listing ``route`` (``/api/extensions`` or ``/api/codices``), sorted by ``key``. The
 * registry answers a page at a time: a page that is not the last carries ``X-Next-After``, the percent-encoded id the
 * next page starts after (``?after=``); the last carries none, nor does a registry that lists in one page. Reading
 * only the first page would let the packages that sort first hide the others. With ``until``, it stops once the pages
 * have passed that id: every entry up to it is read. An ``after`` that does not move past the one before, or more than
 * LISTING_PAGES_MAX pages, ends it with an error that says so.
 */
export async function listAllPages<T>(base: string, route: string, until?: string): Promise<T[]> {
  const items: T[] = [];
  let after = '';
  for (let pages = 0; pages < LISTING_PAGES_MAX; pages++) {
    const url = after ? `${base}${route}?after=${encodeURIComponent(after)}` : `${base}${route}`;
    const resp = await fetch(url, { headers: { Accept: 'application/json' } });
    if (!resp.ok) {
      throw new Error(`HTTP ${resp.status} from ${url}: ${await resp.text().catch(() => '')}`);
    }
    const page = await resp.json();
    if (!Array.isArray(page)) throw new Error(`${route}: the file registry's page is not a list`);
    items.push(...(page as T[]));
    const header = resp.headers.get('X-Next-After');
    if (header === null) return items;
    let next: string;
    try {
      next = decodeURIComponent(header);
    } catch {
      throw new Error(`${route}: the file registry's next page is named ${JSON.stringify(header)}, no percent-encoded id`);
    }
    if (compareCodePoints(next, after) <= 0) {
      throw new Error(
        `${route}: the file registry's next page starts after ${JSON.stringify(next)}, which does not move past ` +
          `${JSON.stringify(after)}: its listing goes round, and reading stops`,
      );
    }
    if (until !== undefined && compareCodePoints(next, until) >= 0) return items;
    after = next;
  }
  throw new Error(
    `${route}: the file registry's listing runs past ${LISTING_PAGES_MAX} pages, so reading stops: what it lists after ` +
      `${JSON.stringify(after)} is not shown`,
  );
}

/**
 * List every extension published in the given file_registry canister, every page of it, or with ``until`` those up to
 * that id. Returns the same shape as the candid `list_extensions` query.
 */
export async function listRegistryExtensions(
  registryCanisterId: string,
  until?: string,
): Promise<RegistryExtension[]> {
  return listAllPages<RegistryExtension>(fileRegistryBaseUrlFor(registryCanisterId), '/api/extensions', until);
}

/**
 * List every codex package published in the given file_registry canister, every page of it, or with ``until`` those up
 * to that id.
 */
export async function listRegistryCodices(
  registryCanisterId: string,
  until?: string,
): Promise<RegistryCodex[]> {
  return listAllPages<RegistryCodex>(fileRegistryBaseUrlFor(registryCanisterId), '/api/codices', until);
}

/**
 * The latest published version of each of ``ids``, extensions or codices, by id: the pages up to the last of them, which
 * sort by id, and no further. An id the registry does not hold is left out.
 */
export async function latestVersions(
  registryCanisterId: string,
  category: 'ext' | 'codex',
  ids: Iterable<string>,
): Promise<Map<string, string>> {
  const wanted = new Set(ids);
  const latest = new Map<string, string>();
  if (wanted.size === 0) return latest;
  const last = [...wanted].sort(compareCodePoints).at(-1);
  const listed =
    category === 'ext'
      ? (await listRegistryExtensions(registryCanisterId, last)).map((e) => [e.ext_id, e.latest] as const)
      : (await listRegistryCodices(registryCanisterId, last)).map((c) => [c.codex_id, c.latest] as const);
  for (const [id, version] of listed) if (wanted.has(id) && version) latest.set(id, version);
  return latest;
}

/**
 * Compare two semver-ish version strings ("1.2.3", "0.1.0", "1.2.3-rc1").
 * Returns a negative number if a < b, positive if a > b, 0 if equal.
 *
 * This is a deliberately simple comparator (matching `_parse_semver` on the
 * registry side); pre-release tags compare lexically, which is enough for
 * the package-manager UI's "is the installed version older than the
 * registry's latest?" check.
 */
export function compareVersions(a: string, b: string): number {
  const pa = a.split('-', 1)[0].split('.').map((n) => parseInt(n, 10) || 0);
  const pb = b.split('-', 1)[0].split('.').map((n) => parseInt(n, 10) || 0);
  const len = Math.max(pa.length, pb.length);
  for (let i = 0; i < len; i++) {
    const x = pa[i] ?? 0;
    const y = pb[i] ?? 0;
    if (x !== y) return x - y;
  }
  // Same numeric prefix → fall back to lexical comparison of full string
  // so "1.0.0-rc1" < "1.0.0".
  if (a === b) return 0;
  return a < b ? -1 : 1;
}

/**
 * Fetch a specific version's manifest from the file_registry over HTTP.
 *
 * Returns null if the manifest is missing (404), unparseable, or the
 * fetch itself fails. Callers should treat null as "no manifest
 * available", not as an error to surface to the user.
 *
 * The URL convention matches `extension-loader.ts`:
 *   {base}/ext/{extId}/{version}/manifest.json
 *
 * Useful for the package_manager UI when it wants to show richer
 * metadata (description, icon, categories, sidebar_label) for a
 * version that the listing endpoint summarises but does not include
 * a manifest for.
 */
export async function getExtensionManifest(
  registryCanisterId: string,
  extId: string,
  version: string,
): Promise<Record<string, unknown> | null> {
  const base = fileRegistryBaseUrlFor(registryCanisterId);
  const url = `${base}/ext/${extId}/${version}/manifest.json`;
  try {
    const resp = await fetch(url, { headers: { Accept: 'application/json' } });
    if (!resp.ok) return null;
    return (await resp.json()) as Record<string, unknown>;
  } catch {
    return null;
  }
}

/**
 * Look up the latest published version of a single extension or codex
 * in the given file_registry canister.
 *
 * `category` must be either `'ext'` (extension) or `'codex'`.
 *
 * Implementation note: this reads the same HTTP listing endpoints
 * (`/api/extensions`, `/api/codices`), up to the page that holds `itemId`
 * (``latestVersions``), rather than constructing a separate `@dfinity/agent`
 * Actor for the registry canister's candid `latest_version` query: the HTTP
 * reply carries `latest`, and the realm_frontend bundles no second IDL.
 *
 * Returns undefined if the item is not present in the registry.
 */
export async function latestVersion(
  registryCanisterId: string,
  category: 'ext' | 'codex',
  itemId: string,
): Promise<string | undefined> {
  return (await latestVersions(registryCanisterId, category, [itemId])).get(itemId);
}

/**
 * Return the list of file_registry canister IDs this frontend can browse.
 *
 * The build-time `CANISTER_ID_FILE_REGISTRY` env var (injected by
 * vite-plugin-environment) comes first, then the `file_registry` the realm's
 * `canister_ids.js` names at runtime, which a build without the env var relies on.  In the future
 * the realm backend could expose file_registry IDs alongside the existing
 * realm_registry IDs in the status response, at which point this function
 * should merge both sources.
 *
 * NOTE: `$realmInfo.registries` contains *realm_registry_backend* canister
 * IDs (the realm directory), NOT file_registry IDs.  The two canisters serve
 * completely different purposes — see Issue #168.
 */
export function getFileRegistryCanisterIds(): string[] {
  const id: string | undefined =
    process.env.CANISTER_ID_FILE_REGISTRY ||
    (import.meta as any).env?.VITE_FILE_REGISTRY_CANISTER_ID ||
    (globalThis as any).__CANISTER_IDS?.file_registry;
  return id ? [id] : [];
}

export const _internal = { fetchJson };

/**
 * The text of the list of the packages of release ``version`` (written without a leading "v") that the registry
 * holds at release/<version>/packages.lock.json, or null when it holds none (HTTP 404).
 */
export async function getReleaseListText(
  registryCanisterId: string,
  version: string,
): Promise<string | null> {
  const base = fileRegistryBaseUrlFor(registryCanisterId);
  const url = `${base}/release/${encodeURIComponent(version)}/packages.lock.json`;
  const resp = await fetch(url, { headers: { Accept: 'application/json' } });
  if (resp.status === 404) return null;
  if (!resp.ok) throw new Error(`HTTP ${resp.status} from ${url}`);
  return resp.text();
}
