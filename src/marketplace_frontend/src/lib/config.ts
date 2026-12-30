import { isAlphaRelease } from './alphaRelease.ts';

// Build-time + runtime configuration for the marketplace frontend.
//
// Values are injected by Vite at build time from the build's environment
// (see vite.config.js: the ``CANISTER_*`` and ``DFX_*`` env vars are
// exposed via vite-plugin-environment).

const env = (typeof process !== 'undefined' && (process as any).env) || ({} as Record<string, string | undefined>);

// NOTE: in the browser bundle `process` is undefined, so `pick()` below only
// works in SSR/build contexts. Vite replaces `import.meta.env` with a real
// object literal containing all VITE_* vars from the build environment, so
// browser-visible config must read from `_viteEnv` (direct property access
// also works, but the object form keeps dynamic key helpers possible).
const _viteEnv: Record<string, string | undefined> =
  typeof import.meta !== 'undefined' && (import.meta as any).env ? (import.meta as any).env : {};

function pick(...keys: string[]): string {
  for (const k of keys) {
    const v = _viteEnv[k] ?? env[k];
    if (v && String(v).trim() !== '') return String(v);
  }
  return '';
}

/**
 * A setting written at deploy time into ``/canister_ids.js``
 * (``globalThis.__CANISTER_IDS``, loaded synchronously by app.html before the
 * bundle): a canister id, or the forum's URL. One dist serves every
 * environment, so this wins over whatever the build had in its env — which,
 * under Casals, is nothing.
 */
export function runtimeSetting(key: string, ids: unknown = (globalThis as any).__CANISTER_IDS): string {
  const v = ids && typeof ids === 'object' ? (ids as Record<string, unknown>)[key] : undefined;
  return typeof v === 'string' && v.trim() !== '' ? v.trim() : '';
}

export function webAddress(v: string): string {
  return /^https?:\/\/[^$\s]+$/.test(v) ? v : '';
}

function canisterId(runtimeKey: string, ...envKeys: string[]): string {
  return runtimeSetting(runtimeKey) || pick(...envKeys);
}

/**
 * Query the marketplace backend for the Realms GOS Casals frontend principal.
 * Set by the sheet's ``set_casals_frontend_canister_id`` config row — not baked into this SPA.
 * Empty string if unset or fetch fails.
 */
export async function resolveCasalsUrlLive(): Promise<string> {
  const marketplace = canisterId(
    'marketplace_backend',
    'VITE_CANISTER_ID_MARKETPLACE_BACKEND',
    'CANISTER_ID_MARKETPLACE_BACKEND'
  );
  if (!marketplace || typeof window === 'undefined') return '';
  try {
    const { Actor, HttpAgent } = await import('@icp-sdk/core/agent');
    const agent = new HttpAgent({ host: 'https://icp-api.io' });
    const actor = Actor.createActor(
      ({ IDL }) =>
        IDL.Service({
          get_casals_frontend_canister_id_q: IDL.Func([], [IDL.Text], ['query']),
        }),
      { agent, canisterId: marketplace }
    ) as { get_casals_frontend_canister_id_q: () => Promise<string> };
    const id = String(await actor.get_casals_frontend_canister_id_q() || '').trim();
    return id ? `https://${id}.icp0.io` : '';
  } catch (err) {
    console.warn('live Casals URL fetch failed:', err);
    return '';
  }
}

export const CONFIG = {
  // Internet Identity URL used by @dfinity/auth-client.
  // Defaults to mainnet II; local dev points the env var at the local II canister.
  internet_identity_url:
    pick('VITE_INTERNET_IDENTITY_URL') ||
    (pick('CANISTER_ID_INTERNET_IDENTITY')
      ? `http://${pick('CANISTER_ID_INTERNET_IDENTITY')}.localhost:4943`
      : 'https://identity.ic0.app'),

  // Marketplace + file_registry canister ids — primarily resolved via the
  // generated declarations module (declarations/marketplace_backend), but
  // exposed here for convenience (e.g. constructing file URLs).
  marketplace_canister_id: canisterId('marketplace_backend', 'VITE_CANISTER_ID_MARKETPLACE_BACKEND', 'CANISTER_ID_MARKETPLACE_BACKEND'),
  file_registry_canister_id: canisterId('file_registry', 'VITE_CANISTER_ID_FILE_REGISTRY', 'CANISTER_ID_FILE_REGISTRY'),
  internet_identity_canister_id: pick('VITE_CANISTER_ID_INTERNET_IDENTITY', 'CANISTER_ID_INTERNET_IDENTITY'),

  // Off-chain billing service that handles credit-card → Stripe → license payment.
  // Plan §4.3.1 names this BILLING_SERVICE_URL; we also accept the
  // VITE_-prefixed form so it can be set per Vite's standard env-loader
  // convention without needing the CANISTER_ prefix. No default: a build
  // that names none has no card payment, rather than one sent to an address
  // nobody vouched for.
  billing_service_url: pick('BILLING_SERVICE_URL', 'VITE_BILLING_SERVICE_URL'),

  // Per-environment landing page metadata (set at build time for demo/staging/test).
  env_name: pick('VITE_ENV_NAME'),
  portal_url: pick('VITE_PORTAL_URL'),
  realms_version: pick('VITE_REALMS_VERSION'),

  forum_url: webAddress(runtimeSetting('forum_url')),
};

/** My Purchases stays visible but inert. On for staging/demo/test unless overridden. */
export const ALPHA_RELEASE: boolean = isAlphaRelease({
  alphaRelease: pick('VITE_ALPHA_RELEASE'),
  envName: pick('VITE_ENV_NAME'),
});

// --- TEST_MODE umbrella and sub-flags ---
// Only a test build has them (MARKETPLACE_BUILD_VARIANT=test, or the dev server: vite.config.js defines
// __MARKETPLACE_TEST_BUILD__). There, they turn on by URL param (?testmode=1), sessionStorage, or VITE_TEST_MODE. The
// test sign-in (ii_bypass) uses a key anyone can compute from a fixed seed: no other build can turn it on.

declare const __MARKETPLACE_TEST_BUILD__: boolean;

/** Whether this bundle is a test build. False when the constant is not defined (a unit test). */
export const TEST_BUILD: boolean =
  typeof __MARKETPLACE_TEST_BUILD__ !== 'undefined' && __MARKETPLACE_TEST_BUILD__ === true;

export interface FlagSources {
  testBuild: boolean;
  env: Record<string, string | undefined>;
  search: string;
  stored: (key: string) => string | null;
  store: (key: string) => void;
}

/** A test-mode flag from its sources: never outside a test build. */
export function readFlag(sources: FlagSources, envKey: string, urlParam: string): boolean {
  if (!sources.testBuild) return false;
  if (sources.env[envKey] === 'true') return true;
  if (new URLSearchParams(sources.search).get(urlParam) === '1') {
    sources.store(urlParam);
    return true;
  }
  return sources.stored(urlParam) === '1';
}

const _browser = typeof window !== 'undefined';
const _sources: FlagSources = {
  testBuild: TEST_BUILD,
  env: _viteEnv,
  search: _browser ? window.location.search : '',
  stored: (key) => (_browser ? sessionStorage.getItem(key) : null),
  store: (key) => {
    if (_browser) sessionStorage.setItem(key, '1');
  },
};

export const TEST_MODE: boolean = readFlag(_sources, 'VITE_TEST_MODE', 'testmode');

export const TEST_MODE_II_BYPASS: boolean =
  TEST_MODE && readFlag(_sources, 'VITE_TEST_MODE_II_BYPASS', 'ii_bypass');
