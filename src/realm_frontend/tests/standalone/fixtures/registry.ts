// Something newer in the realm's file registry, for the proposals that upgrade what is installed.
import { execFileSync } from 'node:child_process';
import { cpSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import type { StandaloneRealm } from './realm';

/** The repo's own checkouts of the extensions and the codices, which the local registry was filled from. */
const PACKAGES_DIR = join(process.cwd(), '..', '..');

/** Publishes the repo package at `dir` (e.g. `extensions/extensions/hello_world`) to the realm's file registry one
 * patch version above `installed`, the version the realm runs; returns that version. */
export function publishNextVersion(realm: StandaloneRealm, dir: string, installed: string): string {
	if (!realm.identity) throw new Error('the realm file names no identity to publish with');
	const manifestFile = (root: string) => join(root, 'manifest.json');
	const manifest = JSON.parse(readFileSync(manifestFile(join(PACKAGES_DIR, dir)), 'utf8'));
	const [major, minor, patch] = installed.split('.');
	const version = `${major}.${minor}.${Number(patch) + 1}`;
	// The manifest inside the package carries the version the realm installs, so the copy's must change too.
	const copy = join(mkdtempSync(join(tmpdir(), 'e2e-registry-')), 'package');
	cpSync(join(PACKAGES_DIR, dir), copy, { recursive: true });
	writeFileSync(manifestFile(copy), JSON.stringify({ ...manifest, version }, null, 2));
	execFileSync(
		'realms',
		[
			'extension',
			'publish',
			'--source-dir',
			copy,
			'--registry',
			realm.file_registry,
			'--version',
			version,
			'--network',
			realm.network_url,
			'--identity',
			realm.identity
		],
		{ stdio: 'inherit' }
	);
	return version;
}

/** The package digest of what the realm's file registry holds in `namespace` (`ext/<id>/<version>`), read and hashed as
 * the realm will, by the CLI's own code (cli/realms/cli/package_digest.py): what a proposal names as its `checksum`
 * to install a package nobody reviewed on the marketplace, as `realms local publish --install` does after the launch. */
export function packageDigest(realm: StandaloneRealm, namespace: string): string {
	if (!realm.identity)
		throw new Error('the realm file names no identity to read the registry with');
	const code = [
		'import sys',
		"sys.path.insert(0, 'cli')",
		'from realms.cli.package_digest import registry_caller, registry_package_digest',
		'registry, network, identity, namespace = sys.argv[1:5]',
		'print(registry_package_digest(registry_caller(registry, network, identity), namespace))'
	].join('\n');
	const out = execFileSync(
		'python3',
		['-c', code, realm.file_registry, realm.network_url, realm.identity, namespace],
		{ cwd: PACKAGES_DIR, encoding: 'utf8' }
	);
	const digest = out.trim().split('\n').pop() ?? '';
	if (!/^sha256:[0-9a-f]{64}$/.test(digest))
		throw new Error(`no package digest for ${namespace}: ${out}`);
	return digest;
}
