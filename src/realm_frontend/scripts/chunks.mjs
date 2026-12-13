/**
 * Keep every file of the built website under the 2 MiB that one call between canisters can carry: the conductor copies
 * each file onto the website's canister in one call. Only the code editor (Monaco, 3.3 MB minified) is over it.
 */
const FILE_MAX = 1_900_000;
const PART = 3_000_000; // characters of Monaco's source per part: about 1.2 MB minified

const isMonaco = (id) => id.includes('/node_modules/monaco-editor/');

const partsOf = new WeakMap(); // by build: one run builds the website twice, for the server and for the browser

/** `monaco-0`, `monaco-1`, … by module. A module comes after all it imports, so that a part only imports earlier ones:
 * two parts that import each other fail in the browser ("Cannot access … before initialization"). */
function monacoParts({ getModuleIds, getModuleInfo }) {
	const order = new Set();
	const seen = new Set();
	const visit = (id) => {
		if (seen.has(id) || !isMonaco(id)) return;
		seen.add(id);
		getModuleInfo(id).importedIds.forEach(visit);
		order.add(id);
	};
	for (const id of getModuleIds()) {
		// What the page itself imports; what Monaco imports on demand (the Python colours) stays a file of its own.
		if (!isMonaco(id) && getModuleInfo(id).importedIds.some(isMonaco)) getModuleInfo(id).importedIds.forEach(visit);
	}
	let size = 0;
	return new Map([...order].map((id) => [id, `monaco-${Math.floor((size += getModuleInfo(id).code.length) / PART)}`]));
}

/** Rollup's `manualChunks`. Vite's small import helper gets a file of its own: Rollup would put it in an editor part,
 * and then every page would load the editor. */
export function manualChunks(id, graph) {
	if (id.includes('vite/preload-helper')) return 'preload-helper';
	if (!partsOf.has(graph)) partsOf.set(graph, monacoParts(graph));
	return partsOf.get(graph).get(id);
}

/** Fail the build on a file that cannot be deployed. */
export function fileSizeLimit() {
	return {
		name: 'file-size-limit',
		generateBundle(_options, bundle) {
			for (const [file, item] of Object.entries(bundle)) {
				const size = Buffer.byteLength(item.type === 'chunk' ? item.code : item.source);
				if (size > FILE_MAX) throw new Error(`${file} is ${size} bytes: the website's canister takes ${FILE_MAX} at most`);
			}
		},
	};
}
