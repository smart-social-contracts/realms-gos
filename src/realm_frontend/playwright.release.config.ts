import { defineConfig } from '@playwright/test';
import { loadTarget } from './tests/release/target';

// The release journey (tests/release/journey.spec.ts) against what JOURNEY_JSON names. It films itself, and keeps no
// trace: a trace would hold the invitation code.
export default defineConfig({
	testDir: './tests/release',
	workers: 1,
	forbidOnly: !!process.env.CI,
	retries: 0,
	timeout: 90 * 60 * 1000,
	expect: { timeout: 30_000 },
	outputDir: 'test-results/release-run',
	reporter: 'list',
	use: { launchOptions: { args: process.env.JOURNEY_JSON ? loadTarget().browser_args : [] } }
});
