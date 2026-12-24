import type { InPageVerdict } from '$lib/extension-in-page';
import type { ExtensionManifestInfo } from './extension-manifest';

export type ExtensionMountMode =
	| { kind: 'not_installed' }
	| { kind: 'manifest_unavailable' }
	| { kind: 'sandboxed' }
	| { kind: 'in_process' }
	| { kind: 'not_in_release' }
	| { kind: 'no_checksum' };

/**
 * How an installed extension opens: sandboxed when its manifest asks for it, inside the page when the release vouches
 * for it (`inPage`, extension-in-page.ts), and not at all otherwise. `version` is what the page would load and the
 * manifest is the row that was judged: when they are not the same version (the list was read again between the two
 * reads), the manifest counts as unavailable and the page asks again.
 */
export function resolveExtensionMountMode(
	version: string | null | undefined,
	manifest: ExtensionManifestInfo | null | undefined,
	inPage: InPageVerdict,
): ExtensionMountMode {
	if (!version) {
		return { kind: 'not_installed' };
	}

	if (!manifest || (manifest.version !== undefined && manifest.version !== version)) {
		return { kind: 'manifest_unavailable' };
	}

	if (manifest.runtime === 'sandboxed') {
		return { kind: 'sandboxed' };
	}

	if (inPage !== 'vouched') {
		return { kind: inPage };
	}

	return { kind: 'in_process' };
}
