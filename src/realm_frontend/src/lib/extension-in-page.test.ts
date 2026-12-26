// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';

const realm = vi.hoisted(() => ({ read: vi.fn(), must: vi.fn(async (r: any) => r) }));
const registry = vi.hoisted(() => ({ getReleaseListText: vi.fn(), getFileRegistryCanisterIds: vi.fn(() => ['reg']) }));
vi.mock('$lib/realm', () => realm);
vi.mock('$lib/file-registry-client', () => registry);

const digest = (c: string) => `sha256:${c.repeat(64)}`;
const LOCAL_LIST = JSON.stringify({
	format: 'realms-gos/packages-lock 1',
	gos_version: '0.8.3',
	packages: [{ id: 'my_ext', kind: 'extension', version: '0.1.0', digest: digest('f') }]
});

async function fresh(hostname: string) {
	vi.resetModules();
	Object.defineProperty(window, 'location', { value: new URL(`http://${hostname}/extensions/x`), configurable: true });
	realm.read.mockResolvedValue({ version: 'v0.8.3' });
	registry.getReleaseListText.mockResolvedValue(LOCAL_LIST);
	return await import('./extension-in-page');
}

afterEach(() => vi.clearAllMocks());

describe('whether an installed extension runs inside the page', () => {
	it('only when the list names its id, version and digest', async () => {
		const { inPageVerdict } = await fresh('bkyz2-fmaaa-aaaaa-qaaaq-cai.raw.icp0.io');
		const list = [{ id: 'voting', version: '1.0.0', digest: digest('a') }];
		expect(inPageVerdict({ id: 'voting', version: '1.0.0', digest: digest('a') }, list)).toBe('vouched');
		expect(inPageVerdict({ id: 'voting', version: '1.0.1', digest: digest('a') }, list)).toBe('not_in_release');
		expect(inPageVerdict({ id: 'voting', version: '1.0.0', digest: digest('b') }, list)).toBe('not_in_release');
		expect(inPageVerdict({ id: 'evil', version: '1.0.0', digest: digest('a') }, list)).toBe('not_in_release');
		expect(inPageVerdict({ id: 'voting', version: '1.0.0' }, list)).toBe('no_checksum');
	});

	it('counts the local registry’s list on a page served from a local host', async () => {
		const { vouchedExtensions } = await fresh('bkyz2-fmaaa-aaaaa-qaaaq-cai.localhost:8000');
		expect(await vouchedExtensions()).toEqual([{ id: 'my_ext', version: '0.1.0', digest: digest('f') }]);
		expect(registry.getReleaseListText).toHaveBeenCalledWith('reg', '0.8.3');
	});

	it('ignores it when the same build is served from anywhere else', async () => {
		const { vouchedExtensions } = await fresh('bkyz2-fmaaa-aaaaa-qaaaq-cai.raw.icp0.io');
		expect(await vouchedExtensions()).toEqual([]);
		expect(registry.getReleaseListText).not.toHaveBeenCalled();
		expect(realm.read).not.toHaveBeenCalled();
	});

	it('takes nothing from a local list that cannot be read', async () => {
		const { vouchedExtensions } = await fresh('localhost:5173');
		registry.getReleaseListText.mockResolvedValue('{"format": "other"}');
		expect(await vouchedExtensions()).toEqual([]);
	});
});
