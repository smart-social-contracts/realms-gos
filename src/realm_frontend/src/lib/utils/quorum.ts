/** The realm's scale for every ratio, a quorum included: hundred-millionths (100 % is ONE). */
export const ONE = 100_000_000;

/**
 * Whether the votes cast, abstentions included, reach ``quorum`` (hundred-millionths) of ``base``: the eligible voters
 * of a realm-wide proposal, or the policy's seats of a department that counts the votes cast. The realm's quorum_met
 * (api/proposals.py), integer for integer, as the voting extension's votes.ts has it.
 */
export function quorumReached(cast: number, base: number | null | undefined, quorum: number): boolean {
	return cast * ONE >= quorum * Math.max(base ?? 0, 1);
}

/** The fewest votes cast that reach ``quorum`` of ``base``. */
export function votesForQuorum(quorum: number, base: number | null | undefined): number {
	return Math.ceil((quorum * Math.max(base ?? 0, 1)) / ONE);
}
