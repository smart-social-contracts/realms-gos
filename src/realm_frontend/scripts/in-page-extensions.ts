/**
 * The extensions a realm page built here may run inside itself (src/lib/extension-in-page.ts): those this release's
 * list of packages names (REALMS_PACKAGES_LOCK, the path of the release's packages.lock.json), and those the lists of
 * the releases it can be upgraded from name (release-lists/upgrade-from.json), less the ones it leaves out. Each is an
 * id, a version and the package digest a realm's install computes, which extension_list shows for each row.
 *
 * The lists are read by the rules of src/lib/setup/releaseList.ts; an earlier list whose sha256 is not the one
 * upgrade-from.json names stops the build. Without any list a build vouches for nothing: every extension then runs
 * sandboxed or does not open.
 */
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { listedExtensions, type InPageEntry } from '../src/lib/in-page-list';

interface UpgradeFrom {
	lists: { file: string; gos_version: string; sha256: string }[];
	left_out: (InPageEntry & { why: string })[];
}

/**
 * @param releaseLock  the path of this release's packages.lock.json, or '' when the build has none
 * @param listsDir     the folder of upgrade-from.json and the earlier lists
 */
export function inPageExtensions(releaseLock: string, listsDir: string): InPageEntry[] {
	const upgradeFrom: UpgradeFrom = JSON.parse(readFileSync(join(listsDir, 'upgrade-from.json'), 'utf8'));
	const entries: InPageEntry[] = [];
	if (releaseLock) {
		const text = readFileSync(releaseLock, 'utf8');
		entries.push(...listedExtensions(text, String(JSON.parse(text).gos_version)));
	}
	for (const list of upgradeFrom.lists) {
		const bytes = readFileSync(join(listsDir, list.file));
		const sha256 = createHash('sha256').update(bytes).digest('hex');
		if (sha256 !== list.sha256) {
			throw new Error(`${list.file} is sha256 ${sha256}, not the ${list.sha256} upgrade-from.json names`);
		}
		entries.push(...listedExtensions(bytes.toString('utf8'), list.gos_version));
	}
	const leftOut = (e: InPageEntry) =>
		upgradeFrom.left_out.some((o) => o.id === e.id && o.version === e.version && o.digest === e.digest);
	const unique = new Map(entries.filter((e) => !leftOut(e)).map((e) => [`${e.id} ${e.version} ${e.digest}`, e]));
	return [...unique.values()];
}
