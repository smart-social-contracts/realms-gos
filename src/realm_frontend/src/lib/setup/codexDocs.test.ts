import { describe, expect, it } from 'vitest';
import {
	CODEX_REPO_BASE,
	REALMS_RAW_BASE,
	defaultCodexBranding,
	repositoryUrl
} from './codexDocs';

describe('codexDocs URLs', () => {
	it('maps official default logo and background URLs', () => {
		expect(defaultCodexBranding('agora')).toEqual({
			logo: `${REALMS_RAW_BASE}/examples/demo/realm2/logo.png`,
			background: `${REALMS_RAW_BASE}/examples/demo/realm2/background.png`
		});
		expect(defaultCodexBranding('dominion')?.logo).toContain('realm1/logo.png');
		expect(defaultCodexBranding('syntropia')?.background).toContain('realm3/background.png');
		expect(defaultCodexBranding('unknown')).toBeNull();
	});

	it('builds the repository URL from the shared base', () => {
		expect(CODEX_REPO_BASE).toBe(
			'https://github.com/smart-social-contracts/realms-codices/tree/main/codices'
		);
		expect(repositoryUrl('syntropia')).toBe(
			'https://github.com/smart-social-contracts/realms-codices/tree/main/codices/syntropia'
		);
	});
});
