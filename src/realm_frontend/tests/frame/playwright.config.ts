import { defineConfig, devices } from '@playwright/test';

/**
 * A sandboxed extension's frame in a real browser: the realm page's policy (static/.ic-assets.json5) and the header the
 * realm serves an extension's files with (core/frontend.py, EXT_POLICY), on two local servers. No realm, no network.
 */
export default defineConfig({
	testDir: '.',
	testMatch: 'sandbox.spec.ts',
	timeout: 30_000,
	fullyParallel: false,
	workers: 1,
	reporter: [['list']],
	projects: [
		{ name: 'chromium', use: { ...devices['Desktop Chrome'] } },
		{ name: 'firefox', use: { ...devices['Desktop Firefox'] } },
	],
});
