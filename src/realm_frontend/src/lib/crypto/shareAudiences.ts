/**
 * Which audiences (departments) a member's private data is shared with, and
 * who receives the new data key when the member saves. Only the member's own
 * choice decides who is added: an audience is shared when every one of its
 * members (the owner aside) holds an envelope, and a save never wraps the key
 * for a member of an audience the member did not turn on.
 */

export interface ShareAudience {
	id: string;
	principals: string[];
}

/** Every member of the audience holds the key, some do, or none does. */
export type ShareState = 'shared' | 'partial' | 'none';

function othersIn(audience: ShareAudience, owner: string): string[] {
	return audience.principals.filter((p) => p && p !== owner);
}

/** How far the data is shared with each audience, given who holds an envelope now. */
export function audienceStates(
	audiences: ShareAudience[],
	holders: string[],
	owner: string
): Record<string, ShareState> {
	const held = new Set(holders);
	const states: Record<string, ShareState> = {};
	for (const audience of audiences) {
		const members = othersIn(audience, owner);
		const holding = members.filter((p) => held.has(p)).length;
		states[audience.id] =
			members.length > 0 && holding === members.length ? 'shared' : holding > 0 ? 'partial' : 'none';
	}
	return states;
}

/** How many of an audience's members (the owner aside) hold the key, and how many it has. */
export function holdersOf(audience: ShareAudience, holders: string[], owner: string) {
	const held = new Set(holders);
	const members = othersIn(audience, owner);
	return { holding: members.filter((p) => held.has(p)).length, of: members.length };
}

/**
 * Who receives the new data key, the owner aside: every member of an audience
 * the member has turned on; and of an audience only partly shared that the
 * member left off, the members who hold the key now, and no one else, unless
 * the member stopped sharing with it (``stopped``). A member of an audience
 * the member turned off, or stopped sharing with, keeps the key only through
 * another audience that stays on. A holder in none of the audiences listed
 * loses it, as sharing follows the departments.
 */
export function shareRecipients(
	audiences: ShareAudience[],
	states: Record<string, ShareState>,
	selected: Record<string, boolean>,
	holders: string[],
	owner: string,
	stopped: Record<string, boolean> = {}
): string[] {
	const held = new Set(holders);
	const recipients = new Set<string>();
	for (const audience of audiences) {
		const members = othersIn(audience, owner);
		if (selected[audience.id]) {
			members.forEach((p) => recipients.add(p));
		} else if (states[audience.id] === 'partial' && !stopped[audience.id]) {
			members.filter((p) => held.has(p)).forEach((p) => recipients.add(p));
		}
	}
	return Array.from(recipients);
}
