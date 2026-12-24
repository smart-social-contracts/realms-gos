/**
 * The list of the packages of a GOS release (packages.lock.json), read with the rules the installer and the CLI read
 * it with (cli/realms/cli/package_digest.py, read_lock): a list larger than 512 KiB, another format, a package that is
 * not a record, an id twice or empty, an id or version holding a "/", a kind other than codex or extension, an empty
 * version, or a digest that is not sha256: and 64 lowercase hex digits is refused; unknown keys are ignored.
 */

export const LOCK_FORMAT = 'realms-gos/packages-lock 1';
export const LOCK_MAX = 512 * 1024;

export interface ListedPackage {
	kind: 'codex' | 'extension';
	version: string;
	digest: string;
}

export interface ReleaseList {
	gosVersion: string;
	packages: Map<string, ListedPackage>;
}

/** ``version`` as the list and the catalog write it: without one leading "v" (a realm's status says v0.8.3). */
export function bareVersion(version: string): string {
	return version.startsWith('v') ? version.slice(1) : version;
}

const DIGEST = /^sha256:[0-9a-f]{64}$/;

/** The list ``text`` holds, for release ``gosVersion``; an Error says what it fails. */
export function readLock(text: string, gosVersion: string): ReleaseList {
	if (new TextEncoder().encode(text).length > LOCK_MAX) throw new Error(`the list is larger than ${LOCK_MAX} bytes`);
	let lock: unknown;
	try {
		lock = JSON.parse(text);
	} catch {
		throw new Error('the list is not JSON');
	}
	const record = lock as Record<string, unknown> | null;
	if (!record || typeof record !== 'object' || Array.isArray(record) || record.format !== LOCK_FORMAT) {
		throw new Error(`the list's format is not ${LOCK_FORMAT}`);
	}
	if (record.gos_version !== gosVersion) {
		throw new Error(`the list is for ${String(record.gos_version)}, not ${gosVersion}`);
	}
	if (!Array.isArray(record.packages)) throw new Error("the list's packages are not a list");
	const packages = new Map<string, ListedPackage>();
	for (const entry of record.packages as unknown[]) {
		if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
			throw new Error('a package of the list is not a record');
		}
		const { id, kind, version, digest } = entry as Record<string, unknown>;
		if (typeof id !== 'string' || !id) throw new Error('a package of the list has no id');
		if (id.includes('/') || (typeof version === 'string' && version.includes('/'))) {
			throw new Error(`${id}: an id or a version holds a '/' (they name the namespace ext/<id>/<version>)`);
		}
		if (packages.has(id)) throw new Error(`the list names ${id} twice`);
		if (kind !== 'codex' && kind !== 'extension') throw new Error(`${id}: the kind is not codex or extension`);
		if (typeof version !== 'string' || !version) throw new Error(`${id}: the version is empty`);
		if (typeof digest !== 'string' || !DIGEST.test(digest)) {
			throw new Error(`${id}: the digest is not sha256: and 64 lowercase hex digits`);
		}
		packages.set(id, { kind, version, digest });
	}
	return { gosVersion, packages };
}

/**
 * ``id`` as the list gives it, to install naming its digest: a package the list does not hold, or whose digest the
 * realm does not pin (the installer pins the list's digests once it has checked the list against the registry, so a
 * list changed afterwards installs nothing), is an Error.
 */
export function listedForInstall(list: ReleaseList, id: string, pins: readonly string[]): ListedPackage {
	const entry = list.packages.get(id);
	if (!entry) throw new Error(`${id} is not in the list of release ${list.gosVersion}`);
	if (!pins.includes(entry.digest)) {
		throw new Error(
			`${id} ${entry.version}: the list of release ${list.gosVersion} gives ${entry.digest}, which this realm does ` +
				'not pin; the list changed after the installer checked it, so nothing of it is installed'
		);
	}
	return entry;
}
