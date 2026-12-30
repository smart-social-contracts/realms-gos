/**
 * svelte-package uses svelte2tsx, which resolves `svelte` from its own
 * node_modules. In this monorepo, npm hoists Svelte 4 for the main app, so
 * svelte2tsx ends up on the Svelte 4 compiler and chokes on {@render}.
 * When it does, link this package's own Svelte 5 under svelte2tsx: the copy
 * that package-lock.json installed, so the build fetches and installs nothing.
 */
import { mkdirSync, rmSync, symlinkSync } from 'node:fs';
import { createRequire } from 'node:module';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const require = createRequire(import.meta.url);
const pkgRoot = join(dirname(fileURLToPath(import.meta.url)), '..');

const resolvePaths = [
	join(pkgRoot, 'node_modules'),
	join(pkgRoot, '../../node_modules')
];

let svelte2tsxDir;
try {
	svelte2tsxDir = dirname(
		require.resolve('svelte2tsx/package.json', { paths: resolvePaths })
	);
} catch {
	console.error('ensure-packaging-svelte: could not resolve svelte2tsx');
	process.exit(1);
}

const ownSvelte = join(pkgRoot, 'node_modules/svelte');
const targetVersion = require(join(ownSvelte, 'package.json')).version;

/** The Svelte version svelte2tsx loads, or null if it finds none. */
function seenBySvelte2tsx() {
	try {
		const fromSvelte2tsx = createRequire(join(svelte2tsxDir, 'package.json'));
		return fromSvelte2tsx(fromSvelte2tsx.resolve('svelte/package.json')).version;
	} catch {
		return null;
	}
}

const seen = seenBySvelte2tsx();
if (!seen?.startsWith('5.')) {
	console.log(
		`ensure-packaging-svelte: linking svelte@${targetVersion} under svelte2tsx (it saw ${seen ?? 'none'})`
	);
	const link = join(svelte2tsxDir, 'node_modules/svelte');
	mkdirSync(dirname(link), { recursive: true });
	rmSync(link, { recursive: true, force: true }); // a link is removed, not what it points to
	// A junction on Windows, a symlink elsewhere.
	symlinkSync(ownSvelte, link, 'junction');
	if (seenBySvelte2tsx() !== targetVersion) {
		console.error('ensure-packaging-svelte: svelte2tsx still does not load Svelte 5');
		process.exit(1);
	}
}
