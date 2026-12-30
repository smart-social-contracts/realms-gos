import { get, type Writable } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const { recognize } = vi.hoisted(() => ({ recognize: vi.fn() }));
vi.mock('$lib/utils/federatedMembership', () => ({ recognizeVisitor: recognize }));
vi.mock('./auth', async () => {
	const { writable } = await import('svelte/store');
	return { isAuthenticated: writable(true), principal: writable('ana') };
});

import { homeQuarter } from '$lib/homeQuarter';
import { isAuthenticated, principal as principalStore } from './auth';
import { loadUserProfiles, profilesLoading, resetProfileState, userProfiles } from './profiles';

const principal = principalStore as unknown as Writable<string>;
const signedIn = isAuthenticated as unknown as Writable<boolean>;
const member = (profile: string) => ({ canisterId: 'q1', isCapital: false, profiles: [profile], response: {} });

/** A question answered when told to. */
function question() {
	let end!: (result: unknown) => void;
	recognize.mockImplementationOnce(() => new Promise((resolve) => (end = resolve)));
	return (result: unknown) => end(result);
}
const settle = () => new Promise((r) => setTimeout(r, 0));

describe('loadUserProfiles', () => {
	beforeEach(() => {
		recognize.mockReset();
		signedIn.set(true);
		principal.set('ana');
		resetProfileState();
	});

	it('everyone who asks at the same time shares one question, and a later caller asks again', async () => {
		const end = question();
		const all = Promise.all([loadUserProfiles(), loadUserProfiles(), loadUserProfiles()]);
		await settle();
		expect(recognize).toHaveBeenCalledOnce();
		expect(get(profilesLoading)).toBe(true);
		end(member('member'));
		await all;
		expect(get(userProfiles)).toEqual(['member']);
		expect(get(profilesLoading)).toBe(false);
		recognize.mockResolvedValueOnce(member('admin'));
		await loadUserProfiles();
		expect(recognize).toHaveBeenCalledTimes(2);
		expect(get(userProfiles)).toEqual(['admin']);
	});

	it('the answer about someone who left does not reach who signed in since', async () => {
		const endAna = question();
		const ana = loadUserProfiles();
		await settle();
		principal.set('berta');
		const endBerta = question();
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
		expect(recognize).not.toHaveBeenCalled();
	});

	it('a visitor no quarter recognized has no profiles, and a failure leaves the sign-in step to ask', async () => {
		recognize.mockResolvedValueOnce(member('member'));
		await loadUserProfiles();
		recognize.mockResolvedValueOnce(null);
		await loadUserProfiles();
		expect(get(userProfiles)).toEqual([]);
		vi.spyOn(console, 'error').mockImplementation(() => {});
		recognize.mockRejectedValueOnce(new Error('offline'));
		await loadUserProfiles();
		expect(get(profilesLoading)).toBe(false);
		expect(get(homeQuarter).status).toBe('needed');
	});
});
