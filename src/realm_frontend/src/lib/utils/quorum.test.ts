import { describe, expect, it } from 'vitest';
import { quorumReached, votesForQuorum } from './quorum';

describe('the quorum of a proposal', () => {
	it('counts every vote cast against a share of the eligible voters, as the realm does', () => {
		expect(quorumReached(3, 7, 20_000_000)).toBe(true); // 3 of 7 at 20 %: the realm has it met
		expect(quorumReached(1, 7, 20_000_000)).toBe(false);
		expect(quorumReached(2, 10, 20_000_000)).toBe(true); // exactly the quorum reaches it
		expect(quorumReached(0, 7, 0)).toBe(true); // no quorum
		expect(quorumReached(0, 0, 20_000_000)).toBe(false);
	});

	it('names the fewest votes that reach it', () => {
		expect(votesForQuorum(20_000_000, 7)).toBe(2);
		expect(votesForQuorum(20_000_000, 10)).toBe(2);
		expect(votesForQuorum(0, 7)).toBe(0);
		expect(votesForQuorum(100_000_000, 7)).toBe(7);
	});
});
