import assert from 'node:assert/strict';
import { describe, it } from 'node:test';
import { shownVerification } from './verified-filter.ts';

describe('the badge a listing shows', () => {
	it('is verified only while the registry’s approval of its files holds', () => {
		assert.equal(shownVerification('verified', true), 'verified');
		assert.equal(shownVerification('verified', false), 'unverified'); // a later upload ended the approval
		assert.equal(shownVerification('verified', null), 'unverified'); // not known: not shown as verified
	});

	it('shows the other states as stored', () => {
		for (const s of ['pending_review', 'pending_audit', 'rejected', 'unverified']) {
			assert.equal(shownVerification(s, false), s);
		}
	});
});
