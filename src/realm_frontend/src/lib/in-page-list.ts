/**
 * An entry of the list of extensions a realm page runs inside itself: what a release's list of packages
 * (packages.lock.json) says of one extension. Shared by the build (scripts/in-page-extensions.ts) and the page
 * (extension-in-page.ts), so it imports nothing of either.
 */
import { readLock } from './setup/releaseList';

export interface InPageEntry {
	id: string;
	version: string;
	digest: string;
}

/** The extensions of the list ``text`` of release ``gosVersion``, read by the rules of releaseList.ts. */
export function listedExtensions(text: string, gosVersion: string): InPageEntry[] {
	return [...readLock(text, gosVersion).packages]
		.filter(([, entry]) => entry.kind === 'extension')
		.map(([id, entry]) => ({ id, version: entry.version, digest: entry.digest }));
}
