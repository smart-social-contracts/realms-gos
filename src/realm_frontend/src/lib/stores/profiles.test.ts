import { get, type Writable } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { probe } = vi.hoisted(() => ({ probe: vi.fn() }));
vi.mock('$lib/utils/federatedMembership', () => ({
	probeFederatedMembership: probe,
	verifyAssignedQuarter: async () => null,
	activateMembership: async () => {}
}));
vi.mock('./auth', async () => {
	const { writable } = await import('svelte/store');
	return { isAuthenticated: writable(true), principal: writable('ana') };
});

import { isAuthenticated, principal as principalStore } from './auth';
import { loadUserProfiles, profilesLoading, resetProfileState, userProfiles } from './profiles';

const principal = principalStore as unknown as Writable<string>;
const signedIn = isAuthenticated as unknown as Writable<boolean>;
const member = (profile: string) => ({ primary: { canisterId: 'q1', profiles: [profile], response: {} }, hits: [], capitalId: 'cap' });

/** A search that ends when told to. */
function search() {
	let end!: (result: unknown) => void;
	probe.mockImplementationOnce(() => new Promise((resolve) => (end = resolve)));
	return (result: unknown) => end(result);
}
const settle = () => new Promise((r) => setTimeout(r, 0));

describe('loadUserProfiles', () => {
	beforeEach(() => {
		probe.mockReset();
		signedIn.set(true);
		principal.set('ana');
		resetProfileState();
	});

	it('everyone who asks while a search runs shares it, and a later caller starts a new one', async () => {
		const end = search();
		const all = Promise.all([loadUserProfiles(), loadUserProfiles(), loadUserProfiles()]);
		await settle();
		expect(probe).toHaveBeenCalledOnce();
		expect(get(profilesLoading)).toBe(true);
		end(member('member'));
		await all;
		expect(get(userProfiles)).toEqual(['member']);
		expect(get(profilesLoading)).toBe(false);
		probe.mockResolvedValueOnce(member('admin'));
		await loadUserProfiles({ reuseRecent: true });
		expect(probe).toHaveBeenCalledTimes(2);
		expect(probe.mock.calls.map((call) => call[0].reuseRecent)).toEqual([false, true]);
		expect(get(userProfiles)).toEqual(['admin']);
	});

	it('the answer to a search of someone who left does not reach who signed in since', async () => {
		const endAna = search();
		const ana = loadUserProfiles();
		await settle();
		principal.set('berta');
		const endBerta = search();
		const berta = loadUserProfiles();
		await settle();
		endBerta(member('member'));
		await berta;
		endAna(member('admin'));
		await ana;
		expect(get(userProfiles)).toEqual(['member']);
		expect(get(profilesLoading)).toBe(false);
	});

	it('asks nobody for a visitor who is not signed in', async () => {
		signedIn.set(false);
		await loadUserProfiles();
		expect(probe).not.toHaveBeenCalled();
	});
});
