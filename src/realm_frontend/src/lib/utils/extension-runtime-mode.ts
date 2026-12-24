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
 * for it (`inPage`, extension-in-page.ts), and not at all otherwise.
 */
export function resolveExtensionMountMode(
	version: string | null | undefined,
	manifest: ExtensionManifestInfo | null | undefined,
	inPage: InPageVerdict,
): ExtensionMountMode {
	if (!version) {
		return { kind: 'not_installed' };
	}

	if (!manifest) {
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
