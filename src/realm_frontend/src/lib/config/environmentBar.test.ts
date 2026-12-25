import { afterEach, describe, expect, it } from 'vitest';
import { environmentBar } from './environmentBar';

const ids = globalThis as { __CANISTER_IDS?: unknown };
afterEach(() => {
	delete ids.__CANISTER_IDS;
});

describe('the bar of a realm page', () => {
	it('is its own environment\'s and no other', () => {
		expect(environmentBar('ic', 'staging')).toBe('staging');
		expect(environmentBar('ic', 'demo')).toBe('demo');
		for (const env of ['production', 'local', 'test']) expect(environmentBar('ic', env)).toBeNull();
	});

	it('comes from /canister_ids.js, before what the realm says of its network', () => {
		ids.__CANISTER_IDS = { gos_environment: 'staging' };
		expect(environmentBar('ic')).toBe('staging');
		expect(environmentBar('demo')).toBe('staging');
	});

	it("falls back on the realm's network where the marker is missing", () => {
		expect(environmentBar('demo')).toBe('demo');
		expect(environmentBar('staging')).toBe('staging');
		for (const network of ['ic', 'local', 'test', '', undefined]) expect(environmentBar(network)).toBeNull();
	});
});
