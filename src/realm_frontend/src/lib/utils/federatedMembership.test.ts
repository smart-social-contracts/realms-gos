import { describe, expect, it } from 'vitest';
import { hasMembership } from './federatedMembership';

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
