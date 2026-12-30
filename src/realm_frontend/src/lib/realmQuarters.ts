/**
 * The canisters this page talks to as the realm: its capital and the quarters its `quarter_directory` lists. The
 * directory is read from the canister this page belongs to. An id from anywhere else (a link, this browser's storage,
 * a user record) is followed only when the directory lists it.
 */

/** ``read('quarter_directory')``, or the part of it this needs. */
export interface QuarterDirectory {
	capital?: string;
	quarters?: { id?: string }[];
}

/** Whether `id` is the capital or a quarter the directory lists. '' never is. */
export function listedIn(directory: QuarterDirectory | null | undefined, id: string | null | undefined): boolean {
	if (!id || !directory) return false;
	return id === directory.capital || (directory.quarters ?? []).some((q) => q.id === id);
}

/**
 * The quarter the join step registers a new member in: the one asked for (a link's `?quarter=`, the test picker) when
 * the realm lists it, otherwise `fallback`. The join step keeps the directory's rows with their id in `canister_id`.
 */
export function joinTarget(
	asked: string,
	capitalId: string,
	quarters: { canister_id?: string }[],
	fallback = ''
): string {
	const directory = { capital: capitalId, quarters: quarters.map((q) => ({ id: q.canister_id })) };
	return listedIn(directory, asked) ? asked : fallback;
}

let directory: Promise<QuarterDirectory | null> | null = null;

async function readDirectory(): Promise<QuarterDirectory | null> {
	try {
		const { read } = await import('$lib/realm');
		const reply = await read('quarter_directory');
		return reply.ok ? (reply as QuarterDirectory) : null;
	} catch (e) {
		console.warn('quarter_directory could not be read:', e);
		return null;
	}
}

/** A directory just read elsewhere, so that the next check needs no call of its own. */
export function noteDirectory(reply: QuarterDirectory): void {
	directory = Promise.resolve(reply);
}

/**
 * Whether `id` is one of this realm's canisters. The directory is read once; an id it does not list is looked up again
 * in a fresh read, since a quarter may have been added since. When the directory cannot be read, no id is.
 */
export async function isRealmQuarter(id: string | null | undefined): Promise<boolean> {
	if (!id) return false;
	directory ??= readDirectory();
	if (listedIn(await directory, id)) return true;
	directory = readDirectory();
	return listedIn(await directory, id);
}

/** Tests only: forget the directory read so far. */
export function forgetDirectory(): void {
	directory = null;
}
