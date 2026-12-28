import { describe, expect, it } from 'vitest';
import { hasMembership, userStatusFromMe } from './federatedMembership';

describe('hasMembership', () => {
	it('requires success + non-empty profiles', () => {
		expect(hasMembership(null)).toBe(false);
		expect(hasMembership({ success: false })).toBe(false);
		expect(hasMembership({ success: true, data: { userGet: { profiles: [] } } })).toBe(false);
		expect(hasMembership({ success: true, data: { userGet: { profiles: ['member'] } } })).toBe(
			true
		);
	});
});

describe('userStatusFromMe', () => {
	const profiles = (own: string[], permissions: string[]) =>
		userStatusFromMe({ ok: true, user: { id: 'a', profiles: own }, permissions }).data.userGet.profiles;

	it('gives the screens of an administrator to a member whose seat holds every permission', () => {
		expect(profiles(['member'], ['all', 'self.join'])).toEqual(['member', 'admin']);
		expect(profiles(['member', 'admin'], ['all'])).toEqual(['member', 'admin']);
		expect(profiles(['member'], ['self.join'])).toEqual(['member']);
	});

	it('makes no member of somebody who is none, as a controller of the canister', () => {
		expect(profiles([], ['all'])).toEqual([]);
	});
});
